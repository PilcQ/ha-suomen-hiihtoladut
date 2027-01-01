"""Fluent Outdoors (Fluent Progress): map service used by 40+ municipalities.

There is no official developer API. The public map pages read JSON from
``https://<domain>.fluentprogress.fi/outdoors/api/public/...`` and the
Finland Outdoors portal lists every domain. Poll gently and expect changes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from itertools import pairwise
import logging
from math import asin, cos, radians, sin, sqrt
from typing import Any

from homeassistant.util import dt as dt_util

from . import register
from .base import (
    Area,
    ProviderDataError,
    ProviderError,
    Trail,
    TrailProvider,
    TrailStatus,
    expect,
    groomed_or,
    unrecognised,
)

_LOGGER = logging.getLogger(__name__)

DOMAIN_LIST_URL = "https://finlandoutdoors.fi/api/public/domain/list"
SKITRACK = "Skitrack"

STATUS_MAP = {
    "Open": TrailStatus.OPEN,
    "Closed": TrailStatus.CLOSED,
    "Unknown": TrailStatus.UNKNOWN,
    # Skiable, with a restriction that the condition text explains.
    "Prepared": TrailStatus.OPEN,  # base laid, no tracks yet
    "BadCondition": TrailStatus.OPEN,
}
EXPLAINED = ("Prepared", "BadCondition")
IS_OPEN = {True: TrailStatus.OPEN, False: TrailStatus.CLOSED}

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

    value = props.get("status") or ""
    # A status added after this was written still tells whether the trail is open.
    status = STATUS_MAP.get(value) or IS_OPEN.get(props.get("isOpen"), TrailStatus.UNKNOWN)
    status = groomed_or(status, last_groomed, now)

    condition = None
    if (status_id := props.get("statusId")) and status_id in statuses:
        condition = _text(statuses[status_id].get("name"))
    elif value in EXPLAINED:
        named = (s for s in statuses.values() if s.get("identifier") == value)
        condition = _text(next(named, {}).get("name"))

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


def parse_venues(
    features: list[Any],
    ski_types: Any,
    statuses: dict[Any, Any],
    api: str,
    now: datetime,
) -> tuple[list[Trail], list[str | None], int]:
    """Parse the public ski venues. Run in a thread."""
    trails: list[Trail] = []
    values: list[str | None] = []
    malformed = 0
    for feature in features:
        props = feature.get("properties") or {}
        if props.get("typeId") not in ski_types or props.get("isPublic") is False:
            continue
        try:
            trails.append(parse_venue(feature, statuses, api, now))
            values.append(props.get("status"))
        except (KeyError, TypeError, ValueError):
            malformed += 1
            _LOGGER.debug("Skipping malformed venue %s", props.get("id"))
    return trails, values, malformed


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
        #: Areas whose address is looked up again, because the last update failed.
        self._recheck: set[str] = set()

    async def async_get_areas(self) -> list[Area]:
        """Every domain listed by the Finland Outdoors portal."""
        data = expect(await self._get_json(DOMAIN_LIST_URL), dict, "domain list")
        features = expect(data.get("features"), list, "domain list features")
        self._domains.clear()
        self._api.clear()
        for feature in features:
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
        known = self._api.get(area_id)
        if known is None or area_id in self._recheck:
            try:
                await self.async_get_areas()
            except ProviderError:
                if known is None:
                    raise
                # The portal is down, but the area's own service may work.
                return known
            self._recheck.discard(area_id)
        if area_id not in self._api:
            raise ProviderError(f"Fluent Outdoors domain {area_id} not found")
        return self._api[area_id]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Ski tracks of one domain."""
        try:
            return await self._fetch_trails(await self._api_url(area_id))
        except ProviderError:
            # The service may have moved: look its address up again next time.
            self._recheck.add(area_id)
            raise

    async def _fetch_trails(self, api: str) -> list[Trail]:
        self.data_problem = None
        types, status_list, venues = await asyncio.gather(
            self._get_json(f"{api}/public/venue-type/list"),
            self._get_json(f"{api}/public/venue-status/list"),
            self._get_json(f"{api}/public/venue/list"),
        )
        types = expect(types, list, "venue types")
        ski_types = {t["id"] for t in types if t.get("identifier") == SKITRACK}
        if not ski_types:
            return []
        statuses = {s["id"]: s for s in expect(status_list, list, "venue statuses")}
        venues = expect(venues, dict, "venues")

        trails, values, malformed = await asyncio.to_thread(
            parse_venues,
            expect(venues.get("features"), list, "venue features"),
            ski_types,
            statuses,
            api,
            dt_util.utcnow(),
        )
        if malformed and not trails:
            raise ProviderDataError(f"none of the {malformed} ski tracks could be read")
        self.data_problem = unrecognised(values, STATUS_MAP, "status values")
        return trails
