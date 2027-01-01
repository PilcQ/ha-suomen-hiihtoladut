"""Ulkoliikunta.fi: the Helsinki region Palvelukartta (Service Map) API.

Official open API: https://api.hel.fi/servicemap/v2/
Trails are units of service 191 (ski tracks) and 318 (dog skijoring tracks).
Their condition comes from the unit's ``observations``.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import Any

from homeassistant.util import dt as dt_util

from . import register
from .base import (
    LIMITED_PREPARED,
    Area,
    ProviderDataError,
    SkiStyle,
    Trail,
    TrailProvider,
    TrailStatus,
    expect,
    groomed_or,
    unrecognised,
)

_LOGGER = logging.getLogger(__name__)

API_URL = "https://api.hel.fi/servicemap/v2"
SERVICE_SKI_TRACKS = 191
SERVICE_DOG_SKI_TRACKS = 318
SERVICES = (SERVICE_SKI_TRACKS, SERVICE_DOG_SKI_TRACKS)
MAX_PAGES = 10

CONDITION_STATUS = {
    "closed": TrailStatus.CLOSED,
    "snowless": TrailStatus.CLOSED,
    "good": TrailStatus.OPEN,
    "satisfactory": TrailStatus.OPEN,
    "groomed": TrailStatus.OPEN,  # base laid, no tracks yet
}

LIMITED = {"groomed": LIMITED_PREPARED}


def _text(value: Any, lang: str = "fi") -> str | None:
    """Pick a language from a translated field."""
    if isinstance(value, dict):
        return value.get(lang) or value.get("fi") or next(iter(value.values()), None)
    return value if isinstance(value, str) else None


def _latest(observations: list[dict[str, Any]], prop: str) -> dict[str, Any] | None:
    matches = [o for o in observations if o.get("property") == prop]
    return max(matches, key=lambda o: o.get("time") or "", default=None)


def _time(observation: dict[str, Any] | None) -> datetime | None:
    if not observation or not observation.get("time"):
        return None
    return dt_util.parse_datetime(observation["time"])


def parse_unit(unit: dict[str, Any], now: datetime) -> Trail:
    """Turn one Service Map unit into a Trail."""
    observations = unit.get("observations") or []
    extra = unit.get("extra") or {}

    condition = _latest(observations, "ski_trail_condition")
    maintenance = _latest(observations, "ski_trail_maintenance")
    notice = _latest(observations, "notice")

    last_groomed = _time(maintenance)
    status = TrailStatus.UNKNOWN
    if condition:
        status = CONDITION_STATUS.get(condition.get("value"), TrailStatus.UNKNOWN)
    reported, status = status, groomed_or(status, last_groomed, now)

    classic = bool(extra.get("lipas.skiTrackTraditional"))
    freestyle = bool(extra.get("lipas.skiTrackFreestyle"))
    style = (
        SkiStyle.BOTH
        if classic and freestyle
        else SkiStyle.CLASSIC
        if classic
        else SkiStyle.FREESTYLE
        if freestyle
        else SkiStyle.UNKNOWN
    )

    lit_km = extra.get("lipas.litRouteLengthKm")
    length = extra.get("lipas.routeLengthKm")

    return Trail(
        id=str(unit["id"]),
        name=_text(unit.get("name")) or str(unit["id"]),
        status=status,
        last_groomed=last_groomed,
        style=style,
        length_km=float(length) if length is not None else None,
        lit=(lit_km > 0) if isinstance(lit_km, int | float) else None,
        condition=_text(condition.get("name")) if condition else None,
        notes=_text(notice.get("value")) if notice else None,
        url=f"https://palvelukartta.hel.fi/fi/unit/{unit['id']}",
        extra={
            "condition_updated": _time(condition),
            "description": extra.get("lipas.infoFi"),
            "limitation": LIMITED.get(condition.get("value")) if condition else None,
        },
        reported=reported,
    )


def parse_units(units: list[dict[str, Any]], now: datetime) -> tuple[list[Trail], list[str | None]]:
    """Parse every unit and collect the condition values. Run in a thread."""
    trails: list[Trail] = []
    values: list[str | None] = []
    for unit in units:
        try:
            trails.append(parse_unit(unit, now))
            condition = _latest(unit.get("observations") or [], "ski_trail_condition")
            values.append(condition.get("value") if condition else None)
        except (AttributeError, KeyError, TypeError, ValueError):
            _LOGGER.debug("Skipping malformed unit %s", unit)
    return trails, values


@register
class UlkoliikuntaProvider(TrailProvider):
    """Ulkoliikunta.fi / Palvelukartta API (Helsinki region)."""

    key = "ulkoliikunta"
    name = "Ulkoliikunta.fi (pääkaupunkiseutu)"

    async def async_get_areas(self) -> list[Area]:
        """Municipalities that have ski trails, from the services' unit counts."""
        results = await asyncio.gather(
            *(self._get_json(f"{API_URL}/service/{sid}/") for sid in SERVICES)
        )
        names: set[str] = set()
        for service in results:
            names.update((service.get("unit_count") or {}).get("municipality") or {})
        return [Area(id=n, name=n.title()) for n in sorted(names)]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """All trails of a municipality, following pagination."""
        self.data_problem = None
        params: dict[str, str] | None = {
            "service": ",".join(str(s) for s in SERVICES),
            "municipality": area_id,
            "include": "observations",
            "only": "name,www,extra,municipality,services",
            "page_size": "500",
            "format": "json",
        }
        url: str | None = f"{API_URL}/unit/"
        units: list[dict[str, Any]] = []
        for _ in range(MAX_PAGES):
            if url is None:
                break
            page = expect(await self._get_json(url, params), dict, "unit list")
            units.extend(expect(page.get("results"), list, "unit list results"))
            url, params = page.get("next"), None

        trails, values = await asyncio.to_thread(parse_units, units, dt_util.utcnow())
        if units and not trails:
            raise ProviderDataError(f"none of the {len(units)} ski tracks could be read")
        self.data_problem = unrecognised(values, CONDITION_STATUS, "condition values")
        return trails
