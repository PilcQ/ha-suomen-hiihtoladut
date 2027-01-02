"""Sensors: status, grooming, open kilometres and last opening of each trail."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UV_INDEX, EntityCategory, UnitOfLength
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import ATTRIBUTION, CONF_TRAILS, DOMAIN
from .coordinator import HiihtoladutConfigEntry, HiihtoladutCoordinator
from .providers import Trail, TrailStatus
from .snow import SnowDepthCoordinator
from .uv import SOURCE_STATION, UvCoordinator

PARALLEL_UPDATES = 0

#: Entity registry option and state attribute with the earlier entity ids of a status sensor.
PREVIOUS_IDS = "previous_entity_ids"
MAX_PREVIOUS_IDS = 10


@dataclass(frozen=True, kw_only=True)
class TrailSensorDescription(SensorEntityDescription):
    """Describes a trail sensor."""

    value_fn: Callable[[Trail], str | float | datetime | None]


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
    TrailSensorDescription(
        key="open_km",
        translation_key="open_km",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda t: t.km_open,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HiihtoladutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors for the followed trails."""
    coordinator = entry.runtime_data

    @callback
    def add_trails(trail_ids: list[str]) -> None:
        async_add_entities(
            [
                *(TrailSensor(coordinator, t, d) for t in trail_ids for d in SENSORS),
                *(LastOpenedSensor(coordinator, t) for t in trail_ids),
            ]
        )

    async_remember_renames(hass, entry)
    async_follow_trails(entry, add_trails)
    entities: list[SensorEntity] = [LastFetchedSensor(coordinator)]
    if followed := entry.options.get(CONF_TRAILS, []):
        entities.append(AreaOpenKmSensor(coordinator, followed))
    if coordinator.snow is not None:
        entities.append(SnowDepthSensor(coordinator.snow, entry))
    if coordinator.uv is not None:
        entities.append(UvIndexSensor(coordinator.uv, entry))
    async_add_entities(entities)


@callback
def async_remember_renames(hass: HomeAssistant, entry: HiihtoladutConfigEntry) -> None:
    """Keep the earlier entity ids of the status sensors, so that the card finds them.

    They are kept in the entity registry, which also removes them with the sensor.
    """
    registry = er.async_get(hass)

    @callback
    def remember(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        data = event.data
        if data["action"] != "update" or "old_entity_id" not in data:
            return
        sensor = registry.async_get(data["entity_id"])
        if (
            sensor is None
            or sensor.config_entry_id != entry.entry_id
            or sensor.translation_key != "status"
        ):
            return
        options = sensor.options.get(DOMAIN, {})
        earlier = [
            entity_id
            for entity_id in options.get(PREVIOUS_IDS, [])
            if entity_id not in (data["entity_id"], data["old_entity_id"])
        ]
        earlier = [*earlier, data["old_entity_id"]][-MAX_PREVIOUS_IDS:]
        registry.async_update_entity_options(
            sensor.entity_id, DOMAIN, {**options, PREVIOUS_IDS: earlier}
        )

    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, remember))


@callback
def async_follow_trails(
    entry: HiihtoladutConfigEntry, add_trails: Callable[[list[str]], None]
) -> None:
    """Add the followed trails now, and those missing from the source when they appear."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def add_new() -> None:
        followed = entry.options.get(CONF_TRAILS, [])
        if new := [t for t in followed if t in coordinator.data and t not in added]:
            added.update(new)
            add_trails(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


def trail_device(coordinator: HiihtoladutCoordinator, trail_id: str) -> DeviceInfo:
    """Device that groups the entities of one trail."""
    entry = coordinator.config_entry
    trail = coordinator.data[trail_id]
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.unique_id}_{trail_id}")},
        name=trail.name,
        manufacturer=coordinator.provider.name,
        model=entry.title,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=trail.url,
    )


def area_device(entry: HiihtoladutConfigEntry) -> DeviceInfo:
    """Device for the area-wide entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.unique_id}_area")},
        name=entry.title,
        manufacturer="Ilmatieteen laitos",
        entry_type=DeviceEntryType.SERVICE,
    )


