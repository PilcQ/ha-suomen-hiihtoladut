"""Data update coordinator: one request per area, shared by all trail entities."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_AREA, CONF_SCAN_INTERVAL, CONF_TRAILS, DEFAULT_SCAN_INTERVAL, DOMAIN
from .fmi_weather import FmiWeatherCoordinator
from .health import CHANGED, UNREACHABLE, async_get_health
from .providers import ProviderDataError, ProviderError, Trail, TrailProvider
from .snow import SnowDepthCoordinator
from .uv import UvCoordinator

_LOGGER = logging.getLogger(__name__)

type HiihtoladutConfigEntry = ConfigEntry[HiihtoladutCoordinator]


class HiihtoladutCoordinator(DataUpdateCoordinator[dict[str, Trail]]):
    """Fetch all trails of the configured area in one go."""

    config_entry: HiihtoladutConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HiihtoladutConfigEntry,
        provider: TrailProvider,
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
        self.snow: SnowDepthCoordinator | None = None
        self.weather: FmiWeatherCoordinator | None = None
        self.uv: UvCoordinator | None = None

    async def _async_update_data(self) -> dict[str, Trail]:
        entry, source = self.config_entry, self.provider.name
        health = async_get_health(self.hass, entry)
        try:
            trails = await self.provider.async_get_trails(self.area_id)
        except ProviderError as err:
            problem = CHANGED if isinstance(err, ProviderDataError) else UNREACHABLE
            health.async_source_problem(self.hass, entry, source, problem, str(err))
            raise UpdateFailed(str(err)) from err
        except (AttributeError, LookupError, TypeError, ValueError) as err:
            # The provider met data it was not written for.
            _LOGGER.debug("Unexpected data from %s", source, exc_info=True)
            health.async_source_problem(self.hass, entry, source, CHANGED, repr(err))
            raise UpdateFailed(f"{source}: unexpected data: {err!r}") from err

        data = {trail.id: trail for trail in trails}
        health.last_success = dt_util.utcnow()
        if problem := self.provider.data_problem:
            health.async_source_problem(self.hass, entry, source, CHANGED, problem)
        else:
            health.async_source_ok(self.hass, entry)
        followed = entry.options.get(CONF_TRAILS, [])
        health.async_check_trails(self.hass, entry, source, (t for t in followed if t not in data))
        return data
