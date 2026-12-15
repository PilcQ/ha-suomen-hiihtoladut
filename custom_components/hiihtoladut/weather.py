"""Weather entity for a trail area (FMI open data)."""

from __future__ import annotations

from homeassistant.components.weather import (
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import UnitOfSpeed, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.sun import is_up
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HiihtoladutConfigEntry
from .fmi_weather import FmiWeatherCoordinator

PARALLEL_UPDATES = 0
ATTRIBUTION = "Sää: Ilmatieteen laitos (CC BY 4.0)"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HiihtoladutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the area's weather entity."""
    if (weather := entry.runtime_data.weather) is not None:
        async_add_entities([AreaWeather(weather, entry)])


class AreaWeather(CoordinatorEntity[FmiWeatherCoordinator], WeatherEntity):
    """Current weather and hourly forecast near the trails."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_attribution = ATTRIBUTION
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_supported_features = WeatherEntityFeature.FORECAST_HOURLY

    def __init__(self, coordinator: FmiWeatherCoordinator, entry: HiihtoladutConfigEntry) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.unique_id}_weather"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.unique_id}_area")},
            name=entry.title,
            manufacturer="Ilmatieteen laitos",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Unavailable when FMI has no data for the place."""
        return super().available and self.coordinator.data is not None

    @property
    def condition(self) -> str | None:
        """Current condition; clear sky is clear-night after sunset."""
        data = self.coordinator.data
        if data is None or data.condition is None:
            return None
        if data.condition == "sunny" and not is_up(self.hass):
            return "clear-night"
        return data.condition

    @property
    def native_temperature(self) -> float | None:
        """Observed temperature."""
        return self.coordinator.data.temperature if self.coordinator.data else None

    @property
    def native_wind_speed(self) -> float | None:
        """Observed wind speed."""
        return self.coordinator.data.wind_speed if self.coordinator.data else None

    @property
    def humidity(self) -> float | None:
        """Observed relative humidity."""
        return self.coordinator.data.humidity if self.coordinator.data else None

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        """Hourly forecast for the next day."""
        data = self.coordinator.data
        if data is None:
            return None
        return [
            Forecast(
                datetime=hour.time.isoformat(),
                native_temperature=hour.temperature,
                condition=hour.condition,
            )
            for hour in data.forecast
        ]

    @callback
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
        self.hass.async_create_task(self.async_update_listeners(("hourly",)))