def area_entity_ids(hass: HomeAssistant, unique_id: str | None) -> dict[str, str]:
    """Entity ids of the area's own entities, for the card and the blueprints."""
    registry = er.async_get(hass)
    found = {
        "area_weather_entity": registry.async_get_entity_id(
            "weather", DOMAIN, f"{unique_id}_weather"
        ),
        "area_snow_entity": registry.async_get_entity_id(
            "sensor", DOMAIN, f"{unique_id}_snow_depth"
        ),
        "area_fetched_entity": registry.async_get_entity_id(
            "sensor", DOMAIN, f"{unique_id}_last_fetched"
        ),
        "area_uv_entity": registry.async_get_entity_id("sensor", DOMAIN, f"{unique_id}_uv_index"),
    }
    return {k: v for k, v in found.items() if v}


class TrailEntity(CoordinatorEntity[HiihtoladutCoordinator]):
    """Base for the entities of one trail."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: HiihtoladutCoordinator, trail_id: str, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self._trail_id = trail_id
        self._attr_unique_id = f"{coordinator.config_entry.unique_id}_{trail_id}_{key}"
        self._attr_device_info = trail_device(coordinator, trail_id)

    @property
    def _trail(self) -> Trail | None:
        return self.coordinator.trail(self._trail_id)

    async def async_added_to_hass(self) -> None:
        """Follow the snow depth too: it can put the trail's status in doubt."""
        await super().async_added_to_hass()
        if (snow := self.coordinator.snow) is not None:
            self.async_on_remove(snow.async_add_listener(self._handle_coordinator_update))

    @property
    def available(self) -> bool:
        """Unavailable when the trail disappears from the source.

        A failed fetch keeps the last known data; the area's "data fetched"
        sensor tells its age.
        """
        return self._trail is not None


class TrailSensor(TrailEntity, SensorEntity):
    """A sensor for one trail."""

    entity_description: TrailSensorDescription
    _unrecorded_attributes = frozenset({PREVIOUS_IDS})

    def __init__(
        self,
        coordinator: HiihtoladutCoordinator,
        trail_id: str,
        description: TrailSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, trail_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | datetime | None:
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
            "open_km": trail.open_km,
            "map_url": trail.url,
            **{k: v for k, v in trail.extra.items() if v is not None},
            **self._area_entities(),
            **self._previous_ids(),
        }

    async def async_added_to_hass(self) -> None:
        """Refresh the area entity hints once the area entities are registered."""
        await super().async_added_to_hass()
        self._area_hints = self._area_entities()
        self.async_on_remove(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._async_area_entity_renamed
            )
        )

    @callback
    def _async_area_entity_renamed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        # A renamed area entity must be found by its new id.
        if event.data["action"] == "update" and "entity_id" not in event.data["changes"]:
            return
        hints = self._area_entities()
        if hints != getattr(self, "_area_hints", None):
            self._area_hints = hints
            self.async_write_ha_state()

    def _previous_ids(self) -> dict[str, list[str]]:
        options = self.registry_entry.options.get(DOMAIN, {}) if self.registry_entry else {}
        return {PREVIOUS_IDS: list(ids)} if (ids := options.get(PREVIOUS_IDS)) else {}

    def _area_entities(self) -> dict[str, str]:
        return area_entity_ids(self.hass, self.coordinator.config_entry.unique_id)


