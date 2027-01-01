"""Config flow: pick an area, then the trails to follow."""

from __future__ import annotations

import asyncio
from collections import Counter
import logging
import re
from typing import Any

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
import voluptuous as vol

from .const import (
    CONF_AREA,
    CONF_AREA_NAME,
    CONF_PROVIDER,
    CONF_SCAN_INTERVAL,
    CONF_TRAILS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
)
from .coordinator import UPDATE_TIMEOUT
from .providers import (
    PROVIDERS,
    UNEXPECTED_DATA,
    Area,
    ProviderError,
    Trail,
    TrailProvider,
    TrailStatus,
    get_provider,
)

_LOGGER = logging.getLogger(__name__)

#: Seconds to wait for each source's list of areas.
AREAS_TIMEOUT = 15
#: More trails than this are picked from a searchable menu.
MAX_TICK_LIST = 25

# Entities of the whole area. Their unique IDs are "<entry unique id>_<key>".
AREA_ENTITY_KEYS = ("open_km", "snow_depth", "uv_index", "weather", "last_fetched")


def _area_value(provider: str, area_id: str) -> str:
    return f"{provider}|{area_id}"


def _area_options(areas: dict[str, tuple[TrailProvider, Area]]) -> list[SelectOptionDict]:
    """Areas by name; the source is told only when two of them have the same area."""
    count = Counter(area.name for _, area in areas.values())
    options = [
        SelectOptionDict(
            value=value,
            label=area.name if count[area.name] == 1 else f"{area.name} ({provider.name})",
        )
        for value, (provider, area) in areas.items()
    ]
    return sorted(options, key=lambda option: option["label"].casefold())


def _find_area(areas: dict[str, tuple[TrailProvider, Area]], text: str) -> str | None:
    """Return the chosen area, also when its name was typed instead of picked."""
    if text in areas:
        return text
    typed = text.strip().casefold()
    found = [
        option["value"] for option in _area_options(areas) if option["label"].casefold() == typed
    ]
    return found[0] if found else None


async def _async_trail_selector(hass: HomeAssistant, trails: list[Trail]) -> SelectSelector:
    """Trails to tick, with the length and status that help to tell them apart."""
    texts = await async_get_translations(hass, hass.config.language, "entity", {DOMAIN})

    def label(trail: Trail) -> str:
        parts = [trail.name]
        if trail.length_km and not re.search(r"\d\s*km\b", trail.name):
            length = f"{trail.length_km:.1f}"
            parts.append(
                f"{length.replace('.', ',') if hass.config.language == 'fi' else length} km"
            )
        if trail.status is not TrailStatus.UNKNOWN:
            key = f"component.{DOMAIN}.entity.sensor.status.state.{trail.status.value}"
            parts.append(texts.get(key, trail.status.value))
        return " · ".join(parts)

    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=t.id, label=label(t))
                for t in sorted(trails, key=lambda t: t.name.casefold())
            ],
            multiple=True,
            # Ticking is easiest in a short list, a long one needs the search of a menu.
            mode=(
                SelectSelectorMode.LIST
                if len(trails) <= MAX_TICK_LIST
                else SelectSelectorMode.DROPDOWN
            ),
        )
    )


class HiihtoladutConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Suomen hiihtoladut."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._provider: TrailProvider | None = None
        self._areas: dict[str, tuple[TrailProvider, Area]] = {}
        #: Names of the sources whose areas are missing from the list.
        self._missing: list[str] = []
        self._area: Area | None = None
        self._trails: list[Trail] = []

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move an existing entry to another area: the same steps as in the setup."""
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the municipality or resort; the data source follows from it."""
        if not PROVIDERS:
            return self.async_abort(reason="no_providers")
        errors: dict[str, str] = {}

        if user_input is not None:
            choice = _find_area(self._areas, user_input[CONF_AREA])
            if choice is None:
                errors[CONF_AREA] = "unknown_area"
            else:
                self._provider, self._area = self._areas[choice]
                unique_id = f"{self._provider.key}_{self._area.id}"
                await self.async_set_unique_id(unique_id)
                if (
                    self.source != SOURCE_RECONFIGURE
                    or self._get_reconfigure_entry().unique_id != unique_id
                ):
                    self._abort_if_unique_id_configured()
                try:
                    async with asyncio.timeout(UPDATE_TIMEOUT):
                        self._trails = await self._provider.async_get_trails(self._area.id)
                except (ProviderError, TimeoutError, *UNEXPECTED_DATA):
                    _LOGGER.exception("Fetching trails failed")
                    errors["base"] = "cannot_connect"
                else:
                    if self._trails:
                        return await self.async_step_trails()
                    errors["base"] = "no_trails"

        if not self._areas:
            await self._async_load_areas()
            if not self._areas:
                return self.async_abort(reason="cannot_connect")
        if self._missing and not errors:
            errors["base"] = "sources_missing"

        current: Any = vol.UNDEFINED
        if user_input is not None:
            current = user_input[CONF_AREA]
        elif self.source == SOURCE_RECONFIGURE:
            data = self._get_reconfigure_entry().data
            if (value := _area_value(data[CONF_PROVIDER], data[CONF_AREA])) in self._areas:
                current = value
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AREA, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=_area_options(self._areas),
                            mode=SelectSelectorMode.DROPDOWN,
                            # Makes the list searchable. Typed text is matched to a name.
                            custom_value=True,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"sources": ", ".join(self._missing)},
        )

    async def _async_load_areas(self) -> None:
        """Collect the areas of every source, side by side.

        A source that does not answer gives the areas it listed the last time.
        """
        store: Store[dict[str, list[list[str]]]] = Store(self.hass, 1, f"{DOMAIN}.areas")
        saved = await store.async_load() or {}
        session = async_get_clientsession(self.hass)
        fetched: dict[str, list[list[str]]] = {}
        self._missing = []

        async def load(provider: TrailProvider) -> list[Area]:
            try:
                async with asyncio.timeout(AREAS_TIMEOUT):
                    areas = await provider.async_get_areas()
            except (ProviderError, TimeoutError, *UNEXPECTED_DATA) as err:
                _LOGGER.warning("Fetching the areas of %s failed: %r", provider.name, err)
                areas = [Area(*area) for area in saved.get(provider.key, [])]
                if not areas:
                    self._missing.append(provider.name)
            else:
                fetched[provider.key] = [[area.id, area.name] for area in areas]
            return areas

        sources = [get_provider(key, session) for key in PROVIDERS]
        for provider, areas in zip(sources, await asyncio.gather(*map(load, sources)), strict=True):
            for area in areas:
                self._areas[_area_value(provider.key, area.id)] = (provider, area)
        if fetched:
            await store.async_save(saved | fetched)

    async def async_step_trails(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tick the trails to follow."""
        assert self._provider is not None and self._area is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_TRAILS]:
                errors["base"] = "no_selection"
            elif self.source == SOURCE_RECONFIGURE:
                return self._finish_reconfigure(user_input[CONF_TRAILS])
            else:
                return self.async_create_entry(
                    title=self._area.name,
                    data={
                        CONF_PROVIDER: self._provider.key,
                        CONF_AREA: self._area.id,
                        CONF_AREA_NAME: self._area.name,
                    },
                    options={CONF_TRAILS: user_input[CONF_TRAILS]},
                )

        current: Any = vol.UNDEFINED
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            if entry.unique_id == self.unique_id:
                available = {trail.id for trail in self._trails}
                current = [t for t in entry.options.get(CONF_TRAILS, []) if t in available]
        selector = await _async_trail_selector(self.hass, self._trails)
        return self.async_show_form(
            step_id="trails",
            data_schema=vol.Schema({vol.Required(CONF_TRAILS, default=current): selector}),
            errors=errors,
            description_placeholders={"area": self._area.name},
        )

    @callback
    def _finish_reconfigure(self, trails: list[str]) -> ConfigFlowResult:
        """Point the entry at the chosen area and trails.

        The area's own entities (weather, snow depth, open km) keep their entity
        IDs. The old area's trails do not exist in the new one, so their devices
        and entities are removed.
        """
        assert self._provider is not None and self._area is not None
        entry = self._get_reconfigure_entry()
        old_id = entry.unique_id
        new_id = f"{self._provider.key}_{self._area.id}"
        if new_id != old_id:
            devices = dr.async_get(self.hass)
            for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
                if (DOMAIN, f"{old_id}_area") in device.identifiers:
                    devices.async_update_device(
                        device.id, new_identifiers={(DOMAIN, f"{new_id}_area")}
                    )
                else:
                    devices.async_update_device(device.id, remove_config_entry_id=entry.entry_id)
            entities = er.async_get(self.hass)
            new_ids = {f"{old_id}_{key}": f"{new_id}_{key}" for key in AREA_ENTITY_KEYS}
            for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
                if entity.unique_id in new_ids:
                    entities.async_update_entity(
                        entity.entity_id, new_unique_id=new_ids[entity.unique_id]
                    )
                else:
                    entities.async_remove(entity.entity_id)

        options = {**entry.options, CONF_TRAILS: trails}
        if self._provider.key != entry.data[CONF_PROVIDER]:
            # Every source has its own suitable update interval.
            options.pop(CONF_SCAN_INTERVAL, None)
        return self.async_update_reload_and_abort(
            entry,
            unique_id=new_id,
            title=self._area.name,
            data={
                CONF_PROVIDER: self._provider.key,
                CONF_AREA: self._area.id,
                CONF_AREA_NAME: self._area.name,
            },
            options=options,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HiihtoladutOptionsFlow:
        """Return the options flow."""
        return HiihtoladutOptionsFlow()


class HiihtoladutOptionsFlow(OptionsFlowWithReload):
    """Change followed trails and the polling interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_TRAILS]:
                return self.async_create_entry(data=user_input)
            errors["base"] = "no_selection"

        if self.config_entry.state is not ConfigEntryState.LOADED:
            # The trail list comes from the coordinator, which exists only after setup.
            return self.async_abort(reason="not_loaded")

        coordinator = self.config_entry.runtime_data
        if not coordinator.data:
            # Saving now would drop every followed trail.
            return self.async_abort(reason="no_trails")
        trails = list(coordinator.data.values())
        current = {**self.config_entry.options, **(user_input or {})}
        # A trail the source no longer lists has no checkbox, and the form would be refused.
        followed = [t for t in current.get(CONF_TRAILS, []) if t in coordinator.data]
        selector = await _async_trail_selector(self.hass, trails)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TRAILS, default=followed): selector,
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=current.get(
                            CONF_SCAN_INTERVAL,
                            int(
                                (
                                    coordinator.provider.default_scan_interval
                                    or DEFAULT_SCAN_INTERVAL
                                ).total_seconds()
                                // 60
                            ),
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL_MINUTES,
                            max=MAX_SCAN_INTERVAL_MINUTES,
                            step=5,
                            unit_of_measurement="min",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
            errors=errors,
        )
