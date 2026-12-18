"""Common data model and interface that every trail data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
import json
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

#: A trail counts as freshly groomed for this long after maintenance.
GROOMED_WINDOW = timedelta(hours=24)
TIMEOUT = ClientTimeout(total=30)


class TrailStatus(StrEnum):
    """Normalised trail status shared by all providers."""

    GROOMED = "groomed"
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class SkiStyle(StrEnum):
    """Skiing technique the trail is groomed for."""

    CLASSIC = "classic"
    FREESTYLE = "freestyle"
    BOTH = "both"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Area:
    """A municipality or ski resort a provider serves."""

    id: str
    name: str


@dataclass(slots=True)
class Trail:
    """One ski trail, normalised from whatever the source returns."""

    id: str
    name: str
    status: TrailStatus = TrailStatus.UNKNOWN
    last_groomed: datetime | None = None
    style: SkiStyle = SkiStyle.UNKNOWN
    length_km: float | None = None
    lit: bool | None = None
    condition: str | None = None
    notes: str | None = None
    url: str | None = None
    #: Kilometres in use now, when the source reports status per segment.
    open_km: float | None = None
    extra: dict[str, object] = field(default_factory=dict)

    @property
    def is_open(self) -> bool | None:
        """True when skiable, False when closed, None when not known."""
        if self.status is TrailStatus.UNKNOWN:
            return None
        return self.status is not TrailStatus.CLOSED

    @property
    def km_open(self) -> float | None:
        """Open kilometres, falling back to the whole length of an open trail."""
        if self.open_km is not None:
            return self.open_km
        if self.is_open is None or self.length_km is None:
            return None
        return self.length_km if self.is_open else 0.0


class ProviderError(Exception):
    """Raised when a provider cannot fetch or parse data."""


def groomed_or(status: TrailStatus, last_groomed: datetime | None, now: datetime) -> TrailStatus:
    """Upgrade an open/unknown trail to groomed when maintained recently."""
    if (
        status is not TrailStatus.CLOSED
        and last_groomed is not None
        and now - last_groomed <= GROOMED_WINDOW
    ):
        return TrailStatus.GROOMED
    return status


class TrailProvider(ABC):
    """Base class for a trail data source.

    A provider turns one source (Ulkoliikunta.fi, Fluent Outdoors, a city's
    own map service...) into the shared ``Trail`` model, so the coordinator
    and entities never depend on a source's own format.
    """

    #: Stable identifier stored in config entries. Never change it.
    key: str
    #: Human readable name shown in the config flow.
    name: str
    #: Polling interval suited to the source, unless the user picks one.
    default_scan_interval: timedelta | None = None

    def __init__(self, session: ClientSession) -> None:
        """Store the shared HTTP session."""
        self._session = session

    async def _get_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        """GET a JSON document, turning every failure into ProviderError."""
        try:
            async with self._session.get(url, params=params, timeout=TIMEOUT) as resp:
                resp.raise_for_status()
                return await asyncio.to_thread(json.loads, await resp.read())
        except (ClientError, TimeoutError, ValueError) as err:
            raise ProviderError(f"{self.name}: request to {url} failed: {err}") from err

    async def _get_text(self, url: str, params: dict[str, str] | None = None) -> str:
        """GET a text document (XML), turning every failure into ProviderError."""
        try:
            async with self._session.get(url, params=params, timeout=TIMEOUT) as resp:
                resp.raise_for_status()
                return await resp.text()
        except (ClientError, TimeoutError, UnicodeDecodeError) as err:
            raise ProviderError(f"{self.name}: request to {url} failed: {err}") from err

    @abstractmethod
    async def async_get_areas(self) -> list[Area]:
        """Return the areas (municipalities, resorts) this source covers."""

    @abstractmethod
    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Return every trail of an area with its current status."""
