"""Binary sensors: is each followed trail in use right now."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_TRAILS
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .sensor import TrailEntity, area_entity_ids

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HiihtoladutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create an in-use sensor for every followed trail."""
    coordinator = entry.runtime_data
    async_add_entities(
        TrailInUseSensor(coordinator, trail_id)
        for trail_id in entry.options.get(CONF_TRAILS, [])
        if trail_id in coordinator.data
    )


class TrailInUseSensor(TrailEntity, BinarySensorEntity):
    """On when the trail is open or groomed, off when closed."""

    _attr_translation_key = "in_use"

    def __init__(self, coordinator: HiihtoladutCoordinator, trail_id: str) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, trail_id, "in_use")

    @property
    def is_on(self) -> bool | None:
        """Return whether the trail can be skied."""
        trail = self._trail
        return trail.is_open if trail else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Open kilometres, plus the area weather for notifications."""
        trail = self._trail
        if trail is None:
            return None
        return {
            "open_km": trail.km_open,
            "length_km": trail.length_km,
            **area_entity_ids(self.hass, self.coordinator.config_entry.unique_id),
        }
