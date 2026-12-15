"""Sensor and setup tests."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN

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
    assert hass.states.get("sensor.peltosaari_5_km_status").state == STATE_UNAVAILABLE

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
