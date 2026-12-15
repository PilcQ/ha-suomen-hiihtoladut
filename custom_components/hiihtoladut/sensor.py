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
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, CONF_TRAILS, DOMAIN
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .providers import Trail, TrailStatus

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
    async_add_entities(
        TrailSensor(coordinator, trail_id, description)
        for trail_id in entry.options.get(CONF_TRAILS, [])
        if trail_id in coordinator.data
        for description in SENSORS
    )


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
        }
