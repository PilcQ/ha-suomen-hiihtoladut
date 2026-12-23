"""Repair issues and diagnostics when a trail source breaks or changes."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.diagnostics import async_get_config_entry_diagnostics
from custom_components.hiihtoladut.providers import ProviderDataError

from .conftest import FakeProvider

TRANSLATIONS = Path(__file__).parent.parent / "custom_components/hiihtoladut/translations"


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1", "t2"]},
    )
    entry.add_to_hass(hass)
    return entry


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(minutes=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _issue(hass: HomeAssistant, entry: MockConfigEntry, kind: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{kind}_{entry.entry_id}")


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_short_outage_raises_no_issue(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _set_up(hass, entry)
    FakeProvider.fail = True
    await _poll(hass, freezer, 3)
    FakeProvider.fail = False
    await _poll(hass, freezer)
    FakeProvider.fail = True
    await _poll(hass, freezer, 3)
    assert not ir.async_get(hass).issues


async def test_long_outage_raises_issue_that_clears(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _set_up(hass, entry)
    FakeProvider.fail = True
    await _poll(hass, freezer, 7)
    issue = _issue(hass, entry, "source")
    assert issue.translation_key == "source_unreachable"
    assert issue.translation_placeholders == {
        "area": "Riihimäki",
        "source": "Fake trails",
        "error": "boom",
    }

    FakeProvider.fail = False
    await _poll(hass, freezer)
    assert _issue(hass, entry, "source") is None


async def test_outage_from_startup_raises_issue(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Home Assistant retries the setup: the outage must still be counted as one."""
    FakeProvider.fail = True
    await _set_up(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await _poll(hass, freezer, 7)
    assert _issue(hass, entry, "source").translation_key == "source_unreachable"


@pytest.mark.parametrize("error", [ProviderDataError("no features"), KeyError("properties")])
async def test_changed_format_raises_issue(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    error: Exception,
) -> None:
    await _set_up(hass, entry)
    FakeProvider.error = error
    await _poll(hass, freezer, 7)
    issue = _issue(hass, entry, "source")
    assert issue.translation_key == "source_changed"
    assert issue.learn_more_url.endswith("/issues")


async def test_unrecognised_values_raise_issue_but_keep_entities(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _set_up(hass, entry)
    FakeProvider.problem = "unknown status values: Auki"
    await _poll(hass, freezer, 7)
    assert _issue(hass, entry, "source").translation_key == "source_changed"
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"


async def test_missing_trail_raises_issue_with_its_name(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _set_up(hass, entry)
    trails = FakeProvider.trails
    FakeProvider.trails = trails[:1]
    await _poll(hass, freezer, 3)
    assert _issue(hass, entry, "trails_missing") is None
    await _poll(hass, freezer, 4)
    issue = _issue(hass, entry, "trails_missing")
    assert issue.translation_placeholders["trails"] == "Hirvijärvi 10 km"
    assert _issue(hass, entry, "source") is None

    FakeProvider.trails = trails
    await _poll(hass, freezer)
    assert _issue(hass, entry, "trails_missing") is None


async def test_issues_removed_with_the_entry(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    FakeProvider.fail = True
    await _set_up(hass, entry)
    await _poll(hass, freezer, 7)
    assert _issue(hass, entry, "source")
    await hass.config_entries.async_remove(entry.entry_id)
    assert _issue(hass, entry, "source") is None


async def test_issue_removed_on_unload(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _set_up(hass, entry)
    FakeProvider.fail = True
    await _poll(hass, freezer, 7)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert _issue(hass, entry, "source") is None


async def test_diagnostics_when_setup_fails(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    FakeProvider.fail = True
    await _set_up(hass, entry)
    await _poll(hass, freezer, 2)
    result = await async_get_config_entry_diagnostics(hass, entry)
    source = result["source"]
    assert source["problem"] == "source_unreachable"
    assert source["error"] == "boom"
    assert source["failed_updates"] >= 2
    assert source["failing_since"] is not None
    assert source["last_success"] is None
    json.dumps(result)


async def test_diagnostics_when_healthy(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await _set_up(hass, entry)
    source = (await async_get_config_entry_diagnostics(hass, entry))["source"]
    assert source["problem"] is None
    assert source["failed_updates"] == 0
    assert source["last_success"] is not None


def test_issue_translations_match() -> None:
    issues = {
        lang: json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))["issues"]
        for lang in ("en", "fi")
    }
    for lang in issues.values():
        assert set(lang) == {"source_unreachable", "source_changed", "trails_missing"}
        for key, text in lang.items():
            assert "{area}" in text["title"]
            assert ("{trails}" if key == "trails_missing" else "{error}") in text["description"]