@dataclass
class LastOpenedData(ExtraStoredData):
    """What the last-opened sensor remembers over restarts."""

    last_opened: datetime | None
    was_open: bool | None

    def as_dict(self) -> dict[str, Any]:
        """Serialise for the restore state store."""
        return {
            "last_opened": self.last_opened.isoformat() if self.last_opened else None,
            "was_open": self.was_open,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Restore from the store."""
        opened = data.get("last_opened")
        return cls(dt_util.parse_datetime(opened) if opened else None, data.get("was_open"))


class LastOpenedSensor(TrailEntity, RestoreSensor):
    """When the trail last changed from closed to open.

    The sources do not report this, so it is inferred from status changes
    and kept over restarts. It stays unknown until an opening is seen.
    """

    _attr_translation_key = "last_opened"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: HiihtoladutCoordinator, trail_id: str) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, trail_id, "last_opened")
        self._last_opened: datetime | None = None
        self._was_open: bool | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the last opening and the status seen before the restart."""
        await super().async_added_to_hass()
        if (extra := await self.async_get_last_extra_data()) is not None:
            data = LastOpenedData.from_dict(extra.as_dict())
            self._last_opened, self._was_open = data.last_opened, data.was_open
        self._track()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._track()
        super()._handle_coordinator_update()

    def _track(self) -> None:
        trail = self._trail
        is_open = trail.is_open if trail else None
        if is_open is None:
            return
        if is_open and self._was_open is False:
            self._last_opened = dt_util.utcnow()
        self._was_open = is_open

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last opening."""
        return self._last_opened

    @property
    def extra_restore_state_data(self) -> LastOpenedData:
        """Data to keep over restarts."""
        return LastOpenedData(self._last_opened, self._was_open)


class AreaOpenKmSensor(CoordinatorEntity[HiihtoladutCoordinator], SensorEntity):
    """Open kilometres of all followed trails of the area."""

    _attr_has_entity_name = True
    _attr_translation_key = "area_open_km"
    _attr_attribution = ATTRIBUTION
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: HiihtoladutCoordinator, trail_ids: list[str]) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._trail_ids = trail_ids
        self._attr_unique_id = f"{entry.unique_id}_open_km"
        self._attr_device_info = area_device(entry)

    async def async_added_to_hass(self) -> None:
        """Follow the snow depth too: it can put a trail's status in doubt."""
        await super().async_added_to_hass()
        if (snow := self.coordinator.snow) is not None:
            self.async_on_remove(snow.async_add_listener(self._handle_coordinator_update))

    @property
    def available(self) -> bool:
        """A failed fetch keeps the last known data."""
        return True

    def _values(self) -> list[float]:
        trails = (self.coordinator.trail(t) for t in self._trail_ids)
        return [km for t in trails if t is not None and (km := t.km_open) is not None]

    @property
    def native_value(self) -> float | None:
        """Sum of open kilometres, unknown when no trail reports any."""
        values = self._values()
        return round(sum(values), 2) if values else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """How many followed trails are open."""
        trails = [self.coordinator.trail(t) for t in self._trail_ids]
        return {
            "trails_open": sum(1 for t in trails if t is not None and t.is_open),
            "trails_total": len(self._trail_ids),
        }


class LastFetchedSensor(CoordinatorEntity[HiihtoladutCoordinator], SensorEntity):
    """When the trail source last answered: the age of everything shown."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_fetched"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HiihtoladutCoordinator) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id}_last_fetched"
        self._attr_device_info = area_device(entry)

    @property
    def available(self) -> bool:
        """Most useful exactly when the source is down."""
        return True

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last successful fetch."""
        return self.coordinator.fetched

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Whether the source answered the latest attempt."""
        return {"source_ok": self.coordinator.source_ok}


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
        self._attr_device_info = area_device(entry)

    @property
    def available(self) -> bool:
        """Unavailable when FMI has no station data. A failed fetch keeps the last depth."""
        return self.coordinator.data is not None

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


class UvIndexSensor(CoordinatorEntity[UvCoordinator], SensorEntity):
    """UV index at the area."""

    _attr_has_entity_name = True
    _attr_translation_key = "uv_index"
    _attr_native_unit_of_measurement = UV_INDEX
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: UvCoordinator, entry: HiihtoladutConfigEntry) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.unique_id}_uv_index"
        self._attr_device_info = area_device(entry)

    @property
    def available(self) -> bool:
        """Unavailable when there is neither a forecast nor a measurement."""
        return super().available and self.coordinator.data is not None

    @property
    def attribution(self) -> str:
        """Credit the source in use."""
        data = self.coordinator.data
        if data is not None and data.source == SOURCE_STATION:
            return "Ilmatieteen laitos (CC BY 4.0)"
        return "Weather data by Open-Meteo.com (CC BY 4.0), Copernicus CAMS"

    @property
    def native_value(self) -> int | None:
        """Return the UV index as a whole number."""
        data = self.coordinator.data
        return data.index if data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Exposure level, today's peak and where the index comes from."""
        data = self.coordinator.data
        if data is None:
            return None
        attributes: dict[str, Any] = {
            "level": data.level,
            "peak_today": data.peak_index,
            "peak_time": data.peak_time if data.peak_index else None,
            "source": data.source,
        }
        if (reading := data.reading) is not None:
            attributes |= {
                "station": reading.station,
                "distance_km": reading.distance_km,
                "observed": reading.observed,
            }
        return attributes
