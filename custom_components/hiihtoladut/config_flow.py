"""Config flow: pick a source, then an area, then the trails to follow."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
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
from .providers import PROVIDERS, Area, ProviderError, Trail, TrailProvider, get_provider

_LOGGER = logging.getLogger(__name__)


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
                    vol.Required(CONF_PROVIDER): SelectSelector(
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

    async def async_step_area(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the municipality or resort."""
        assert self._provider is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            self._area = self._areas[user_input[CONF_AREA]]
            await self.async_set_unique_id(f"{self._provider.key}_{self._area.id}")
            self._abort_if_unique_id_configured()
            try:
                self._trails = await self._provider.async_get_trails(self._area.id)
            except ProviderError:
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
            except ProviderError:
                _LOGGER.exception("Fetching areas failed")
                return self.async_abort(reason="cannot_connect")

        return self.async_show_form(
            step_id="area",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AREA): SelectSelector(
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

        return self.async_show_form(
            step_id="trails",
            data_schema=vol.Schema({vol.Required(CONF_TRAILS): _trail_selector(self._trails)}),
            errors=errors,
            description_placeholders={"area": self._area.name},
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
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        coordinator = self.config_entry.runtime_data
        trails = list(coordinator.data.values())
        current = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TRAILS, default=current.get(CONF_TRAILS, [])
                    ): _trail_selector(trails),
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
        )
