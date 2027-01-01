"""Snow depth from the Finnish Meteorological Institute open data WFS."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
import math
from xml.etree import ElementTree as ET

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .store import AreaStore

_LOGGER = logging.getLogger(__name__)

FMI_WFS_URL = "https://opendata.fmi.fi/wfs"
STORED_QUERY = "fmi::observations::weather::simple"
PARAMETER = "snow_aws"
TEMPERATURE = "t2m"
NS = {"BsWfs": "http://xml.fmi.fi/schema/wfs/2.0", "gml": "http://www.opengis.net/gml/3.2"}
#: Short, because the trails wait for the snow depth when an area is added.
TIMEOUT = ClientTimeout(total=10)
SCAN_INTERVAL = timedelta(hours=1)
#: A station whose latest snow depth is older than this is not used.
LOOKBACK = timedelta(hours=12)
#: Temperatures are read over this time to tell a lasting thaw from a mild day.
THAW_PERIOD = timedelta(hours=72)
#: Hourly temperatures needed for that, so that gaps do not invent a thaw.
THAW_MIN_VALUES = 60
#: Not every station measures snow. Another one this close can stand in.
NEARBY_KM = 60.0

type Position = tuple[float, float]


class SnowDepthError(Exception):
    """Snow depth could not be fetched."""


@dataclass(frozen=True, slots=True)
class SnowDepth:
    """Latest snow depth observation near a place."""

    depth_cm: float
    observed: datetime
    latitude: float | None = None
    longitude: float | None = None
    #: Mean temperature of the last three days, None when too few measurements.
    mean_temperature: float | None = None

    def thawed(self, now: datetime) -> bool:
        """No natural snow is left, and it has been above zero for three days."""
        return (
            self.depth_cm == 0
            and self.mean_temperature is not None
            and self.mean_temperature > 0
            and now - self.observed <= LOOKBACK
        )


def parse_snow_depth(xml: str) -> SnowDepth | None:
    """Return the newest valid observation from an FMI simple-feature response."""
    root = ET.fromstring(xml)
    latest: SnowDepth | None = None
    temperatures: list[float] = []
    for element in root.iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        value = element.findtext("BsWfs:ParameterValue", namespaces=NS)
        time = element.findtext("BsWfs:Time", namespaces=NS)
        if value is None or time is None:
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        observed = dt_util.parse_datetime(time)
        # FMI reports NaN when no measurement, and -1 for "no snow cover".
        if observed is None or math.isnan(number):
            continue
        name = element.findtext("BsWfs:ParameterName", namespaces=NS)
        if name == TEMPERATURE:
            temperatures.append(number)
            continue
        if name != PARAMETER:
            continue
        lat = lon = None
        if pos := element.findtext(".//gml:pos", namespaces=NS):
            parts = pos.split()
            if len(parts) == 2:
                lat, lon = float(parts[0]), float(parts[1])
        if latest is None or observed > latest.observed:
            latest = SnowDepth(max(number, 0.0), observed, lat, lon)
    if latest is not None and len(temperatures) >= THAW_MIN_VALUES:
        latest = replace(latest, mean_temperature=sum(temperatures) / len(temperatures))
    return latest


def station_position(element: ET.Element) -> Position | None:
    """Latitude and longitude of one observation."""
    pos = element.findtext(".//gml:pos", namespaces=NS)
    parts = pos.split() if pos else []
    return (float(parts[0]), float(parts[1])) if len(parts) == 2 else None


def first_position(xml: str) -> Position | None:
    """Where the station of a single-station response is."""
    for element in ET.fromstring(xml).iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        if position := station_position(element):
            return position
    return None


def _distance_km(a: Position, b: Position) -> float:
    east = (b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(b[0] - a[0], east) * 111.2


def nearest_snow_station(xml: str, place: Position) -> Position | None:
    """The closest station in the response that reports a snow depth."""
    stations = set()
    for element in ET.fromstring(xml).iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        value = element.findtext("BsWfs:ParameterValue", namespaces=NS)
        if value is None or value == "NaN":
            continue
        if position := station_position(element):
            stations.add(position)
    nearest = min(stations, key=lambda s: _distance_km(place, s), default=None)
    if nearest is None or _distance_km(place, nearest) > NEARBY_KM:
        return None
    return nearest


async def _async_get(
    session: ClientSession, where: dict[str, str], parameters: str, period: timedelta
) -> str | None:
    """Observations from FMI; None when it does not know the place."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "getFeature",
        "storedquery_id": STORED_QUERY,
        **where,
        "parameters": parameters,
        "timestep": "60",
        "starttime": (dt_util.utcnow() - period).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        async with session.get(FMI_WFS_URL, params=params, timeout=TIMEOUT) as resp:
            text = await asyncio.to_thread((await resp.read()).decode, resp.charset or "utf-8")
            if resp.status == 400 and "No locations found" in text:
                _LOGGER.debug("FMI has no location for %s", where)
                return None
            resp.raise_for_status()
    except (ClientError, TimeoutError) as err:
        reason = (
            f"HTTP {err.status}" if isinstance(err, ClientResponseError) else type(err).__name__
        )
        raise SnowDepthError(f"FMI request failed: {reason}") from None
    return text


