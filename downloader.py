"""Authorized video downloader using yt-dlp Python API with live progress tracking."""

from __future__ import annotations

import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import yt_dlp

from config import FFMPEG_BIN, YTDLP_COOKIES_FILE, YTDLP_COOKIES_FROM_BROWSER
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


def _format_duration(seconds: int | float | None) -> str:
    if not seconds or seconds < 0:
        return "0:00"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _apply_cookie_opts(ydl_opts: dict[str, Any]) -> dict[str, Any]:
    """Attach optional yt-dlp cookie settings from .env for Instagram/login-gated links."""
    if YTDLP_COOKIES_FILE:
        cookie_path = Path(YTDLP_COOKIES_FILE)
        if cookie_path.is_file():
            ydl_opts["cookiefile"] = str(cookie_path)
    elif YTDLP_COOKIES_FROM_BROWSER:
        ydl_opts["cookiesfrombrowser"] = (YTDLP_COOKIES_FROM_BROWSER,)
    return ydl_opts


def _normalize_platform_and_id(extractor_key: str, raw_id: str) -> tuple[str, str]:
    """Return (provider_name, collision_safe_video_id)."""
    ext = (extractor_key or "url").lower()
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(raw_id or "").strip()).strip("_")
    if not safe_id:
        safe_id = uuid.uuid4().hex[:12]

    if "youtube" in ext:
        return "youtube", safe_id
    if "instagram" in ext:
        return "instagram", f"ig_{safe_id}"
    if "tiktok" in ext:
        return "tiktok", f"tt_{safe_id}"
    if "twitter" in ext or ext == "x":
        return "twitter", f"tw_{safe_id}"
    prefix = re.sub(r"[^a-z0-9]+", "", ext)[:8] or "url"
    return ext, f"{prefix}_{safe_id}"


def _normalize_upload_date(info: dict[str, Any]) -> str:
    ts = info.get("timestamp")
    if ts:
        try:
            return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            pass
    ud = str(info.get("upload_date") or "").strip()
    if len(ud) == 8 and ud.isdigit():
        return f"{ud[0:4]}-{ud[4:6]}-{ud[6:8]}T00:00:00+00:00"
    return ""


def extract_url_metadata(url: str) -> dict[str, Any]:
    """Extract normalized video metadata from any yt-dlp-supported URL (Instagram, YouTube, etc.)."""
    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("URL is required.")

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    _apply_cookie_opts(ydl_opts)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(clean_url, download=False)

    if not isinstance(info, dict):
        raise ValueError(f"Could not extract video metadata from URL: {clean_url}")

    # If a multi-item post/carousel is returned, take the first playable entry.
    if info.get("_type") == "playlist" and info.get("entries"):
        first = next((e for e in info["entries"] if isinstance(e, dict)), None)
        if not first:
            raise ValueError(f"No playable media found at URL: {clean_url}")
        info = first

    provider, video_id = _normalize_platform_and_id(
        str(info.get("extractor_key") or info.get("extractor") or "url"),
        str(info.get("id") or ""),
    )
    dur_seconds = int(round(float(info.get("duration") or 0)))
    title = str(info.get("title") or "").strip()
    if not title:
        desc = str(info.get("description") or "").strip().splitlines()
        title = desc[0][:120] if desc else video_id

    return {
        "video_id": video_id,
        "provider": provider,
        "url": str(info.get("webpage_url") or clean_url),
        "title": title,
        "channel": str(info.get("uploader") or info.get("channel") or info.get("creator") or ""),
        "channel_id": str(info.get("uploader_id") or info.get("channel_id") or ""),
        "published_at": _normalize_upload_date(info),
        "duration_seconds": dur_seconds,
        "duration_formatted": _format_duration(dur_seconds),
        "view_count": info.get("view_count"),
        "description": str(info.get("description") or "")[:2000],
        "thumbnail_url": str(info.get("thumbnail") or ""),
    }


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
            _apply_cookie_opts(ydl_opts)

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
