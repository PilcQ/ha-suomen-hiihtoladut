"""Registry of trail data sources."""

from __future__ import annotations

from aiohttp import ClientSession

from .base import (
    LIMITED_POOR,
    LIMITED_PREPARED,
    UNEXPECTED_DATA,
    Area,
    ProviderDataError,
    ProviderError,
    SkiStyle,
    Trail,
    TrailProvider,
    TrailStatus,
)

PROVIDERS: dict[str, type[TrailProvider]] = {}


def register(provider: type[TrailProvider]) -> type[TrailProvider]:
    """Register a provider class under its key."""
    PROVIDERS[provider.key] = provider
    return provider


def get_provider(key: str, session: ClientSession) -> TrailProvider:
    """Instantiate a registered provider."""
    try:
        return PROVIDERS[key](session)
    except KeyError as err:
        raise ProviderError(f"Unknown provider: {key}") from err


__all__ = [
    "LIMITED_POOR",
    "LIMITED_PREPARED",
    "PROVIDERS",
    "UNEXPECTED_DATA",
    "Area",
    "ProviderDataError",
    "ProviderError",
    "SkiStyle",
    "Trail",
    "TrailProvider",
    "TrailStatus",
    "get_provider",
    "register",
]


# Built-in providers register themselves on import.
from . import fluent, tekla_wfs, ulkoliikunta  # noqa: E402, F401
