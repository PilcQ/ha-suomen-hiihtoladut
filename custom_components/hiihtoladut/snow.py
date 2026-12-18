"""Snow depth from the Finnish Meteorological Institute open data WFS."""

from __future__ import annotations

import asyncio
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

_LOGGER = logging.getLogger(__name__)

FMI_WFS_URL = "https://opendata.fmi.fi/wfs"
STORED_QUERY = "fmi::observations::weather::simple"
PARAMETER = "snow_aws"
NS = {"BsWfs": "http://xml.fmi.fi/schema/wfs/2.0", "gml": "http://www.opengis.net/gml/3.2"}
TIMEOUT = ClientTimeout(total=30)
SCAN_INTERVAL = timedelta(hours=1)
LOOKBACK = timedelta(hours=12)


class SnowDepthError(Exception):
    """Snow depth could not be fetched."""


@dataclass(frozen=True, slots=True)
class SnowDepth:
    """Latest snow depth observation near a place."""

    depth_cm: float
    observed: datetime
    latitude: float | None = None
    longitude: float | None = None


def parse_snow_depth(xml: str) -> SnowDepth | None:
    """Return the newest valid observation from an FMI simple-feature response."""
    root = ET.fromstring(xml)
    latest: SnowDepth | None = None
    for element in root.iter(f"{{{NS['BsWfs']}}}BsWfsElement"):
        value = element.findtext("BsWfs:ParameterValue", namespaces=NS)
        time = element.findtext("BsWfs:Time", namespaces=NS)
        if value is None or time is None:
            continue
        try:
            depth = float(value)
        except ValueError:
            continue
        observed = dt_util.parse_datetime(time)
        # FMI reports NaN when no measurement, and -1 for "no snow cover".
        if observed is None or math.isnan(depth):
            continue
        lat = lon = None
        if pos := element.findtext(".//gml:pos", namespaces=NS):
            parts = pos.split()
            if len(parts) == 2:
                lat, lon = float(parts[0]), float(parts[1])
        if latest is None or observed > latest.observed:
            latest = SnowDepth(max(depth, 0.0), observed, lat, lon)
    return latest


async def async_fetch_snow_depth(session: ClientSession, place: str) -> SnowDepth | None:
    """Fetch the latest snow depth for a municipality name."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "getFeature",
        "storedquery_id": STORED_QUERY,
        "place": place,
        "parameters": PARAMETER,
        "timestep": "60",
        "starttime": (dt_util.utcnow() - LOOKBACK).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        async with session.get(FMI_WFS_URL, params=params, timeout=TIMEOUT) as resp:
            text = await resp.text()
            if resp.status == 400 and "No locations found" in text:
                _LOGGER.debug("FMI has no location for %s", place)
                return None
            resp.raise_for_status()
    except (ClientError, TimeoutError) as err:
        raise SnowDepthError(f"FMI request failed: {err}") from err
    try:
        return await asyncio.to_thread(parse_snow_depth, text)
    except ET.ParseError as err:
        raise SnowDepthError(f"FMI returned invalid XML: {err}") from err


class SnowDepthCoordinator(DataUpdateCoordinator[SnowDepth | None]):
    """Poll FMI hourly for the area's snow depth."""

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
            name=f"hiihtoladut_snow_{places[0]}",
            update_interval=SCAN_INTERVAL,
        )
        self._session = session
        # FMI knows e.g. "Hyvinkää" but not "hyvinkaa": try names in order and
        # remember the first one that FMI recognises.
        self.places = places
        self.place: str | None = None

    async def _async_update_data(self) -> SnowDepth | None:
        candidates = [self.place] if self.place else self.places
        try:
            for place in candidates:
                if (data := await async_fetch_snow_depth(self._session, place)) is not None:
                    self.place = place
                    return data
        except SnowDepthError as err:
            raise UpdateFailed(str(err)) from err
        return None
