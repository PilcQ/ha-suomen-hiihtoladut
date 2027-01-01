"""The Suomen hiihtoladut integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CONF_AREA, CONF_AREA_NAME, CONF_PROVIDER, DOMAIN
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .fmi_weather import FmiWeatherCoordinator
from .health import async_clear_health
from .providers import get_provider
from .snow import SnowDepthCoordinator
from .store import AreaStore
from .uv import UvCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.WEATHER]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CARD_URL = "/hiihtoladut/hiihtoladut-card.js"
CARD_PATH = Path(__file__).parent / "frontend" / "hiihtoladut-card.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the dashboard card and load it on every dashboard."""
    if hass.http is None:  # e.g. in tests without the HTTP server
        return True
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_PATH), cache_headers=True)]
    )
    # The version busts the browser cache after an update. Without the frontend
    # (headless installs) there is no dashboard to load the card into.
    if "frontend" in hass.config.components:
        add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    return True


def fmi_places(name: str | None, area_id: str) -> list[str]:
    """Place names to try with FMI, most specific first.

    Area ids such as "hyvinkaa" lack the umlauts FMI needs, and names such as
    "Sotkamo Vuokatti" are not municipalities, so also try the first word.
    """
    candidates = [name, area_id]
    if name:
        candidates.append(name.replace("-", " ").split()[0])
    return list(dict.fromkeys(c for c in candidates if c))


async def _async_refresh_weather_and_uv(weather: FmiWeatherCoordinator, uv: UvCoordinator) -> None:
    """First weather and UV update; the UV index needs the position from the weather."""
    await weather.async_refresh()
    await uv.async_refresh()


async def _async_refresh_trails(coordinator: HiihtoladutCoordinator) -> None:
    """First update after a start; the snow depth first, as it can put a trail in doubt."""
    if coordinator.snow is not None:
        await coordinator.snow.async_refresh()
    await coordinator.async_refresh()


async def async_setup_entry(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> bool:
    """Set up a trail area from a config entry.

    The data saved on disk is shown at once and new data is fetched in the
    background. Only a new area, which has nothing to show yet, waits for its
    first trails, and never while Home Assistant starts.
    """
    session = async_get_clientsession(hass)
    provider = get_provider(entry.data[CONF_PROVIDER], session)
    store = AreaStore(hass, entry)
    await store.async_load()
    coordinator = HiihtoladutCoordinator(hass, entry, provider, store)
    wait = not coordinator.has_data and hass.state is CoreState.running
    if wait:
        await coordinator.async_config_entry_first_refresh()
    elif not coordinator.has_data:
        coordinator.data = {}

    # Snow depth, weather and UV index are a bonus: their failure must never block the trails.
    places = fmi_places(entry.data.get(CONF_AREA_NAME), entry.data[CONF_AREA])
    coordinator.snow = SnowDepthCoordinator(hass, entry, session, places, store)
    coordinator.weather = FmiWeatherCoordinator(hass, entry, session, places, store)
    weather = coordinator.weather
    coordinator.uv = UvCoordinator(hass, entry, session, lambda: weather.position, store)
    # In the background, so that a slow weather service does not delay the trails.
    entry.async_create_background_task(
        hass,
        _async_refresh_weather_and_uv(weather, coordinator.uv),
        f"{DOMAIN} weather {entry.entry_id}",
    )
    if wait:
        # Without the snow depth a doubtful trail would first look open.
        await coordinator.snow.async_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if not wait:
        entry.async_create_background_task(
            hass, _async_refresh_trails(coordinator), f"{DOMAIN} trails {entry.entry_id}"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> bool:
    """Unload a config entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        async_clear_health(hass, entry)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> None:
    """Clean up after an entry that was removed."""
    async_clear_health(hass, entry)
    await AreaStore(hass, entry).async_remove()
