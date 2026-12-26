"""Base interfaces and data models for modular video discovery providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


class ProviderError(RuntimeError):
    """Raised when a discovery provider fails to fetch results."""


class ProviderConfigError(ProviderError):
    """Raised when a discovery provider is missing required configuration."""


@dataclass
class DiscoveryResult:
    """Normalized video metadata returned by any discovery provider."""

    provider: str
    video_id: str
    title: str
    url: str
    channel: str
    channel_id: str = ""
    duration_seconds: int = 0
    duration_formatted: str = "0:00"
    view_count: int | None = None
    published_at: str = ""
    thumbnail_url: str = ""
    description: str = ""
    embeddable: bool = True
    already_in_library: bool = False
    existing_collections: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def format_duration(seconds: int | None) -> str:
    """Format seconds as M:SS or H:MM:SS."""
    if seconds is None or seconds < 0:
        return "0:00"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class DiscoveryProvider(ABC):
    """Abstract interface implemented by all video discovery providers."""

    name: str = "base"
    display_name: str = "Base Provider"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required credentials/settings are present."""

    @abstractmethod
    def search(self, query: str, max_results: int = 100) -> list[DiscoveryResult]:
        """Search for videos matching query and return up to max_results items."""
