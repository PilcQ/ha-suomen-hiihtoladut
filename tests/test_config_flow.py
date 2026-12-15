"""Config and options flow tests."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hiihtoladut import providers
from custom_components.hiihtoladut.const import (
    CONF_AREA,
    CONF_PROVIDER,
    CONF_SCAN_INTERVAL,
    CONF_TRAILS,
    DOMAIN,
)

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
