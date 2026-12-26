"""Staged verification script for Video Research Agent (uses temp dirs, leaves library/ clean)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import app as web_app
from analysis import (
    AnalysisPipeline,
    FrameExtractor,
    FrameSample,
    PacingAnalyzer,
    PacingMetrics,
    SceneCut,
    SceneDetector,
    StyleReport,
    StyleReportGenerator,
    write_analysis_to_metadata,
)
from config import FFMPEG_BIN
from downloader import DownloadManager
from media_probe import is_binary_available, probe_video
from providers import ProviderConfigError, get_provider, list_providers
from providers.youtube import YouTubeDiscoveryProvider, parse_iso8601_duration
from storage import LibraryStore


def _make_fake_response(payload: dict, status_code: int = 200):
    resp = MagicMock()
    resp.ok = status_code < 400
    resp.status_code = status_code
    resp.reason = "OK" if resp.ok else "Error"
    resp.json.return_value = payload
    return resp


class Stage1DiscoveryTests(unittest.TestCase):
    def test_duration_parsing(self):
        self.assertEqual(parse_iso8601_duration("PT45S"), 45)
        self.assertEqual(parse_iso8601_duration("PT4M13S"), 253)
        self.assertEqual(parse_iso8601_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso8601_duration("P1DT1H"), 90000)
        self.assertEqual(parse_iso8601_duration(""), 0)

    def test_provider_registry(self):
        providers = list_providers()
        self.assertTrue(any(p["name"] == "youtube" for p in providers))
        self.assertEqual(get_provider("youtube").name, "youtube")
        with self.assertRaises(KeyError):
            get_provider("nonexistent")

    def test_missing_api_key_raises_config_error(self):
        provider = YouTubeDiscoveryProvider(api_key="")
        self.assertFalse(provider.is_configured())
        with self.assertRaises(ProviderConfigError):
            provider.search("BMW M5 edits")

    def test_paginated_discovery_up_to_100(self):
        session = MagicMock()

        page1_ids = [f"vid_{i:03d}" for i in range(50)]
        page2_ids = [f"vid_{i:03d}" for i in range(50, 100)]

        def fake_get(url, params=None, timeout=15):
            if url.endswith("/search"):
                if "pageToken" not in params:
                    return _make_fake_response(
                        {
                            "items": [{"id": {"videoId": v}} for v in page1_ids],
                            "nextPageToken": "TOKEN_2",
                        }
                    )
                return _make_fake_response(
                    {
                        "items": [{"id": {"videoId": v}} for v in page2_ids],
                    }
                )
            if url.endswith("/videos"):
                ids = params["id"].split(",")
                return _make_fake_response(
                    {
                        "items": [
                            {
                                "id": vid,
                                "snippet": {
                                    "title": f"BMW M5 Edit {vid}",
                                    "channelTitle": "Test Channel",
                                    "channelId": "UC123",
                                    "publishedAt": "2026-01-01T00:00:00Z",
                                    "thumbnails": {"high": {"url": f"https://img/{vid}.jpg"}},
                                },
                                "contentDetails": {"duration": "PT1M15S"},
                                "statistics": {"viewCount": "12345"},
                            }
                            for vid in ids
                        ]
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        session.get.side_effect = fake_get
        provider = YouTubeDiscoveryProvider(api_key="DUMMY_KEY", session=session)
        results = provider.search("BMW M5 edits", max_results=100)
        self.assertEqual(len(results), 100)
        self.assertEqual(results[0].duration_seconds, 75)
        self.assertEqual(results[0].duration_formatted, "1:15")
        self.assertEqual(results[0].view_count, 12345)
        self.assertEqual(results[0].url, "https://www.youtube.com/watch?v=vid_000")
        self.assertEqual(session.get.call_count, 4)  # 2 search pages + 2 video detail batches


class Stage2WebUiAndAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = web_app.app.test_client()

    def test_index_renders(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Video Research Agent", resp.data)
        self.assertIn(b"authorizedCheckbox", resp.data)

    def test_status_endpoint(self):
        resp = self.client.get("/api/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ffmpeg_available"])
        self.assertTrue(data["ffprobe_available"])
        self.assertIn("analysis", data)

    def test_search_requires_query(self):
        resp = self.client.get("/api/search")
        self.assertEqual(resp.status_code, 400)

    def test_download_rejects_unauthorized_request(self):
        resp = self.client.post(
            "/api/download",
            json={
                "query": "BMW M5 edits",
                "authorized": False,
                "videos": [{"video_id": "abc123", "title": "Test", "url": "https://youtu.be/abc123"}],
            },
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()["code"], "AUTHORIZATION_REQUIRED")


class Stage3And4StorageProbeTests(unittest.TestCase):
    def test_deduplicated_physical_asset_and_multi_collection_and_ffprobe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = LibraryStore(
                assets_dir=root / "assets",
                collections_dir=root / "collections",
                index_path=root / "index.json",
            )

            # Generate a tiny real 1-second MP4 with FFmpeg for real ffprobe inspection.
            video_dir = store.asset_dir("abc123")
            video_dir.mkdir(parents=True, exist_ok=True)
            video_path = video_dir / "video.mp4"
            thumb_path = video_dir / "thumbnail.jpg"
            thumb_path.write_bytes(b"fake-jpg")

            cmd = [
                FFMPEG_BIN,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=320x180:r=24:d=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=44100:cl=stereo",
                "-shortest",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(video_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"ffmpeg failed: {proc.stderr}")

            # Stage 4: real ffprobe inspection
            media_info = probe_video(video_path)
            self.assertNotIn("error", media_info)
            self.assertEqual(media_info["width"], 320)
            self.assertEqual(media_info["height"], 180)
            self.assertEqual(media_info["video_codec"], "h264")
            self.assertEqual(media_info["audio_codec"], "aac")
            self.assertGreater(media_info["duration_seconds"], 0.8)

            # Register asset under collection 1
            video_item = {
                "video_id": "abc123",
                "provider": "youtube",
                "title": "BMW M5 Edit",
                "channel": "Demo",
                "url": "https://www.youtube.com/watch?v=abc123",
                "duration_seconds": 1,
                "duration_formatted": "0:01",
                "view_count": 999,
                "thumbnail_url": "https://img/abc123.jpg",
            }
            meta = store.register_asset(
                video=video_item,
                collection_name="BMW M5 edits",
                query="BMW M5 edits",
                authorization={"confirmed": True, "confirmed_at": "2026-12-26T00:00:00Z"},
                media_info=media_info,
                video_path=video_path,
                thumbnail_path=thumb_path,
            )
            self.assertEqual(meta["collections"], ["bmw-m5-edits"])
            self.assertTrue(store.has_physical_asset("abc123"))

            # Stage 3: annotate discovery result and link into a second collection without re-download
            annotated = store.annotate_results([dict(video_item)])
            self.assertTrue(annotated[0]["already_in_library"])
            self.assertEqual(annotated[0]["existing_collections"], ["bmw-m5-edits"])

            dm = DownloadManager(store)
            job = dm.start_job(
                videos=[video_item],
                collection_name="BMW drift edits",
                query="BMW drift edits",
                authorized=True,
            )
            # Wait briefly for background thread linking existing asset
            import time

            for _ in range(30):
                current = dm.get_job(job["job_id"])
                if current["status"] == "completed":
                    break
                time.sleep(0.05)

            current = dm.get_job(job["job_id"])
            self.assertEqual(current["status"], "completed")
            self.assertEqual(current["linked"], 1)
            self.assertEqual(current["downloaded"], 0)
            self.assertEqual(current["failed"], 0)

            summary = store.summary()
            self.assertEqual(summary["total_assets"], 1)
            self.assertEqual(len(summary["collections"]), 2)

            meta_path = Path(meta["files"]["metadata_file"])
            meta_on_disk = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(sorted(meta_on_disk["collections"]), ["bmw-drift-edits", "bmw-m5-edits"])

            # Stage 5: verify analysis pipeline stub + metadata persistence
            pipeline_stub = AnalysisPipeline()
            self.assertFalse(pipeline_stub.capabilities()["ready"])
            res_stub = pipeline_stub.analyze(meta_on_disk, video_dir)
            self.assertEqual(res_stub.status, "not_run")

            # Verify pluggable concrete implementations work cleanly
            class DummyExtractor(FrameExtractor):
                def extract_frames(self, video_path, output_dir, fps=1.0):
                    return [FrameSample(timestamp_seconds=0.0, frame_index=0, image_path="f0.jpg")]

            class DummyDetector(SceneDetector):
                def detect_scenes(self, video_path, frames):
                    return [SceneCut(0.0, 1.0, 1.0, "cut", 0.9)]

            class DummyPacing(PacingAnalyzer):
                def analyze_pacing(self, scenes, total_duration_seconds):
                    return PacingMetrics(total_duration_seconds, len(scenes), 60.0, 1.0, 1.0, 1.0, 1.0)

            class DummyReport(StyleReportGenerator):
                def generate_report(self, video_metadata, scenes, pacing, frames):
                    return StyleReport(summary="Fast-cut reference edit")

            wired = AnalysisPipeline(DummyExtractor(), DummyDetector(), DummyPacing(), DummyReport())
            self.assertTrue(wired.capabilities()["ready"])
            res = wired.analyze(meta_on_disk, video_dir)
            self.assertEqual(res.status, "completed")
            write_analysis_to_metadata(meta_path, res)
            updated = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(updated["analysis"]["status"], "completed")
            self.assertEqual(updated["analysis"]["report"]["style_report"]["summary"], "Fast-cut reference edit")


if __name__ == "__main__":
    unittest.main(verbosity=2)
