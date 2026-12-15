"""The Suomen hiihtoladut integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_AREA, CONF_PROVIDER
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .providers import get_provider
from .snow import SnowDepthCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> bool:
    """Set up a trail area from a config entry."""
    session = async_get_clientsession(hass)
    provider = get_provider(entry.data[CONF_PROVIDER], session)
    coordinator = HiihtoladutCoordinator(hass, entry, provider)
    await coordinator.async_config_entry_first_refresh()

    # Snow depth is a bonus: its failure must never block the trails.
    place = entry.data[CONF_AREA]
    coordinator.snow = SnowDepthCoordinator(hass, entry, session, place)
    await coordinator.snow.async_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
