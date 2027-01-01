"""Data update coordinator: one request per area, shared by all trail entities."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ADDRESS,
    CONF_AREA,
    CONF_SCAN_INTERVAL,
    CONF_TRAILS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .fmi_weather import FmiWeatherCoordinator
from .health import CHANGED, UNREACHABLE, async_get_health
from .providers import (
    UNEXPECTED_DATA,
    ProviderDataError,
    ProviderError,
    Trail,
    TrailProvider,
    TrailStatus,
)
from .providers.base import GROOMED_WINDOW
from .snow import SnowDepth, SnowDepthCoordinator
from .store import AreaStore
from .uv import UvCoordinator

_LOGGER = logging.getLogger(__name__)

#: An open trail that its source confirmed within this time is trusted in any weather.
CONFIRMED_WINDOW = timedelta(hours=72)

#: Seconds for one whole update. Each request has its own limit, but an update can need many.
UPDATE_TIMEOUT = 90

type HiihtoladutConfigEntry = ConfigEntry[HiihtoladutCoordinator]


def review(trail: Trail, snow: SnowDepth | None, now: datetime) -> Trail:
    """Turn an open trail into unknown when only an old or undated claim supports it.

    Some sources leave a trail "in use" for weeks, or never say when it was last
    checked. After a lasting thaw such a claim proves nothing. It does not prove
    the trail closed either: artificial snow can outlast the natural snow.

    The data can also be old because the source is down: then a trail groomed
    more than a day ago goes back to what the source itself called it.
    """
    if (
        trail.status is TrailStatus.GROOMED
        and trail.reported is not None
        and trail.last_groomed is not None
        and now - trail.last_groomed > GROOMED_WINDOW
    ):
        trail = replace(trail, status=trail.reported)
    if not trail.is_open or snow is None or not snow.thawed(now):
        return trail
    if trail.confirmed_at is not None and now - trail.confirmed_at <= CONFIRMED_WINDOW:
        return trail
    return replace(
        trail,
        status=TrailStatus.UNKNOWN,
        open_km=None,
        extra=trail.extra | {"source_status": trail.status.value},
    )


def _read_saved(saved: dict[str, Any]) -> tuple[datetime, dict[str, Trail]]:
    trails = [Trail.from_saved(trail) for trail in saved["trails"]]
    return saved["fetched"], {trail.id: trail for trail in trails}


class HiihtoladutCoordinator(DataUpdateCoordinator[dict[str, Trail]]):
    """Fetch all trails of the configured area in one go."""

    config_entry: HiihtoladutConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HiihtoladutConfigEntry,
        provider: TrailProvider,
        store: AreaStore,
    ) -> None:
        """Set up the coordinator."""
        minutes = entry.options.get(CONF_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=(
                timedelta(minutes=minutes)
                if minutes
                else provider.default_scan_interval or DEFAULT_SCAN_INTERVAL
            ),
        )
        self.provider = provider
        self.area_id: str = entry.data[CONF_AREA]
        if address := entry.data.get(CONF_ADDRESS):
            provider.addresses[self.area_id] = address
        self.snow: SnowDepthCoordinator | None = None
        self.weather: FmiWeatherCoordinator | None = None
        self.uv: UvCoordinator | None = None
        self._store = store
        #: When the source last answered, also before a restart.
        self.fetched: datetime | None = None
        #: Whether the latest attempt worked.
        self.source_ok = True
        if saved := store.get("trails", _read_saved):
            self.fetched, self.data = saved

    @property
    def has_data(self) -> bool:
        """Whether there is something to show before the first fetch."""
        return self.fetched is not None

    def trail(self, trail_id: str) -> Trail | None:
        """Return a trail with its status checked against the weather."""
        trail = self.data.get(trail_id)
        if trail is None:
            return None
        return review(trail, self.snow.data if self.snow else None, dt_util.utcnow())

    async def _async_update_data(self) -> dict[str, Trail]:
        try:
            data = await self._async_fetch()
        except UpdateFailed:
            self.source_ok = False
            # The old data stays. Its age can still change a status.
            self.async_update_listeners()
            raise
        self.source_ok = True
        self.fetched = dt_util.utcnow()
        await self._store.async_set(
            "trails", {"fetched": self.fetched, "trails": list(data.values())}
        )
        return data

    async def _async_fetch(self) -> dict[str, Trail]:
        entry, source = self.config_entry, self.provider.name
        health = async_get_health(self.hass, entry)
        try:
            async with asyncio.timeout(UPDATE_TIMEOUT):
                trails = await self.provider.async_get_trails(self.area_id)
        except TimeoutError:
            error = f"{source}: no complete answer in {UPDATE_TIMEOUT} seconds"
            health.async_source_problem(self.hass, entry, source, UNREACHABLE, error)
            raise UpdateFailed(error) from None
        except ProviderError as err:
            problem = CHANGED if isinstance(err, ProviderDataError) else UNREACHABLE
            health.async_source_problem(self.hass, entry, source, problem, str(err))
            raise UpdateFailed(str(err)) from err
        except UNEXPECTED_DATA as err:
            # The provider met data it was not written for.
            _LOGGER.debug("Unexpected data from %s", source, exc_info=True)
            health.async_source_problem(self.hass, entry, source, CHANGED, repr(err))
            raise UpdateFailed(f"{source}: unexpected data: {err!r}") from err

        address = self.provider.addresses.get(self.area_id)
        if address and address != entry.data.get(CONF_ADDRESS):
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_ADDRESS: address}
            )

        data = {trail.id: trail for trail in trails}
        health.last_success = dt_util.utcnow()
        if problem := self.provider.data_problem:
            health.async_source_problem(self.hass, entry, source, CHANGED, problem)
        else:
            health.async_source_ok(self.hass, entry)
        followed = entry.options.get(CONF_TRAILS, [])
        health.async_check_trails(self.hass, entry, source, (t for t in followed if t not in data))
        return data
