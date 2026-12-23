"""Data update coordinator: one request per area, shared by all trail entities."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_AREA, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN
from .fmi_weather import FmiWeatherCoordinator
from .providers import ProviderError, Trail, TrailProvider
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
        try:
            trails = await self.provider.async_get_trails(self.area_id)
        except ProviderError as err:
            raise UpdateFailed(str(err)) from err
        return {trail.id: trail for trail in trails}
