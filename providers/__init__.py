"""Discovery provider registry."""

from __future__ import annotations

from config import YOUTUBE_API_KEY
from providers.base import DiscoveryProvider, DiscoveryResult, ProviderConfigError, ProviderError
from providers.youtube import YouTubeDiscoveryProvider


def build_providers() -> dict[str, DiscoveryProvider]:
    """Instantiate all registered discovery providers."""
    return {
        "youtube": YouTubeDiscoveryProvider(api_key=YOUTUBE_API_KEY),
    }


def get_provider(name: str = "youtube") -> DiscoveryProvider:
    """Return a discovery provider by name."""
    providers = build_providers()
    key = (name or "youtube").strip().lower()
    if key not in providers:
        available = ", ".join(sorted(providers))
        raise KeyError(f"Unknown discovery provider '{name}'. Available: {available}")
    return providers[key]


def list_providers() -> list[dict[str, object]]:
    """Return summary metadata for all registered discovery providers."""
    return [
        {
            "name": p.name,
            "display_name": p.display_name,
            "configured": p.is_configured(),
        }
        for p in build_providers().values()
    ]


__all__ = [
    "DiscoveryProvider",
    "DiscoveryResult",
    "ProviderConfigError",
    "ProviderError",
    "get_provider",
    "list_providers",
]