async def _async_parse[T](parser: Callable[..., T], *args: object) -> T:
    try:
        return await asyncio.to_thread(parser, *args)
    except ET.ParseError as err:
        raise SnowDepthError(f"FMI returned invalid XML: {err}") from err


def _recent(snow: SnowDepth | None) -> SnowDepth | None:
    # The longer temperature period must not bring back an old snow depth.
    if snow is not None and dt_util.utcnow() - snow.observed > LOOKBACK:
        return None
    return snow


async def async_fetch_place(
    session: ClientSession, place: str
) -> tuple[SnowDepth | None, Position | None]:
    """Snow depth for a municipality name, and where its station is."""
    text = await _async_get(session, {"place": place}, f"{PARAMETER},{TEMPERATURE}", THAW_PERIOD)
    if text is None:
        return None, None
    snow = _recent(await _async_parse(parse_snow_depth, text))
    return snow, await _async_parse(first_position, text)


def _box(position: Position, lat: float, lon: float) -> dict[str, str]:
    south, west = position[0] - lat, position[1] - lon
    return {"bbox": f"{west:.3f},{south:.3f},{position[1] + lon:.3f},{position[0] + lat:.3f}"}


async def async_find_snow_station(session: ClientSession, place: Position) -> Position | None:
    """Find the nearest station that has measured snow lately."""
    # A box a little wider than NEARBY_KM in every direction.
    lat = NEARBY_KM / 100
    lon = lat / math.cos(math.radians(place[0]))
    text = await _async_get(session, _box(place, lat, lon), PARAMETER, LOOKBACK)
    return None if text is None else await _async_parse(nearest_snow_station, text, place)


async def async_fetch_station(session: ClientSession, station: Position) -> SnowDepth | None:
    """Snow depth of the station at a position."""
    text = await _async_get(
        session, _box(station, 0.005, 0.005), f"{PARAMETER},{TEMPERATURE}", THAW_PERIOD
    )
    return None if text is None else _recent(await _async_parse(parse_snow_depth, text))


class SnowDepthCoordinator(DataUpdateCoordinator[SnowDepth | None]):
    """Poll FMI hourly for the area's snow depth."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: ClientSession,
        places: list[str],
        store: AreaStore,
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"hiihtoladut_snow_{places[0]}",
            update_interval=SCAN_INTERVAL,
        )
        self._session = session
        # FMI knows e.g. "Hyvinkää" but not "hyvinkaa": try names in order and
        # remember the first one that FMI recognises.
        self.places = places
        self.place: str | None = None
        #: A nearby station used when the place's own one has no snow depth.
        self.station: Position | None = None
        self._store = store
        self.data = store.get("snow", lambda saved: SnowDepth(**saved))

    async def _async_update_data(self) -> SnowDepth | None:
        try:
            data = await self._async_fetch()
        except SnowDepthError as err:
            raise UpdateFailed(str(err)) from err
        if data is not None:
            await self._store.async_set("snow", data)
        return data

    async def _async_fetch(self) -> SnowDepth | None:
        position = None
        for place in [self.place] if self.place else self.places:
            data, position = await async_fetch_place(self._session, place)
            if data is not None or position is not None:
                self.place = place
                if data is not None:
                    return data
                break
        if self.station and (data := await async_fetch_station(self._session, self.station)):
            return data
        self.station = None
        if position is None:
            return None
        self.station = await async_find_snow_station(self._session, position)
        return await async_fetch_station(self._session, self.station) if self.station else None
