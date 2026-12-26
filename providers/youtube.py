"""YouTube Data API v3 discovery provider."""

from __future__ import annotations

import re
from typing import Any

import requests

from providers.base import (
    DiscoveryProvider,
    DiscoveryResult,
    ProviderConfigError,
    ProviderError,
    format_duration,
)

YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"

_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


def parse_iso8601_duration(value: str) -> int:
    """Parse a YouTube ISO-8601 duration string (e.g. PT4M13S) into seconds."""
    if not value:
        return 0
    match = _ISO_DURATION_RE.match(value)
    if not match:
        return 0
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _pick_best_thumbnail(thumbnails: dict[str, Any]) -> str:
    """Pick the highest-resolution available thumbnail URL."""
    for key in ("high", "medium", "standard", "maxres", "default"):
        entry = thumbnails.get(key)
        if isinstance(entry, dict) and entry.get("url"):
            return str(entry["url"])
    return ""


class YouTubeDiscoveryProvider(DiscoveryProvider):
    """Discovers videos via the official YouTube Data API v3."""

    name = "youtube"
    display_name = "YouTube Data API v3"

    def __init__(self, api_key: str, session: requests.Session | None = None, timeout: int = 15) -> None:
        self.api_key = (api_key or "").strip()
        self.session = session or requests.Session()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _raise_for_api_error(self, response: requests.Response) -> None:
        if response.ok:
            return
        detail = response.reason or f"HTTP {response.status_code}"
        try:
            payload = response.json()
            err = payload.get("error", {})
            msg = err.get("message")
            if msg:
                detail = str(msg)
        except ValueError:
            pass
        raise ProviderError(f"YouTube API request failed ({response.status_code}): {detail}")

    def search(self, query: str, max_results: int = 100) -> list[DiscoveryResult]:
        query = (query or "").strip()
        if not query:
            raise ValueError("Search query must not be empty.")
        if not self.is_configured():
            raise ProviderConfigError(
                "YOUTUBE_API_KEY is not configured. Copy .env.example to .env and add your YouTube Data API v3 key."
            )

        target = max(1, min(int(max_results), 100))
        video_ids: list[str] = []
        seen_ids: set[str] = set()
        page_token: str | None = None

        # Step 1: Paginate search.list (max 50 per page) to collect unique video IDs.
        while len(video_ids) < target:
            page_size = min(50, target - len(video_ids))
            params: dict[str, Any] = {
                "key": self.api_key,
                "part": "id",
                "q": query,
                "type": "video",
                "maxResults": page_size,
                "relevanceLanguage": "en",
            }
            if page_token:
                params["pageToken"] = page_token

            resp = self.session.get(YOUTUBE_SEARCH_URL, params=params, timeout=self.timeout)
            self._raise_for_api_error(resp)
            data = resp.json()

            items = data.get("items", [])
            for item in items:
                vid = item.get("id", {}).get("videoId")
                if vid and vid not in seen_ids:
                    seen_ids.add(vid)
                    video_ids.append(vid)

            page_token = data.get("nextPageToken")
            if not page_token or not items:
                break

        if not video_ids:
            return []

        # Step 2: Hydrate metadata via videos.list in batches of 50.
        # Including 'status' adds 0 extra quota cost and provides status.embeddable.
        details_by_id: dict[str, dict[str, Any]] = {}
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i : i + 50]
            params = {
                "key": self.api_key,
                "part": "snippet,contentDetails,statistics,status",
                "id": ",".join(batch),
            }
            resp = self.session.get(YOUTUBE_VIDEOS_URL, params=params, timeout=self.timeout)
            self._raise_for_api_error(resp)
            for item in resp.json().get("items", []):
                vid = item.get("id")
                if vid:
                    details_by_id[vid] = item

        # Preserve original relevance order from search.list.
        results: list[DiscoveryResult] = []
        for vid in video_ids:
            item = details_by_id.get(vid)
            if not item:
                continue
            snippet = item.get("snippet", {})
            content_details = item.get("contentDetails", {})
            stats = item.get("statistics", {})
            status_info = item.get("status", {})

            duration_secs = parse_iso8601_duration(content_details.get("duration", ""))
            raw_views = stats.get("viewCount")
            view_count = int(raw_views) if raw_views is not None and str(raw_views).isdigit() else None
            embeddable = bool(status_info.get("embeddable", True))

            results.append(
                DiscoveryResult(
                    provider=self.name,
                    video_id=vid,
                    title=snippet.get("title", "Untitled"),
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel=snippet.get("channelTitle", "Unknown channel"),
                    channel_id=snippet.get("channelId", ""),
                    duration_seconds=duration_secs,
                    duration_formatted=format_duration(duration_secs),
                    view_count=view_count,
                    published_at=snippet.get("publishedAt", ""),
                    thumbnail_url=_pick_best_thumbnail(snippet.get("thumbnails", {})),
                    description=snippet.get("description", ""),
                    embeddable=embeddable,
                )
            )

        return results
