"""Sensors: a status and a last-groomed time for each followed trail."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfLength
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, CONF_TRAILS, DOMAIN
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .providers import Trail, TrailStatus
from .snow import SnowDepthCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class TrailSensorDescription(SensorEntityDescription):
    """Describes a trail sensor."""

    value_fn: Callable[[Trail], str | datetime | None]


SENSORS: tuple[TrailSensorDescription, ...] = (
    TrailSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=[s.value for s in TrailStatus],
        value_fn=lambda t: t.status.value,
    ),
    TrailSensorDescription(
        key="last_groomed",
        translation_key="last_groomed",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda t: t.last_groomed,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HiihtoladutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors for the followed trails."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        TrailSensor(coordinator, trail_id, description)
        for trail_id in entry.options.get(CONF_TRAILS, [])
        if trail_id in coordinator.data
        for description in SENSORS
    ]
    if coordinator.snow is not None:
        entities.append(SnowDepthSensor(coordinator.snow, entry))
    async_add_entities(entities)


class TrailSensor(CoordinatorEntity[HiihtoladutCoordinator], SensorEntity):
    """A sensor for one trail."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    entity_description: TrailSensorDescription

    def __init__(
        self,
        coordinator: HiihtoladutCoordinator,
        trail_id: str,
        description: TrailSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._trail_id = trail_id
        entry = coordinator.config_entry
        trail = coordinator.data[trail_id]
        self._attr_unique_id = f"{entry.unique_id}_{trail_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.unique_id}_{trail_id}")},
            name=trail.name,
            manufacturer=coordinator.provider.name,
            model=entry.title,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=trail.url,
        )

    @property
    def _trail(self) -> Trail | None:
        return self.coordinator.data.get(self._trail_id)

    @property
    def available(self) -> bool:
        """Unavailable when the trail disappears from the source."""
        return super().available and self._trail is not None

    @property
    def native_value(self) -> str | datetime | None:
        """Return the sensor value."""
        trail = self._trail
        return self.entity_description.value_fn(trail) if trail else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose trail details on the status sensor."""
        trail = self._trail
        if trail is None or self.entity_description.key != "status":
            return None
        return {
            "last_groomed": trail.last_groomed,
            "style": trail.style.value,
            "length_km": trail.length_km,
            "lit": trail.lit,
            "condition": trail.condition,
            "notes": trail.notes,
            **{k: v for k, v in trail.extra.items() if v is not None},
            **self._area_entities(),
        }

    async def async_added_to_hass(self) -> None:
        """Refresh the area entity hints once the area entities are registered."""
        await super().async_added_to_hass()
        self._area_hints = self._area_entities()
        self.async_on_remove(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_updated
            )
        )

    @callback
    def _async_registry_updated(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if event.data["action"] == "update":
            return
        hints = self._area_entities()
        if hints != getattr(self, "_area_hints", None):
            self._area_hints = hints
            self.async_write_ha_state()

    def _area_entities(self) -> dict[str, str]:
        """Entity ids of the area's weather and snow depth, for the card."""
        registry = er.async_get(self.hass)
        uid = self.coordinator.config_entry.unique_id
        found = {
            "area_weather_entity": registry.async_get_entity_id(
                "weather", DOMAIN, f"{uid}_weather"
            ),
            "area_snow_entity": registry.async_get_entity_id("sensor", DOMAIN, f"{uid}_snow_depth"),
        }
        return {k: v for k, v in found.items() if v}


class SnowDepthSensor(CoordinatorEntity[SnowDepthCoordinator], SensorEntity):
    """Snow depth near the area, from the Finnish Meteorological Institute."""

    _attr_has_entity_name = True
    _attr_translation_key = "snow_depth"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_attribution = "Ilmatieteen laitos (CC BY 4.0)"

    def __init__(self, coordinator: SnowDepthCoordinator, entry: HiihtoladutConfigEntry) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.unique_id}_snow_depth"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.unique_id}_area")},
            name=entry.title,
            manufacturer="Ilmatieteen laitos",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Unavailable when FMI has no station data for the place."""
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self) -> float | None:
        """Return the snow depth."""
        data = self.coordinator.data
        return data.depth_cm if data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Observation time and station location."""
        data = self.coordinator.data
        if data is None:
            return None
        return {
            "observed": data.observed,
            "station_latitude": data.latitude,
            "station_longitude": data.longitude,
        }
