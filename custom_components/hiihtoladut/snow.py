"""Snow depth from the Finnish Meteorological Institute open data WFS."""

from __future__ import annotations

import asyncio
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


async def async_fetch_snow_depth(session: ClientSession, place: str) -> SnowDepth | None:
    """Fetch the latest snow depth for a municipality name."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "getFeature",
        "storedquery_id": STORED_QUERY,
        "place": place,
        "parameters": f"{PARAMETER},{TEMPERATURE}",
        "timestep": "60",
        "starttime": (dt_util.utcnow() - THAW_PERIOD).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        async with session.get(FMI_WFS_URL, params=params, timeout=TIMEOUT) as resp:
            text = await asyncio.to_thread((await resp.read()).decode, resp.charset or "utf-8")
            if resp.status == 400 and "No locations found" in text:
                _LOGGER.debug("FMI has no location for %s", place)
                return None
            resp.raise_for_status()
    except (ClientError, TimeoutError) as err:
        reason = (
            f"HTTP {err.status}" if isinstance(err, ClientResponseError) else type(err).__name__
        )
        raise SnowDepthError(f"FMI request failed: {reason}") from None
    try:
        snow = await asyncio.to_thread(parse_snow_depth, text)
    except ET.ParseError as err:
        raise SnowDepthError(f"FMI returned invalid XML: {err}") from err
    if snow is not None and dt_util.utcnow() - snow.observed > LOOKBACK:
        # The longer temperature period must not bring back an old snow depth.
        return None
    return snow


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
        self._store = store
        self.data = store.get("snow", lambda saved: SnowDepth(**saved))

    async def _async_update_data(self) -> SnowDepth | None:
        candidates = [self.place] if self.place else self.places
        try:
            for place in candidates:
                if (data := await async_fetch_snow_depth(self._session, place)) is not None:
                    self.place = place
                    await self._store.async_set("snow", data)
                    return data
        except SnowDepthError as err:
            raise UpdateFailed(str(err)) from err
        return None
