"""Fluent Outdoors (Fluent Progress): map service used by 40+ municipalities.

There is no official developer API. The public map pages read JSON from
``https://<domain>.fluentprogress.fi/outdoors/api/public/...`` and the
Finland Outdoors portal lists every domain. Poll gently and expect changes.
"""

from __future__ import annotations

from datetime import datetime
from itertools import pairwise
import logging
from math import asin, cos, radians, sin, sqrt
from typing import Any

from homeassistant.util import dt as dt_util

from . import register
from .base import Area, ProviderError, Trail, TrailProvider, TrailStatus, groomed_or

_LOGGER = logging.getLogger(__name__)

DOMAIN_LIST_URL = "https://finlandoutdoors.fi/api/public/domain/list"
SKITRACK = "Skitrack"

STATUS_MAP = {
    "Open": TrailStatus.OPEN,
    "Closed": TrailStatus.CLOSED,
}

EARTH_RADIUS_KM = 6371.0088


def _haversine_km(a: list[float], b: list[float]) -> float:
    lon1, lat1, lon2, lat2 = map(radians, (a[0], a[1], b[0], b[1]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def geometry_length_km(geometry: dict[str, Any] | None) -> float | None:
    """Length of a (Multi)LineString in kilometres."""
    if not geometry:
        return None
    coords = geometry.get("coordinates") or []
    match geometry.get("type"):
        case "LineString":
            lines = [coords]
        case "MultiLineString":
            lines = coords
        case _:
            return None
    total = sum(_haversine_km(p, q) for line in lines for p, q in pairwise(line))
    return round(total, 2)


def _parse_time(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


def _text(value: Any, lang: str = "fi") -> str | None:
    if isinstance(value, dict):
        return value.get(lang) or value.get("en") or next(iter(value.values()), None)
    return value if isinstance(value, str) else None


def parse_venue(
    feature: dict[str, Any], statuses: dict[str, dict[str, Any]], base_url: str, now: datetime
) -> Trail:
    """Turn one venue feature into a Trail."""
    props = feature["properties"]
    maintenance = props.get("maintenance") or {}
    gps = _parse_time(maintenance.get("latest"))
    manual = _parse_time(maintenance.get("manual"))
    last_groomed = max((t for t in (gps, manual) if t is not None), default=None)
    source = None
    if last_groomed is not None:
        source = "gps" if last_groomed == gps else "manual"

    status = STATUS_MAP.get(props.get("status") or "", TrailStatus.UNKNOWN)
    status = groomed_or(status, last_groomed, now)

    condition = None
    if (status_id := props.get("statusId")) and status_id in statuses:
        condition = _text(statuses[status_id].get("name"))

    site = base_url.removesuffix("/api")
    return Trail(
        id=props["id"],
        name=props.get("name") or props["id"],
        status=status,
        last_groomed=last_groomed,
        length_km=geometry_length_km(feature.get("geometry")),
        condition=condition,
        notes=props.get("description") or None,
        url=f"{site}/?venue={props['id']}",
        extra={"maintenance_source": source},
    )


@register
class FluentProvider(TrailProvider):
    """Fluent Outdoors municipalities and resorts."""

    key = "fluent"
    name = "Fluent Outdoors"

    def __init__(self, session) -> None:
        """Initialise with an empty domain cache."""
        super().__init__(session)
        self._domains: dict[str, Area] = {}
        self._api: dict[str, str] = {}

    async def async_get_areas(self) -> list[Area]:
        """Every domain listed by the Finland Outdoors portal."""
        data = await self._get_json(DOMAIN_LIST_URL)
        self._domains.clear()
        self._api.clear()
        for feature in data.get("features") or []:
            props = feature.get("properties") or {}
            key, api = props.get("key"), props.get("outdoors")
            if not key or not api:
                continue
            name = props.get("name") or key
            if name.isupper():  # e.g. "HKILIV"
                name = key.title()
            self._domains[key] = Area(id=key, name=name)
            self._api[key] = api.rstrip("/")
        return sorted(self._domains.values(), key=lambda a: a.name)

    async def _api_url(self, area_id: str) -> str:
        if area_id not in self._api:
            await self.async_get_areas()
        if area_id not in self._api:
            raise ProviderError(f"Fluent Outdoors domain {area_id} not found")
        return self._api[area_id]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Ski tracks of one domain."""
        api = await self._api_url(area_id)
        types = await self._get_json(f"{api}/public/venue-type/list")
        ski_types = {t["id"] for t in types if t.get("identifier") == SKITRACK}
        if not ski_types:
            return []
        statuses = {s["id"]: s for s in await self._get_json(f"{api}/public/venue-status/list")}
        venues = await self._get_json(f"{api}/public/venue/list")

        now = dt_util.utcnow()
        trails: list[Trail] = []
        for feature in venues.get("features") or []:
            props = feature.get("properties") or {}
            if props.get("typeId") not in ski_types or props.get("isPublic") is False:
                continue
            try:
                trails.append(parse_venue(feature, statuses, api, now))
            except (KeyError, TypeError, ValueError):
                _LOGGER.debug("Skipping malformed venue %s", props.get("id"))
        return trails
