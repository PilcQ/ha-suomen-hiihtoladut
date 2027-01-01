"""Common data model and interface that every trail data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from collections.abc import Container, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
import json
from typing import Any, Self

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .text import plain_text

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
    #: The source's own status, before a recent grooming upgraded it to groomed.
    reported: TrailStatus | None = None

    def __post_init__(self) -> None:
        """Clean the free texts here, so that it covers every source and saved data."""
        self.name = plain_text(self.name) or self.id
        self.condition = plain_text(self.condition)
        self.notes = plain_text(self.notes)
        if isinstance(description := self.extra.get("description"), str):
            self.extra = self.extra | {"description": plain_text(description)}

    @classmethod
    def from_saved(cls, data: dict[str, Any]) -> Self:
        """Rebuild a trail that was saved on disk."""
        reported = data.get("reported")
        return cls(
            **data
            | {
                "status": TrailStatus(data["status"]),
                "style": SkiStyle(data["style"]),
                "reported": TrailStatus(reported) if reported else None,
            }
        )

    @property
    def confirmed_at(self) -> datetime | None:
        """Latest time the source says someone worked on or checked the trail."""
        times = (self.last_groomed, self.extra.get("condition_updated"))
        return max((t for t in times if isinstance(t, datetime)), default=None)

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


class ProviderDataError(ProviderError):
    """Raised when the source answers, but not in the format we know."""


#: Values of the "limitation" attribute: the trail is open, but not in normal shape.
LIMITED_PREPARED = "prepared"  # base laid, no tracks yet
LIMITED_POOR = "poor"

#: Raised by a provider that meets data it was not written for.
UNEXPECTED_DATA = (AttributeError, LookupError, TypeError, ValueError)


def groomed_or(status: TrailStatus, last_groomed: datetime | None, now: datetime) -> TrailStatus:
    """Upgrade an open/unknown trail to groomed when maintained recently."""
    if (
        status is not TrailStatus.CLOSED
        and last_groomed is not None
        and now - last_groomed <= GROOMED_WINDOW
    ):
        return TrailStatus.GROOMED
    return status


def describe(data: Any, depth: int = 4) -> Any:
    """Structure of a JSON document without its values: safe for diagnostics."""
    if isinstance(data, dict):
        return {k: describe(v, depth - 1) for k, v in data.items()} if depth else "dict"
    if isinstance(data, list):
        # The length and the first item, which stands for the rest.
        return [len(data), *(describe(item, depth - 1) for item in data[:1])] if depth else "list"
    return type(data).__name__


def expect[T](data: Any, kind: type[T], what: str) -> T:
    """Return data when it is of the expected type, else report a changed format."""
    if not isinstance(data, kind):
        raise ProviderDataError(f"{what}: expected {kind.__name__}, got {type(data).__name__}")
    return data


def unrecognised(values: Iterable[str | None], known: Container[str], what: str) -> str | None:
    """Describe a changed vocabulary: there are values, but none that we know."""
    found = {v for v in values if v}
    if not found or any(v in known for v in found):
        return None
    return f"unknown {what}: {', '.join(sorted(map(str, found))[:5])}"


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
        #: Set by a fetch that worked but whose contents were not fully understood.
        self.data_problem: str | None = None
        #: Address of each area's own service, for sources that have to look it up.
        self.addresses: dict[str, str] = {}
        #: Latest response of each address, for diagnostics.
        self.responses: dict[str, dict[str, Any]] = {}

    async def _get(self, url: str, params: dict[str, str] | None) -> bytes:
        """GET a document, turning every failure into ProviderError."""
        record = self.responses[url.partition("?")[0]] = {"time": dt_util.utcnow().isoformat()}
        try:
            async with self._session.get(url, params=params, timeout=TIMEOUT) as resp:
                record["status"] = resp.status
                record["content_type"] = resp.headers.get("Content-Type")
                resp.raise_for_status()
                body = await resp.read()
        except (ClientError, TimeoutError) as err:
            # The text of the error can hold the whole query, so only its kind is kept.
            record["error"] = (
                f"HTTP {err.status}" if isinstance(err, ClientResponseError) else type(err).__name__
            )
            raise ProviderError(
                f"{self.name}: request to {url} failed: {record['error']}"
            ) from None
        record["bytes"] = len(body)
        return body

    async def _get_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        """GET a JSON document."""
        body = await self._get(url, params)
        try:
            data = await asyncio.to_thread(json.loads, body)
        except ValueError:
            raise ProviderDataError(f"{self.name}: {url} did not return JSON") from None
        self.responses[url.partition("?")[0]]["structure"] = await asyncio.to_thread(describe, data)
        return data

    async def _get_text(self, url: str, params: dict[str, str] | None = None) -> str:
        """GET a text document (XML)."""
        body = await self._get(url, params)
        content_type = self.responses[url.partition("?")[0]].get("content_type") or ""
        charset = content_type.lower().partition("charset=")[2].partition(";")[0].strip(" \"'")
        try:
            return await asyncio.to_thread(body.decode, charset or "utf-8")
        except (LookupError, UnicodeDecodeError):
            raise ProviderDataError(f"{self.name}: {url} is not readable text") from None

    @abstractmethod
    async def async_get_areas(self) -> list[Area]:
        """Return the areas (municipalities, resorts) this source covers."""

    @abstractmethod
    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Return every trail of an area with its current status."""
