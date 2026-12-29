"""Current weather and hourly forecast from FMI open data."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import math
from xml.etree import ElementTree as ET

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

FMI_WFS_URL = "https://opendata.fmi.fi/wfs"
OBSERVATIONS = "fmi::observations::weather::simple"
FORECAST = "fmi::forecast::edited::weather::scandinavia::point::simple"
NS = {"BsWfs": "http://xml.fmi.fi/schema/wfs/2.0", "gml": "http://www.opengis.net/gml/3.2"}
TIMEOUT = ClientTimeout(total=30)
SCAN_INTERVAL = timedelta(minutes=30)
FORECAST_HOURS = 24

# FMI WeatherSymbol3 -> Home Assistant weather condition.
SYMBOL_CONDITION: dict[int, str] = {
    1: "sunny",
    2: "partlycloudy",
    3: "cloudy",
    21: "rainy",
    22: "rainy",
    23: "pouring",
    31: "rainy",
    32: "rainy",
    33: "pouring",
    41: "snowy",
    42: "snowy",
    43: "snowy",
    51: "snowy",
    52: "snowy",
    53: "snowy",
    61: "lightning-rainy",
    62: "lightning-rainy",
    63: "lightning-rainy",
    64: "lightning-rainy",
    71: "snowy-rainy",
    72: "snowy-rainy",
    73: "snowy-rainy",
    81: "snowy-rainy",
    82: "snowy-rainy",
    83: "snowy-rainy",
    91: "fog",
    92: "fog",
}


class FmiWeatherError(Exception):
    """Weather could not be fetched."""


@dataclass(frozen=True, slots=True)
class ForecastHour:
    """One forecast hour."""

    time: datetime
    temperature: float | None
    condition: str | None


@dataclass(slots=True)
class FmiWeather:
    """Latest observation plus the hourly forecast."""

    temperature: float | None = None
    wind_speed: float | None = None
    humidity: float | None = None
    observed: datetime | None = None
    condition: str | None = None
    position: tuple[float, float] | None = None
    forecast: list[ForecastHour] = field(default_factory=list)


def symbol_to_condition(symbol: float | None) -> str | None:
    """Map an FMI WeatherSymbol3 value to a HA condition."""
    if symbol is None or math.isnan(symbol):
        return None
    return SYMBOL_CONDITION.get(int(symbol))


def parse_series(xml: str) -> dict[str, list[tuple[datetime, float]]]:
    """Parameter name -> time-sorted (time, value) pairs, NaN values dropped."""
    series: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for el in ET.fromstring(xml).iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        name = el.findtext("BsWfs:ParameterName", namespaces=NS)
        value = el.findtext("BsWfs:ParameterValue", namespaces=NS)
        time = el.findtext("BsWfs:Time", namespaces=NS)
        if not name or value is None or time is None:
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        when = dt_util.parse_datetime(time)
        if when is None or math.isnan(number):
            continue
        series[name].append((when, number))
    for values in series.values():
        values.sort(key=lambda p: p[0])
    return dict(series)


def parse_position(xml: str) -> tuple[float, float] | None:
    """Latitude and longitude of the first element: where FMI places the municipality."""
    for el in ET.fromstring(xml).iter(f"{{{NS['gml']}}}pos"):
        try:
            lat, lon = map(float, (el.text or "").split())
        except ValueError:
            continue
        return lat, lon
    return None


def build_weather(observations: str | None, forecast: str | None, now: datetime) -> FmiWeather:
    """Combine an observation and a forecast response."""
    weather = FmiWeather()
    obs = parse_series(observations) if observations else {}
    if t2m := obs.get("t2m"):
        weather.observed, weather.temperature = t2m[-1]
    if ws := obs.get("ws_10min"):
        weather.wind_speed = ws[-1][1]
    if rh := obs.get("rh"):
        weather.humidity = rh[-1][1]

    weather.position = parse_position(forecast) if forecast else None
    fc = parse_series(forecast) if forecast else {}
    temps = dict(fc.get("Temperature", []))
    symbols = dict(fc.get("WeatherSymbol3", []))
    hours = sorted(set(temps) | set(symbols))
    weather.forecast = [
        ForecastHour(t, temps.get(t), symbol_to_condition(symbols.get(t)))
        for t in hours
        if t >= now - timedelta(hours=1)
    ][:FORECAST_HOURS]
    if weather.forecast:
        current = weather.forecast[0]
        weather.condition = current.condition
        if weather.temperature is None:
            weather.temperature = current.temperature
    return weather


async def _query(
    session: ClientSession, stored_query: str, place: str, params: str, **extra: str
) -> str | None:
    query = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "getFeature",
        "storedquery_id": stored_query,
        "place": place,
        "parameters": params,
        **extra,
    }
    try:
        async with session.get(FMI_WFS_URL, params=query, timeout=TIMEOUT) as resp:
            text = await asyncio.to_thread((await resp.read()).decode, resp.charset or "utf-8")
            if resp.status == 400 and "No locations found" in text:
                return None
            resp.raise_for_status()
            return text
    except (ClientError, TimeoutError) as err:
        reason = (
            f"HTTP {err.status}" if isinstance(err, ClientResponseError) else type(err).__name__
        )
        raise FmiWeatherError(f"FMI request failed: {reason}") from None


async def async_fetch_weather(session: ClientSession, place: str) -> FmiWeather | None:
    """Fetch the latest observation and the forecast for a municipality."""
    now = dt_util.utcnow()
    obs_xml, fc_xml = await asyncio.gather(
        _query(
            session,
            OBSERVATIONS,
            place,
            "t2m,ws_10min,rh",
            timestep="10",
            starttime=(now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
        _query(session, FORECAST, place, "Temperature,WeatherSymbol3", timestep="60"),
    )
    if obs_xml is None and fc_xml is None:
        return None
    try:
        return await asyncio.to_thread(build_weather, obs_xml, fc_xml, now)
    except ET.ParseError as err:
        raise FmiWeatherError(f"FMI returned invalid XML: {err}") from err


class FmiWeatherCoordinator(DataUpdateCoordinator[FmiWeather | None]):
    """Poll FMI for the area's weather."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: ClientSession,
        places: list[str],
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"hiihtoladut_weather_{places[0]}",
            update_interval=SCAN_INTERVAL,
        )
        self._session = session
        # FMI knows e.g. "Hyvinkää" but not "hyvinkaa": try names in order and
        # remember the first one that FMI recognises.
        self.places = places
        self.place: str | None = None
        # Kept over failed updates, for the nearest UV station.
        self.position: tuple[float, float] | None = None

    async def _async_update_data(self) -> FmiWeather | None:
        candidates = [self.place] if self.place else self.places
        try:
            for place in candidates:
                if (data := await async_fetch_weather(self._session, place)) is not None:
                    self.place = place
                    self.position = data.position or self.position
                    return data
        except FmiWeatherError as err:
            raise UpdateFailed(str(err)) from err
        return None
