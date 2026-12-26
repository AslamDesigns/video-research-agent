"""Authorized video downloader using yt-dlp Python API with live progress tracking."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any

import requests
import yt_dlp

from config import FFMPEG_BIN
from media_probe import probe_video
from storage import LibraryStore, utc_now_iso

AUTHORIZATION_STATEMENT = (
    "User confirmed they own or have permission to download the selected videos."
)


def _format_speed(bytes_per_sec: float | None) -> str:
    if not bytes_per_sec:
        return ""
    if bytes_per_sec >= 1024 * 1024:
        return f"{bytes_per_sec / (1024 * 1024):.1f} MB/s"
    if bytes_per_sec >= 1024:
        return f"{bytes_per_sec / 1024:.0f} KB/s"
    return f"{bytes_per_sec:.0f} B/s"


def _format_eta(seconds: int | float | None) -> str:
    if seconds is None or seconds < 0:
        return ""
    secs = int(seconds)
    mins, rem = divmod(secs, 60)
    return f"{mins}:{rem:02d}"


def _download_thumbnail(url: str, dest: Path) -> Path | None:
    if not url:
        return None
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        return dest
    except requests.RequestException:
        return None


class DownloadManager:
    """Runs authorized download jobs in background threads and tracks progress."""

    def __init__(self, store: LibraryStore) -> None:
        self.store = store
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            return {
                **job,
                "items": [dict(i) for i in job["items"]],
            }

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {**job, "items": [dict(i) for i in job["items"]]}
                for job in reversed(list(self._jobs.values()))
            ]

    def start_job(
        self,
        videos: list[dict[str, Any]],
        collection_name: str,
        query: str,
        authorized: bool,
    ) -> dict[str, Any]:
        if not authorized:
            raise PermissionError("Authorization confirmation is required before downloading.")
        if not videos:
            raise ValueError("No videos selected.")

        # Deduplicate selections within the same request by video_id.
        unique_videos: list[dict[str, Any]] = []
        seen: set[str] = set()
        for v in videos:
            vid = str(v.get("video_id", "")).strip()
            if vid and vid not in seen:
                seen.add(vid)
                unique_videos.append(v)

        job_id = uuid.uuid4().hex[:12]
        authorization_record = {
            "confirmed": True,
            "confirmed_at": utc_now_iso(),
            "statement": AUTHORIZATION_STATEMENT,
        }

        items = [
            {
                "video_id": v["video_id"],
                "title": v.get("title", v["video_id"]),
                "status": "queued",
                "percent": 0.0,
                "speed": "",
                "eta": "",
                "error": None,
            }
            for v in unique_videos
        ]

        job = {
            "job_id": job_id,
            "collection_name": collection_name or query,
            "query": query,
            "status": "running",
            "total": len(items),
            "completed": 0,
            "downloaded": 0,
            "linked": 0,
            "failed": 0,
            "overall_percent": 0.0,
            "started_at": utc_now_iso(),
            "finished_at": None,
            "items": items,
        }

        with self._lock:
            self._jobs[job_id] = job

        thread = threading.Thread(
            target=self._run_job,
            args=(job_id, unique_videos, collection_name or query, query, authorization_record),
            daemon=True,
        )
        thread.start()
        return self.get_job(job_id) or job

    def _update_item(self, job_id: str, idx: int, **fields: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job["items"][idx].update(fields)
            total_pct = sum(float(i.get("percent", 0.0)) for i in job["items"])
            job["overall_percent"] = round(total_pct / max(job["total"], 1), 1)

    def _run_job(
        self,
        job_id: str,
        videos: list[dict[str, Any]],
        collection_name: str,
        query: str,
        authorization_record: dict[str, Any],
    ) -> None:
        for idx, video in enumerate(videos):
            video_id = video["video_id"]

            # Never download a duplicate physical asset across keyword searches.
            if self.store.has_physical_asset(video_id):
                try:
                    self.store.link_to_collection(video_id, collection_name, query)
                    self._update_item(job_id, idx, status="linked", percent=100.0, speed="", eta="")
                    with self._lock:
                        self._jobs[job_id]["linked"] += 1
                        self._jobs[job_id]["completed"] += 1
                except Exception as exc:
                    self._update_item(job_id, idx, status="failed", percent=100.0, error=str(exc))
                    with self._lock:
                        self._jobs[job_id]["failed"] += 1
                        self._jobs[job_id]["completed"] += 1
                continue

            asset_dir = self.store.asset_dir(video_id)
            asset_dir.mkdir(parents=True, exist_ok=True)
            outtmpl = str(asset_dir / "video.%(ext)s")

            def make_hook(item_idx: int):
                def _hook(d: dict[str, Any]) -> None:
                    status = d.get("status")
                    if status == "downloading":
                        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                        downloaded = d.get("downloaded_bytes") or 0
                        pct = (downloaded / total * 95.0) if total else 0.0
                        self._update_item(
                            job_id,
                            item_idx,
                            status="downloading",
                            percent=round(pct, 1),
                            speed=_format_speed(d.get("speed")),
                            eta=_format_eta(d.get("eta")),
                        )
                    elif status == "finished":
                        self._update_item(
                            job_id,
                            item_idx,
                            status="probing",
                            percent=97.0,
                            speed="",
                            eta="",
                        )

                return _hook

            ydl_opts: dict[str, Any] = {
                "outtmpl": outtmpl,
                "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                "merge_output_format": "mp4",
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "ffmpeg_location": str(Path(FFMPEG_BIN).parent) if Path(FFMPEG_BIN).is_file() else None,
                "progress_hooks": [make_hook(idx)],
            }
            if ydl_opts["ffmpeg_location"] is None:
                ydl_opts.pop("ffmpeg_location")

            try:
                self._update_item(job_id, idx, status="downloading", percent=1.0)
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([video["url"]])

                video_path = asset_dir / "video.mp4"
                if not video_path.is_file():
                    candidates = [p for p in asset_dir.glob("video.*") if p.suffix.lower() != ".part"]
                    if not candidates:
                        raise FileNotFoundError("yt-dlp finished but no video file was found on disk.")
                    video_path = candidates[0]

                thumb_path = _download_thumbnail(video.get("thumbnail_url", ""), asset_dir / "thumbnail.jpg")
                self._update_item(job_id, idx, status="probing", percent=98.0)
                media_info = probe_video(video_path)

                self.store.register_asset(
                    video=video,
                    collection_name=collection_name,
                    query=query,
                    authorization=authorization_record,
                    media_info=media_info,
                    video_path=video_path,
                    thumbnail_path=thumb_path,
                )
                self._update_item(job_id, idx, status="downloaded", percent=100.0, speed="", eta="")
                with self._lock:
                    self._jobs[job_id]["downloaded"] += 1
                    self._jobs[job_id]["completed"] += 1
            except Exception as exc:
                self._update_item(job_id, idx, status="failed", percent=100.0, speed="", eta="", error=str(exc))
                with self._lock:
                    self._jobs[job_id]["failed"] += 1
                    self._jobs[job_id]["completed"] += 1

        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "completed"
            job["overall_percent"] = 100.0
            job["finished_at"] = utc_now_iso()
