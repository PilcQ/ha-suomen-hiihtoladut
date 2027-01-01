"""UV index of a trail area.

The main source is the Copernicus (CAMS) forecast from Open-Meteo at the area's
own coordinates, clouds included. When it cannot be fetched, the latest
measurement of the nearest UV station of the Finnish Meteorological Institute is
used: FMI has only five, and its open forecasts carry no UV index.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
import json
import logging
import math
from typing import Any
from xml.etree import ElementTree as ET

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from .store import AreaStore

_LOGGER = logging.getLogger(__name__)

OPEN_METEO_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
# The model is updated every 12 hours.
FORECAST_REFRESH = timedelta(hours=6)
FORECAST_MAX_AGE = timedelta(hours=24)

SOURCE_FORECAST = "open_meteo"
SOURCE_STATION = "fmi_station"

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


def uv_index(value: float) -> int:
    """Whole-number index, halves rounded up."""
    return int(value + 0.5)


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
            text = await asyncio.to_thread((await resp.read()).decode, resp.charset or "utf-8")
    except (ClientError, TimeoutError) as err:
        reason = (
            f"HTTP {err.status}" if isinstance(err, ClientResponseError) else type(err).__name__
        )
        raise UvError(f"FMI request failed: {reason}") from None
    try:
        return await asyncio.to_thread(parse_uv, text)
    except ET.ParseError as err:
        raise UvError(f"FMI returned invalid XML: {err}") from err


@dataclass(frozen=True, slots=True)
class UvForecast:
    """Hourly UV forecast of one place."""

    fetched: datetime
    hours: list[tuple[datetime, float]]

    def value_at(self, now: datetime) -> float | None:
        """Forecast for this moment, interpolated between the hours."""
        for (start, before), (end, after) in pairwise(self.hours):
            if start <= now <= end:
                return before + (after - before) * ((now - start) / (end - start))
        return None

    def peak(self, now: datetime) -> tuple[datetime, float] | None:
        """Highest hour of the local day."""
        today = dt_util.as_local(now).date()
        hours = [h for h in self.hours if dt_util.as_local(h[0]).date() == today]
        return max(hours, key=lambda h: h[1], default=None)


@dataclass(frozen=True, slots=True)
class UvData:
    """UV index now, and the highest one of today when it is forecast."""

    value: float
    source: str
    peak: float | None = None
    peak_time: datetime | None = None
    reading: UvReading | None = None

    @property
    def index(self) -> int:
        """UV index now."""
        return uv_index(self.value)

    @property
    def level(self) -> str:
        """Exposure category now."""
        return next(name for limit, name in LEVELS if self.index >= limit)

    @property
    def peak_index(self) -> int | None:
        """Highest UV index of today."""
        # The rounded peak must never be below the value shown for the moment.
        return None if self.peak is None else max(uv_index(self.peak), self.index)


def parse_forecast(data: dict[str, Any], fetched: datetime) -> UvForecast:
    """Read an Open-Meteo response with Unix timestamps."""
    try:
        hourly = data["hourly"]
        hours = [
            (datetime.fromtimestamp(time, UTC), max(float(value), 0.0))
            for time, value in zip(hourly["time"], hourly["uv_index"], strict=True)
            if value is not None
        ]
    except (KeyError, TypeError, ValueError) as err:
        raise UvError(f"Open-Meteo returned unexpected data: {type(err).__name__}") from None
    if not hours:
        raise UvError("Open-Meteo returned no UV index")
    return UvForecast(fetched, hours)


async def async_fetch_forecast(session: ClientSession, position: tuple[float, float]) -> UvForecast:
    """Fetch the hourly UV forecast of today and tomorrow."""
    params = {
        "latitude": f"{position[0]:.2f}",
        "longitude": f"{position[1]:.2f}",
        "hourly": "uv_index",
        "forecast_days": "2",
        "timezone": "GMT",
        "timeformat": "unixtime",
    }
    try:
        async with session.get(OPEN_METEO_URL, params=params, timeout=TIMEOUT) as resp:
            if resp.status != 200:
                raise UvError(f"Open-Meteo answered with status {resp.status}")
            data = await asyncio.to_thread(json.loads, await resp.read())
    except (ClientError, TimeoutError, ValueError) as err:
        raise UvError(f"Open-Meteo request failed: {type(err).__name__}") from err
    return await asyncio.to_thread(parse_forecast, data, dt_util.utcnow())


class UvCoordinator(DataUpdateCoordinator[UvData | None]):
    """Keep the area's UV index up to date."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: ClientSession,
        position: Callable[[], tuple[float, float] | None],
        store: AreaStore,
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
        self._store = store
        self._forecast = store.get(
            "uv", lambda saved: UvForecast(saved["fetched"], [(t, v) for t, v in saved["hours"]])
        )
        self.data = self._from_forecast(dt_util.utcnow())

    def _from_forecast(self, now: datetime) -> UvData | None:
        """UV index of the moment from the latest forecast, if it still covers it."""
        if (
            (forecast := self._forecast) is None
            or now - forecast.fetched >= FORECAST_MAX_AGE
            or (value := forecast.value_at(now)) is None
        ):
            return None
        peak_time, peak = forecast.peak(now) or (None, None)
        return UvData(value, SOURCE_FORECAST, peak, peak_time)

    async def _async_update_data(self) -> UvData | None:
        if (position := self._position()) is None:
            return None
        now = dt_util.utcnow()
        # Fetched rarely, but the index of the moment is worked out on every update.
        if self._forecast is None or now - self._forecast.fetched >= FORECAST_REFRESH:
            try:
                self._forecast = await async_fetch_forecast(self._session, position)
                await self._store.async_set("uv", self._forecast)
            except UvError as err:
                _LOGGER.debug("No UV forecast: %s", err)
        if (data := self._from_forecast(now)) is not None:
            return data

        try:
            readings = await async_fetch_uv(self._session)
        except UvError as err:
            raise UpdateFailed(str(err)) from err
        if (reading := nearest_reading(readings, position, now)) is None:
            return None
        return UvData(reading.value, SOURCE_STATION, reading=reading)
