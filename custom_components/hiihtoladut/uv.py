"""UV index measured by the Finnish Meteorological Institute (open data WFS).

FMI's open forecasts carry no UV index, so the nearest UV station is used.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from xml.etree import ElementTree as ET

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

_LOGGER = logging.getLogger(__name__)

FMI_WFS_URL = "https://opendata.fmi.fi/wfs"
STORED_QUERY = "fmi::observations::radiation::simple"
PARAMETER = "UVB_U"
FINLAND_BBOX = "19,59,32,71"
NS = {"BsWfs": "http://xml.fmi.fi/schema/wfs/2.0", "gml": "http://www.opengis.net/gml/3.2"}
TIMEOUT = ClientTimeout(total=30)
SCAN_INTERVAL = timedelta(minutes=30)
LOOKBACK = timedelta(hours=1)
MAX_AGE = timedelta(hours=1)
# Covers all of Finland from the nearest station, but not a station at the other end.
MAX_DISTANCE_KM = 300

# The response has no station names, only positions.
STATION_NAMES: dict[tuple[float, float], str] = {
    (59.78, 21.37): "Parainen Utö",
    (60.2, 24.96): "Helsinki Kumpula",
    (60.81, 23.5): "Jokioinen Ilmala",
    (64.11, 28.34): "Sotkamo Kuolaniemi",
    (67.37, 26.63): "Sodankylä Tähtelä",
}

# WHO exposure categories, the same limits as on the card.
LEVELS: tuple[tuple[int, str], ...] = ((8, "very_high"), (6, "high"), (3, "moderate"), (0, "low"))


class UvError(Exception):
    """UV index could not be fetched."""


@dataclass(frozen=True, slots=True)
class UvReading:
    """Latest UV index of one station."""

    value: float
    observed: datetime
    latitude: float
    longitude: float
    distance_km: float | None = None

    @property
    def station(self) -> str | None:
        """Station name, if known."""
        return STATION_NAMES.get((round(self.latitude, 2), round(self.longitude, 2)))

    @property
    def index(self) -> int:
        """Whole-number index, halves rounded up."""
        return int(self.value + 0.5)

    @property
    def level(self) -> str:
        """Exposure category."""
        return next(name for limit, name in LEVELS if self.index >= limit)

    def is_fresh(self, now: datetime) -> bool:
        """Whether the measurement still describes the present."""
        return abs(now - self.observed) <= MAX_AGE


def parse_uv(xml: str) -> list[UvReading]:
    """Return the newest valid measurement of every station."""
    latest: dict[tuple[float, float], UvReading] = {}
    for element in ET.fromstring(xml).iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        time = element.findtext("BsWfs:Time", default="", namespaces=NS)
        pos = element.findtext(".//gml:pos", default="", namespaces=NS).split()
        observed = dt_util.parse_datetime(time)
        try:
            value = float(element.findtext("BsWfs:ParameterValue", default="", namespaces=NS))
            lat, lon = map(float, pos)
        except ValueError:
            continue
        if observed is None or math.isnan(value):
            continue
        previous = latest.get((lat, lon))
        if previous is None or observed > previous.observed:
            latest[lat, lon] = UvReading(max(value, 0.0), observed, lat, lon)
    return list(latest.values())


def nearest_reading(
    readings: list[UvReading], position: tuple[float, float], now: datetime
) -> UvReading | None:
    """Return the fresh measurement closest to the position."""
    candidates = [
        UvReading(r.value, r.observed, r.latitude, r.longitude, round(meters / 1000))
        for r in readings
        if r.is_fresh(now)
        and (meters := distance(*position, r.latitude, r.longitude)) is not None
        and meters <= MAX_DISTANCE_KM * 1000
    ]
    return min(candidates, key=lambda r: r.distance_km or 0, default=None)


async def async_fetch_uv(session: ClientSession) -> list[UvReading]:
    """Fetch the latest UV index of all Finnish stations."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "getFeature",
        "storedquery_id": STORED_QUERY,
        "bbox": FINLAND_BBOX,
        "parameters": PARAMETER,
        "timestep": "10",
        "starttime": (dt_util.utcnow() - LOOKBACK).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        async with session.get(FMI_WFS_URL, params=params, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            text = await resp.text()
    except (ClientError, TimeoutError) as err:
        raise UvError(f"FMI request failed: {err}") from err
    try:
        return await asyncio.to_thread(parse_uv, text)
    except ET.ParseError as err:
        raise UvError(f"FMI returned invalid XML: {err}") from err


class UvCoordinator(DataUpdateCoordinator[UvReading | None]):
    """Poll FMI for the UV index nearest to the area."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: ClientSession,
        position: Callable[[], tuple[float, float] | None],
    ) -> None:
        """Set up the coordinator; the position comes from the area's weather forecast."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"hiihtoladut_uv_{entry.unique_id}",
            update_interval=SCAN_INTERVAL,
        )
        self._session = session
        self._position = position

    async def _async_update_data(self) -> UvReading | None:
        if (position := self._position()) is None:
            return None
        try:
            readings = await async_fetch_uv(self._session)
        except UvError as err:
            raise UpdateFailed(str(err)) from err
        return nearest_reading(readings, position, dt_util.utcnow())
