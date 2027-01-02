"""Sensor and setup tests."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.providers import Trail, TrailStatus

from .conftest import GROOMED_AT, FakeProvider


def _entry(hass: HomeAssistant, trails: list[str]) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: trails},
    )
    entry.add_to_hass(hass)
    return entry


async def test_sensors(hass: HomeAssistant) -> None:
    entry = _entry(hass, ["t1", "t2"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    status = hass.states.get("sensor.peltosaari_5_km_status")
    assert status.state == "groomed"
    assert status.attributes["style"] == "both"
    assert status.attributes["length_km"] == 5.0
    assert status.attributes["lit"] is True
    assert status.attributes["notes"] == "Latu ajettu aamulla"

    assert status.attributes["map_url"] == "https://example.com/t1"

    groomed = hass.states.get("sensor.peltosaari_5_km_last_groomed")
    assert groomed.state == GROOMED_AT.isoformat()

    assert hass.states.get("sensor.hirvijarvi_10_km_status").state == "closed"
    assert hass.states.get("sensor.hirvijarvi_10_km_last_groomed").state == "unknown"


async def test_setup_retry_when_source_down(hass: HomeAssistant) -> None:
    FakeProvider.fail = True
    entry = _entry(hass, ["t1"])
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_update_failure_and_removed_trail(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = _entry(hass, ["t1", "t2"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    FakeProvider.fail = True
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # The last known data stays, and its age is told.
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"
    assert hass.states.get("sensor.riihimaki_data_fetched").attributes["source_ok"] is False

    FakeProvider.fail = False
    FakeProvider.trails = FakeProvider.trails[:1]
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"
    assert hass.states.get("sensor.hirvijarvi_10_km_status").state == STATE_UNAVAILABLE


async def test_unload(hass: HomeAssistant) -> None:
    entry = _entry(hass, ["t1"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_in_use_and_open_km(hass: HomeAssistant) -> None:
    entry = _entry(hass, ["t1", "t2"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("binary_sensor.peltosaari_5_km_in_use").state == "on"
    assert hass.states.get("binary_sensor.hirvijarvi_10_km_in_use").state == "off"
    in_use = hass.states.get("binary_sensor.peltosaari_5_km_in_use")
    assert in_use.attributes["open_km"] == 5.0

    # Without segment data, an open trail counts with its whole length.
    assert float(hass.states.get("sensor.peltosaari_5_km_open_km").state) == 5.0
    assert hass.states.get("sensor.hirvijarvi_10_km_open_km").state == "unknown"

    area = hass.states.get("sensor.riihimaki_trails_open_km")
    assert float(area.state) == 5.0
    assert area.attributes["trails_open"] == 1
    assert area.attributes["trails_total"] == 2


async def test_unknown_status_in_use_unknown(hass: HomeAssistant) -> None:
    FakeProvider.trails = [Trail(id="t3", name="Uusi latu")]
    entry = _entry(hass, ["t3"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.uusi_latu_in_use").state == "unknown"
    assert hass.states.get("sensor.riihimaki_trails_open_km").state == "unknown"


async def test_last_opened(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-15T12:00:00+00:00")
    entry = _entry(hass, ["t1", "t2"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # The opening time of a trail already open at start is not known.
    assert hass.states.get("sensor.peltosaari_5_km_last_opened").state == "unknown"
    assert hass.states.get("sensor.hirvijarvi_10_km_last_opened").state == "unknown"

    FakeProvider.trails[1].status = TrailStatus.OPEN
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    opened = hass.states.get("sensor.hirvijarvi_10_km_last_opened").state
    assert opened == "2026-12-15T12:31:00+00:00"

    # Staying open keeps the time; closing keeps it too.
    FakeProvider.trails[1].status = TrailStatus.CLOSED
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hirvijarvi_10_km_last_opened").state == opened


async def test_last_opened_restored(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-16T08:00:00+00:00")
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State("sensor.hirvijarvi_10_km_last_opened", "2026-12-01T10:00:00+00:00"),
                {"last_opened": "2026-12-01T10:00:00+00:00", "was_open": False},
            )
        ],
    )
    FakeProvider.trails[1].status = TrailStatus.OPEN
    entry = _entry(hass, ["t2"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Closed before the restart and open now: it opened while HA was down.
    assert (
        hass.states.get("sensor.hirvijarvi_10_km_last_opened").state == "2026-12-16T08:00:00+00:00"
    )


async def test_renamed_area_entity_is_found(hass: HomeAssistant) -> None:
    """The card finds the fetch time also after the sensor got another entity ID."""
    entry = _entry(hass, ["t1"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    er.async_get(hass).async_update_entity(
        "sensor.riihimaki_data_fetched", new_entity_id="sensor.suomi_riihimaki_data_fetched"
    )
    await hass.async_block_till_done()
    status = hass.states.get("sensor.peltosaari_5_km_status")
    assert status.attributes["area_fetched_entity"] == "sensor.suomi_riihimaki_data_fetched"


async def test_status_sensor_remembers_its_earlier_ids(hass: HomeAssistant) -> None:
    """The card finds a renamed trail by the entity ID it was configured with."""
    entry = _entry(hass, ["t1"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    old, new, newest = (f"sensor.{p}peltosaari_5_km_status" for p in ("", "suomi_", "piha_"))
    assert "previous_entity_ids" not in hass.states.get(old).attributes

    registry = er.async_get(hass)
    registry.async_update_entity(old, new_entity_id=new)
    await hass.async_block_till_done()
    assert hass.states.get(new).attributes["previous_entity_ids"] == [old]
    registry.async_update_entity(new, new_entity_id=newest)
    await hass.async_block_till_done()
    assert hass.states.get(newest).attributes["previous_entity_ids"] == [old, new]

    # Kept over a reload, and the present ID is never among the earlier ones.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(newest).attributes["previous_entity_ids"] == [old, new]
    registry.async_update_entity(newest, new_entity_id=old)
    await hass.async_block_till_done()
    assert hass.states.get(old).attributes["previous_entity_ids"] == [new, newest]


async def test_only_status_sensors_remember_earlier_ids(hass: HomeAssistant) -> None:
    entry = _entry(hass, ["t1"])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    registry.async_update_entity(
        "sensor.peltosaari_5_km_open_km", new_entity_id="sensor.suomi_peltosaari_5_km_open_km"
    )
    await hass.async_block_till_done()
    assert DOMAIN not in registry.async_get("sensor.suomi_peltosaari_5_km_open_km").options
