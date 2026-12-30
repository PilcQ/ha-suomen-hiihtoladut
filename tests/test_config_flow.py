"""Config and options flow tests."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hiihtoladut import providers
from custom_components.hiihtoladut.const import (
    CONF_AREA,
    CONF_PROVIDER,
    CONF_SCAN_INTERVAL,
    CONF_TRAILS,
    DOMAIN,
)
from custom_components.hiihtoladut.diagnostics import async_get_config_entry_diagnostics
from custom_components.hiihtoladut.providers import Trail, TrailStatus

from .conftest import FakeProvider


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_full_flow(hass: HomeAssistant) -> None:
    """Single provider skips the source step and creates an entry."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "area"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    assert result["step_id"] == "trails"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TRAILS: ["t1"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Riihimäki"
    assert result["data"][CONF_PROVIDER] == "fake"
    assert result["data"][CONF_AREA] == "riihimaki"
    assert result["options"] == {CONF_TRAILS: ["t1"]}
    assert result["result"].unique_id == "fake_riihimaki"


async def test_provider_step_when_several(hass: HomeAssistant) -> None:
    """With more than one source the user picks it first."""

    class Other(FakeProvider):
        key = "other"
        name = "Other"

    providers.PROVIDERS["other"] = Other
    result = await _start(hass)
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PROVIDER: "other"}
    )
    assert result["step_id"] == "area"


async def test_no_providers(hass: HomeAssistant) -> None:
    providers.PROVIDERS.clear()
    result = await _start(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_providers"


async def test_areas_unreachable(hass: HomeAssistant) -> None:
    FakeProvider.fail = True
    result = await _start(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_trails_unreachable_then_recover(hass: HomeAssistant) -> None:
    result = await _start(hass)
    FakeProvider.fail = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    FakeProvider.fail = False
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    assert result["step_id"] == "trails"


async def test_no_trails(hass: HomeAssistant) -> None:
    FakeProvider.trails = []
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    assert result["errors"] == {"base": "no_trails"}


async def test_empty_selection(hass: HomeAssistant) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TRAILS: []})
    assert result["errors"] == {"base": "no_selection"}


async def test_already_configured(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="fake_riihimaki").add_to_hass(hass)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1"]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRAILS: ["t1", "t2"], CONF_SCAN_INTERVAL: 60}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_TRAILS] == ["t1", "t2"]
    assert hass.states.get("sensor.hirvijarvi_10_km_status") is not None


async def _set_up(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki", "area_name": "Riihimäki"},
        options={CONF_TRAILS: ["t1"], **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_options_flow_drops_missing_trail(hass: HomeAssistant) -> None:
    """A followed trail the source no longer lists must not block saving."""
    entry = await _set_up(hass, **{CONF_TRAILS: ["t1", "gone"]})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    trails = next(key for key in result["data_schema"].schema if key == CONF_TRAILS)
    # Save the form as it was opened, like the frontend does.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRAILS: trails.default(), CONF_SCAN_INTERVAL: 60}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {CONF_TRAILS: ["t1"], CONF_SCAN_INTERVAL: 60}


async def test_options_flow_empty_selection(hass: HomeAssistant) -> None:
    """Saving without any trail is refused, and the typed interval stays in the form."""
    entry = await _set_up(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRAILS: [], CONF_SCAN_INTERVAL: 90}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_selection"}
    interval = next(key for key in result["data_schema"].schema if key == CONF_SCAN_INTERVAL)
    assert interval.default() == 90
    assert entry.options == {CONF_TRAILS: ["t1"]}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRAILS: ["t2"], CONF_SCAN_INTERVAL: 90}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {CONF_TRAILS: ["t2"], CONF_SCAN_INTERVAL: 90}


async def test_options_flow_source_lists_no_trails(hass: HomeAssistant) -> None:
    """An empty list from the source must not wipe the followed trails."""
    FakeProvider.trails = []
    entry = await _set_up(hass)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_trails"
    assert entry.options == {CONF_TRAILS: ["t1"]}


async def test_options_flow_not_loaded(hass: HomeAssistant) -> None:
    """While setup is retrying there is no trail list, so Configure explains that."""
    FakeProvider.fail = True
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1"]},
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_loaded"


def _entities(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Entity IDs by unique ID."""
    found = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {e.unique_id: e.entity_id for e in found}


async def test_reconfigure_to_another_area(hass: HomeAssistant) -> None:
    """Area entities keep their IDs, and the old area's trails are removed."""
    entry = await _set_up(hass, **{CONF_SCAN_INTERVAL: 60})
    before = _entities(hass, entry)
    area_keys = ("open_km", "snow_depth", "weather")
    assert all(f"fake_riihimaki_{key}" in before for key in area_keys)
    assert any(uid.startswith("fake_riihimaki_t1_") for uid in before)

    FakeProvider.trails = [Trail(id="k9", name="Kauppi 9 km", status=TrailStatus.OPEN)]
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "area"
    (area,) = result["data_schema"].schema
    assert area.default() == "riihimaki"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "tampere"}
    )
    assert result["step_id"] == "trails"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TRAILS: ["k9"]}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.title == "Tampere"
    assert entry.unique_id == "fake_tampere"
    assert entry.data[CONF_AREA] == "tampere"
    assert entry.options == {CONF_TRAILS: ["k9"], CONF_SCAN_INTERVAL: 60}

    after = _entities(hass, entry)
    for key in area_keys:
        assert after[f"fake_tampere_{key}"] == before[f"fake_riihimaki_{key}"]
    assert not any(uid.startswith("fake_riihimaki") for uid in after)
    assert any(uid.startswith("fake_tampere_k9_") for uid in after)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert {d.name for d in devices} == {"Tampere", "Kauppi 9 km"}


async def test_reconfigure_same_area(hass: HomeAssistant) -> None:
    """The same area keeps every entity and suggests the followed trails."""
    entry = await _set_up(hass)
    before = _entities(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "riihimaki"}
    )
    (trails,) = result["data_schema"].schema
    assert trails.default() == ["t1"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TRAILS: ["t1", "t2"]}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert before.items() <= _entities(hass, entry).items()
    assert hass.states.get("sensor.hirvijarvi_10_km_status") is not None


async def test_reconfigure_to_configured_area(hass: HomeAssistant) -> None:
    """An area that another entry uses is refused and nothing is removed."""
    entry = await _set_up(hass)
    before = _entities(hass, entry)
    MockConfigEntry(domain=DOMAIN, unique_id="fake_tampere").add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AREA: "tampere"}
    )
    assert result["reason"] == "already_configured"
    assert _entities(hass, entry) == before


async def test_reconfigure_to_another_source(hass: HomeAssistant) -> None:
    """A new source drops the old source's update interval."""

    class Other(FakeProvider):
        key = "other"
        name = "Other"

    providers.PROVIDERS["other"] = Other
    entry = await _set_up(hass, **{CONF_SCAN_INTERVAL: 60})
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "user"
    (source,) = result["data_schema"].schema
    assert source.default() == "fake"
    for user_input in (
        {CONF_PROVIDER: "other"},
        {CONF_AREA: "riihimaki"},
        {CONF_TRAILS: ["t2"]},
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == "other_riihimaki"
    assert entry.options == {CONF_TRAILS: ["t2"]}


async def test_diagnostics(hass: HomeAssistant) -> None:
    entry = await _set_up(hass, **{CONF_TRAILS: ["t1", "gone"]})
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["trail_count"] == 2
    assert result["followed_missing"] == ["gone"]
    assert result["trails"]["t1"]["status"] == "groomed"
    assert result["last_error"] is None
