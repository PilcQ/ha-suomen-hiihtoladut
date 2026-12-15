"""Common data model and interface that every trail data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from aiohttp import ClientSession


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
    extra: dict[str, object] = field(default_factory=dict)


class ProviderError(Exception):
    """Raised when a provider cannot fetch or parse data."""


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

    def __init__(self, session: ClientSession) -> None:
        """Store the shared HTTP session."""
        self._session = session

    @abstractmethod
    async def async_get_areas(self) -> list[Area]:
        """Return the areas (municipalities, resorts) this source covers."""

    @abstractmethod
    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Return every trail of an area with its current status."""
