"""The last successful response is kept on disk, and fetches never delay the start."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.fmi_weather import FmiWeather, ForecastHour
from custom_components.hiihtoladut.providers import SkiStyle, Trail, TrailStatus
from custom_components.hiihtoladut.snow import SnowDepth
from custom_components.hiihtoladut.store import AreaStore
from custom_components.hiihtoladut.uv import UvForecast

from .conftest import FakeProvider

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
STATUS = "sensor.peltosaari_5_km_status"
IN_USE = "binary_sensor.peltosaari_5_km_in_use"
FETCHED = "sensor.riihimaki_data_fetched"
FETCHES = {
    "snow.async_fetch_place": (SnowDepth(12.0, NOW), None),
    "fmi_weather.async_fetch_weather": FmiWeather(
        -4.0, 2.0, 90.0, NOW, "snowy", (60.7, 24.8), [ForecastHour(NOW, -5.0, "snowy")]
    ),
    "uv.async_fetch_forecast": UvForecast(NOW, [(NOW, 1.0), (NOW + timedelta(hours=12), 1.0)]),
}


@pytest.fixture
def entry(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> MockConfigEntry:
    freezer.move_to(NOW)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1", "t2"]},
    )
    entry.add_to_hass(hass)
    return entry


async def _hang(*args: object) -> None:
    await asyncio.Event().wait()


def _patch_fetches(**kwargs):
    patches = [
        patch(f"custom_components.hiihtoladut.{name}", **(kwargs or {"return_value": value}))
        for name, value in FETCHES.items()
    ]
    return patches


async def _first_run(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Everything works once, then the entry is unloaded as in a restart."""
    patches = _patch_fetches()
    for p in patches:
        p.start()
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        for p in patches:
            p.stop()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_start_shows_saved_data_while_every_source_hangs(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _first_run(hass, entry)
    hass.set_state(CoreState.not_running)
    freezer.move_to(NOW + timedelta(hours=1))
    patches = [*_patch_fetches(new=_hang), patch.object(FakeProvider, "async_get_trails", _hang)]
    for p in patches:
        p.start()
    try:
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
        assert hass.states.get(STATUS).state == "groomed"
        assert hass.states.get(STATUS).attributes["notes"] == "Latu ajettu aamulla"
        assert hass.states.get(FETCHED).state == NOW.isoformat()
        assert float(hass.states.get("sensor.riihimaki_snow_depth").state) == 12
        assert hass.states.get("weather.riihimaki").attributes["temperature"] == -4
        assert hass.states.get("sensor.riihimaki_uv_index").state == "1"
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches:
            p.stop()


async def test_start_without_saved_data_does_not_wait(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The first start after an update: trails appear when the source answers."""
    hass.set_state(CoreState.not_running)
    release = asyncio.Event()

    async def slow(self: FakeProvider, area: str) -> list[Trail]:
        await release.wait()
        return list(FakeProvider.trails)

    with patch.object(FakeProvider, "async_get_trails", slow):
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
        assert hass.states.get(STATUS) is None
        assert hass.states.get(FETCHED).state == "unknown"
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(STATUS).state == "groomed"
    assert hass.states.get(FETCHED).state == NOW.isoformat()


async def test_outage_keeps_data_and_opening_is_noticed_after_it(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    FakeProvider.trails[0].status = TrailStatus.CLOSED
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    changes: list[tuple[str, str]] = []
    hass.bus.async_listen(
        "state_changed",
        lambda e: (
            changes.append((e.data["old_state"].state, e.data["new_state"].state))
            if e.data["entity_id"] == IN_USE
            and e.data["old_state"].state != e.data["new_state"].state
            else None
        ),
    )

    async def poll() -> None:
        freezer.tick(timedelta(minutes=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    FakeProvider.fail = True
    await poll()
    assert hass.states.get(IN_USE).state == "off"
    fetched = hass.states.get(FETCHED)
    assert fetched.state == NOW.isoformat()
    assert fetched.attributes["source_ok"] is False

    FakeProvider.fail = False
    FakeProvider.trails[0].status = TrailStatus.OPEN
    await poll()
    # Straight from off to on, which the notification blueprint waits for.
    assert changes == [("off", "on")]
    assert hass.states.get(FETCHED).attributes["source_ok"] is True


async def test_groomed_gets_old_during_an_outage(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    FakeProvider.trails[0].last_groomed = NOW
    FakeProvider.trails[0].reported = TrailStatus.OPEN
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(STATUS).state == "groomed"
    FakeProvider.fail = True
    for hours, expected in ((20, "groomed"), (25, "open")):
        freezer.move_to(NOW + timedelta(hours=hours))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(STATUS).state == expected


async def test_trail_survives_the_disk(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    trail = Trail(
        "t",
        "Latu",
        TrailStatus.GROOMED,
        NOW,
        SkiStyle.CLASSIC,
        extra={"condition_updated": NOW, "segments": 3},
        reported=TrailStatus.UNKNOWN,
    )
    await AreaStore(hass, entry).async_set("trails", [trail])
    store = AreaStore(hass, entry)
    await store.async_load()
    assert store.get("trails", lambda saved: [Trail.from_saved(t) for t in saved]) == [trail]


async def test_unusable_file_is_ignored(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict
) -> None:
    key = f"{DOMAIN}.{entry.entry_id}"
    for data in (
        {"area": "fake_riihimaki", "trails": {"fetched": 1, "trails": [{"id": "x"}]}, "snow": 5},
        {"area": "fake_tampere", "trails": {"fetched": dt_util.utcnow().isoformat()}},
    ):
        hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state is ConfigEntryState.LOADED
        assert hass.states.get(STATUS).state == "groomed"
        assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage
