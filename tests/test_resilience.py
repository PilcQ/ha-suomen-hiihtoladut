"""Nothing may hang: slow, failing or empty answers never leave the integration stuck."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut import providers
from custom_components.hiihtoladut.const import (
    CONF_ADDRESS,
    CONF_AREA,
    CONF_PROVIDER,
    CONF_TRAILS,
    DOMAIN,
)
from custom_components.hiihtoladut.health import UNREACHABLE, async_get_health
from custom_components.hiihtoladut.providers import ProviderError
from custom_components.hiihtoladut.providers.fluent import DOMAIN_LIST_URL, FluentProvider

from .conftest import FakeProvider
from .test_fluent import KUOPIO, _load, _mock_kuopio

STATUS = "sensor.peltosaari_5_km_status"


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Entry that follows both trails."""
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


async def test_hanging_weather_does_not_delay_trails(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    with patch("custom_components.hiihtoladut.fmi_weather.async_fetch_weather", _hang):
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
        assert hass.states.get(STATUS).state == "groomed"
        assert hass.states.get("weather.riihimaki").state == "unavailable"
        # The unfinished request ends with the entry.
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_hanging_source_times_out(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    with (
        patch.object(FakeProvider, "async_get_trails", _hang),
        patch("custom_components.hiihtoladut.coordinator.UPDATE_TIMEOUT", 0.01, create=True),
    ):
        async with asyncio.timeout(5):
            await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert async_get_health(hass, entry).problem == UNREACHABLE


async def test_trails_missing_at_start_appear_later(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """An empty answer at startup must not leave the trails out until a restart."""
    trails, FakeProvider.trails = FakeProvider.trails, []
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(STATUS) is None

    for count in (1, 2, 2):
        FakeProvider.trails = trails[:count]
        freezer.tick(timedelta(minutes=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        area = hass.states.get("sensor.riihimaki_trails_open_km")
        assert area.attributes["trails_total"] == 2
        assert hass.states.get(STATUS).state == "groomed"
        assert hass.states.get("binary_sensor.peltosaari_5_km_in_use").state == "on"
        second = hass.states.get("sensor.hirvijarvi_10_km_status")
        assert (second is not None) == (count == 2)


async def test_fluent_works_while_the_portal_is_down(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """One failed update must not make the trails depend on the domain list."""
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    await provider.async_get_trails("kuopio")

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{KUOPIO}/public/venue-type/list", status=503)
    _mock_kuopio(aioclient_mock)
    with pytest.raises(ProviderError):
        await provider.async_get_trails("kuopio")

    aioclient_mock.clear_requests()
    aioclient_mock.get(DOMAIN_LIST_URL, status=503)
    _mock_kuopio(aioclient_mock)
    assert len(await provider.async_get_trails("kuopio")) == 4


async def test_fluent_requests_run_side_by_side(hass: HomeAssistant) -> None:
    provider = FluentProvider(async_get_clientsession(hass))
    provider.addresses["kuopio"] = KUOPIO
    barrier = asyncio.Barrier(3)
    names = {"venue-type": "types", "venue-status": "statuses", "venue": "venues"}

    async def get_json(url: str) -> object:
        await barrier.wait()  # passes only when all three are under way
        return _load(f"fluent_{names[url.split('/')[-2]]}.json")

    with patch.object(provider, "_get_json", get_json):
        async with asyncio.timeout(5):
            assert len(await provider.async_get_trails("kuopio")) == 4


@pytest.mark.parametrize("method", ["async_get_areas", "async_get_trails"])
async def test_config_flow_survives_unexpected_data(hass: HomeAssistant, method: str) -> None:
    with patch.object(FakeProvider, method, side_effect=AttributeError("not a dict")):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        if method == "async_get_areas":
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "cannot_connect"
            return
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AREA: "fake|riihimaki"}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_fluent_address_survives_a_restart(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """After the first update the trails load without the portal, also after a restart."""
    providers.PROVIDERS["fluent"] = FluentProvider
    _mock_kuopio(aioclient_mock)
    trail = _load("fluent_venues.json")["features"][0]["properties"]["id"]
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fluent_kuopio",
        title="Kuopio",
        data={CONF_PROVIDER: "fluent", CONF_AREA: "kuopio"},
        options={CONF_TRAILS: [trail]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data[CONF_ADDRESS] == KUOPIO

    aioclient_mock.clear_requests()
    aioclient_mock.get(DOMAIN_LIST_URL, status=503)
    _mock_kuopio(aioclient_mock)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert not [c for c in aioclient_mock.mock_calls if str(c[1]) == DOMAIN_LIST_URL]


async def test_moved_fluent_service_is_found_at_startup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An old saved address must not keep the setup failing."""
    providers.PROVIDERS["fluent"] = FluentProvider
    old = "https://old.example.com/api"
    for path in ("venue-type/list", "venue-status/list", "venue/list"):
        aioclient_mock.get(f"{old}/public/{path}", status=404)
    _mock_kuopio(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fluent_kuopio",
        title="Kuopio",
        data={CONF_PROVIDER: "fluent", CONF_AREA: "kuopio", CONF_ADDRESS: old},
        options={CONF_TRAILS: []},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data[CONF_ADDRESS] == KUOPIO
