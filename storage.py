"""Structured local library storage with single-copy asset deduplication and collections."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import ASSETS_DIR, COLLECTIONS_DIR, INDEX_PATH, ensure_library_dirs


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str, fallback: str = "collection") -> str:
    """Convert a collection name or keyword into a safe folder slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned[:80] or fallback


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.is_file():
        return dict(default)
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return dict(default)


class LibraryStore:
    """Manages canonical video assets and collection references on disk.

    Layout:
        library/
          index.json                        # Global video_id -> asset + collections
          assets/<video_id>/
            video.mp4                       # Single physical video file
            thumbnail.jpg                   # Single physical thumbnail
            metadata.json                   # Canonical metadata + ffprobe + analysis slot
          collections/<collection_slug>/
            collection.json                 # References video_ids without duplicating files
    """

    def __init__(
        self,
        assets_dir: Path = ASSETS_DIR,
        collections_dir: Path = COLLECTIONS_DIR,
        index_path: Path = INDEX_PATH,
    ) -> None:
        self.assets_dir = Path(assets_dir)
        self.collections_dir = Path(collections_dir)
        self.index_path = Path(index_path)
        self._lock = threading.RLock()
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.collections_dir.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> dict[str, Any]:
        return _read_json(self.index_path, {"version": 1, "assets": {}})

    def _save_index(self, index: dict[str, Any]) -> None:
        index["updated_at"] = utc_now_iso()
        _atomic_write_json(self.index_path, index)

    def asset_dir(self, video_id: str) -> Path:
        return self.assets_dir / video_id

    def collection_manifest_path(self, slug: str) -> Path:
        return self.collections_dir / slug / "collection.json"

    def get_asset_entry(self, video_id: str) -> dict[str, Any] | None:
        with self._lock:
            index = self._load_index()
            return index.get("assets", {}).get(video_id)

    def has_physical_asset(self, video_id: str) -> bool:
        """Return True if the video already has a physical media file in the library."""
        with self._lock:
            entry = self._load_index().get("assets", {}).get(video_id)
            if not entry:
                return False
            video_file = entry.get("video_file")
            if not video_file:
                return False
            return Path(video_file).is_file()

    def annotate_results(self, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach library deduplication flags to discovery result dicts."""
        with self._lock:
            assets = self._load_index().get("assets", {})
            for item in results:
                vid = item.get("video_id", "")
                entry = assets.get(vid)
                if entry and entry.get("video_file") and Path(entry["video_file"]).is_file():
                    item["already_in_library"] = True
                    item["existing_collections"] = list(entry.get("collections", []))
                else:
                    item["already_in_library"] = False
                    item["existing_collections"] = []
        return results

    def _update_collection_manifest(
        self,
        slug: str,
        name: str,
        query: str,
        video_id: str,
    ) -> None:
        path = self.collection_manifest_path(slug)
        manifest = _read_json(
            path,
            {
                "slug": slug,
                "name": name,
                "queries": [],
                "created_at": utc_now_iso(),
                "video_ids": [],
            },
        )
        manifest["name"] = manifest.get("name") or name
        if query and query not in manifest.setdefault("queries", []):
            manifest["queries"].append(query)
        if video_id not in manifest.setdefault("video_ids", []):
            manifest["video_ids"].append(video_id)
        manifest["updated_at"] = utc_now_iso()
        _atomic_write_json(path, manifest)

    def link_to_collection(self, video_id: str, collection_name: str, query: str = "") -> dict[str, Any]:
        """Reference an existing physical asset from another collection without re-downloading."""
        slug = slugify(collection_name or query)
        display_name = (collection_name or query or slug).strip()

        with self._lock:
            index = self._load_index()
            assets = index.setdefault("assets", {})
            entry = assets.get(video_id)
            if not entry:
                raise KeyError(f"Asset '{video_id}' does not exist in library index.")

            collections = entry.setdefault("collections", [])
            if slug not in collections:
                collections.append(slug)
            self._save_index(index)

            # Mirror collection reference inside the asset's canonical metadata.json.
            meta_path = Path(entry["metadata_file"])
            if meta_path.is_file():
                meta = _read_json(meta_path, {})
                meta_cols = meta.setdefault("collections", [])
                if slug not in meta_cols:
                    meta_cols.append(slug)
                meta["updated_at"] = utc_now_iso()
                _atomic_write_json(meta_path, meta)

            self._update_collection_manifest(slug, display_name, query, video_id)
            return dict(entry)

    def register_asset(
        self,
        video: dict[str, Any],
        collection_name: str,
        query: str,
        authorization: dict[str, Any],
        media_info: dict[str, Any],
        video_path: Path,
        thumbnail_path: Path | None,
    ) -> dict[str, Any]:
        """Save canonical metadata.json and register a newly downloaded physical asset."""
        video_id = video["video_id"]
        slug = slugify(collection_name or query)
        display_name = (collection_name or query or slug).strip()
        a_dir = self.asset_dir(video_id)
        meta_path = a_dir / "metadata.json"

        with self._lock:
            index = self._load_index()
            assets = index.setdefault("assets", {})
            existing = assets.get(video_id, {})
            collections = list(existing.get("collections", []))
            if slug not in collections:
                collections.append(slug)

            now = utc_now_iso()
            metadata: dict[str, Any] = {
                "schema_version": 1,
                "video_id": video_id,
                "provider": video.get("provider", "youtube"),
                "url": video.get("url", ""),
                "title": video.get("title", ""),
                "channel": video.get("channel", ""),
                "channel_id": video.get("channel_id", ""),
                "published_at": video.get("published_at", ""),
                "duration_seconds": video.get("duration_seconds", 0),
                "duration_formatted": video.get("duration_formatted", "0:00"),
                "view_count": video.get("view_count"),
                "description": video.get("description", ""),
                "thumbnail_url": video.get("thumbnail_url", ""),
                "discovery_query": query,
                "collections": collections,
                "downloaded_at": now,
                "updated_at": now,
                "authorization": authorization,
                "files": {
                    "asset_dir": str(a_dir),
                    "video_file": str(video_path),
                    "thumbnail_file": str(thumbnail_path) if thumbnail_path else None,
                    "metadata_file": str(meta_path),
                },
                "media_info": media_info,
                "analysis": {
                    "status": "not_run",
                    "updated_at": None,
                    "report": None,
                },
            }
            _atomic_write_json(meta_path, metadata)

            entry = {
                "video_id": video_id,
                "provider": metadata["provider"],
                "title": metadata["title"],
                "channel": metadata["channel"],
                "url": metadata["url"],
                "asset_dir": str(a_dir),
                "video_file": str(video_path),
                "thumbnail_file": str(thumbnail_path) if thumbnail_path else None,
                "metadata_file": str(meta_path),
                "collections": collections,
                "downloaded_at": now,
                "analysis_status": "not_run",
            }
            assets[video_id] = entry
            self._save_index(index)
            self._update_collection_manifest(slug, display_name, query, video_id)
            return metadata

    def summary(self) -> dict[str, Any]:
        """Return counts and collection list for the UI."""
        with self._lock:
            index = self._load_index()
            assets = index.get("assets", {})
            collections: list[dict[str, Any]] = []
            if self.collections_dir.is_dir():
                for manifest_path in sorted(self.collections_dir.glob("*/collection.json")):
                    data = _read_json(manifest_path, {})
                    if not data:
                        continue
                    collections.append(
                        {
                            "slug": data.get("slug", manifest_path.parent.name),
                            "name": data.get("name", manifest_path.parent.name),
                            "queries": data.get("queries", []),
                            "video_count": len(data.get("video_ids", [])),
                            "video_ids": data.get("video_ids", []),
                            "updated_at": data.get("updated_at"),
                        }
                    )
            return {
                "total_assets": len(assets),
                "collections": collections,
                "assets": list(assets.values()),
            }


def default_store() -> LibraryStore:
    ensure_library_dirs()
    return LibraryStore()
