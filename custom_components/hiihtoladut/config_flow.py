"""Config flow: pick a source, then an area, then the trails to follow."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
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
from .providers import (
    PROVIDERS,
    UNEXPECTED_DATA,
    Area,
    ProviderError,
    Trail,
    TrailProvider,
    get_provider,
)

_LOGGER = logging.getLogger(__name__)

# Entities of the whole area. Their unique IDs are "<entry unique id>_<key>".
AREA_ENTITY_KEYS = ("open_km", "snow_depth", "uv_index", "weather")


def _trail_selector(trails: list[Trail]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=t.id, label=t.name)
                for t in sorted(trails, key=lambda t: t.name)
            ],
            multiple=True,
            mode=SelectSelectorMode.LIST,
        )
    )


class HiihtoladutConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Suomen hiihtoladut."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._provider: TrailProvider | None = None
        self._areas: dict[str, Area] = {}
        self._area: Area | None = None
        self._trails: list[Trail] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the data source."""
        if not PROVIDERS:
            return self.async_abort(reason="no_providers")
        current: Any = vol.UNDEFINED
        if self.source == SOURCE_RECONFIGURE:
            current = self._get_reconfigure_entry().data[CONF_PROVIDER]
            if current not in PROVIDERS:
                current = vol.UNDEFINED
        if user_input is None and len(PROVIDERS) == 1:
            user_input = {CONF_PROVIDER: next(iter(PROVIDERS))}
        if user_input is not None:
            self._provider = get_provider(
                user_input[CONF_PROVIDER], async_get_clientsession(self.hass)
            )
            return await self.async_step_area()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PROVIDER, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=key, label=cls.name)
                                for key, cls in PROVIDERS.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move an existing entry to another area: the same steps as in the setup."""
        return await self.async_step_user()

    async def async_step_area(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the municipality or resort."""
        assert self._provider is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            self._area = self._areas[user_input[CONF_AREA]]
            unique_id = f"{self._provider.key}_{self._area.id}"
            await self.async_set_unique_id(unique_id)
            if (
                self.source != SOURCE_RECONFIGURE
                or self._get_reconfigure_entry().unique_id != unique_id
            ):
                self._abort_if_unique_id_configured()
            try:
                self._trails = await self._provider.async_get_trails(self._area.id)
            except (ProviderError, *UNEXPECTED_DATA):
                _LOGGER.exception("Fetching trails failed")
                errors["base"] = "cannot_connect"
            else:
                if not self._trails:
                    errors["base"] = "no_trails"
                else:
                    return await self.async_step_trails()

        if not self._areas:
            try:
                self._areas = {a.id: a for a in await self._provider.async_get_areas()}
            except (ProviderError, *UNEXPECTED_DATA):
                _LOGGER.exception("Fetching areas failed")
                return self.async_abort(reason="cannot_connect")

        current: Any = vol.UNDEFINED
        if self.source == SOURCE_RECONFIGURE:
            data = self._get_reconfigure_entry().data
            if data[CONF_PROVIDER] == self._provider.key and data[CONF_AREA] in self._areas:
                current = data[CONF_AREA]
        return self.async_show_form(
            step_id="area",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AREA, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=a.id, label=a.name)
                                for a in sorted(self._areas.values(), key=lambda a: a.name)
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"provider": self._provider.name},
        )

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
        return self.async_show_form(
            step_id="trails",
            data_schema=vol.Schema(
                {vol.Required(CONF_TRAILS, default=current): _trail_selector(self._trails)}
            ),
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
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TRAILS, default=followed): _trail_selector(trails),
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
