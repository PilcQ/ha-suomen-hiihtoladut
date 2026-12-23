"""The trail-opened notification blueprint is valid and renders the message."""

from __future__ import annotations

from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict, substitute
from homeassistant.util.yaml.objects import Input
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

PATH = Path(__file__).parents[1] / "blueprints" / "automation" / "hiihtoladut" / "latu_avattu.yaml"


def _render(hass: HomeAssistant, _unused: dict, weather_input: str) -> str:
    raw = load_yaml_dict(PATH)["variables"]
    values = {"weather_input": weather_input, "trigger": {"entity_id": "binary_sensor.latu"}}
    for key, value in raw.items():
        if isinstance(value, Input):
            continue
        values[key] = Template(value, hass).async_render(values, parse_result=False).strip()
    return values["message"]


def test_blueprint_valid() -> None:
    blueprint = Blueprint(
        load_yaml_dict(PATH), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    assert set(blueprint.inputs) == {"trails", "notify_device", "weather", "title"}


async def test_message(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "binary_sensor.latu",
        "on",
        {"friendly_name": "Riutta", "area_weather_entity": "weather.riihimaki"},
    )
    hass.states.async_set("weather.riihimaki", "cloudy", {"temperature": -4.3})
    hass.states.async_set("weather.other", "sunny", {"temperature": 2})

    assert _render(hass, {}, "") == "Riutta auki, \u22124 °C"  # minus sign
    assert _render(hass, {}, "weather.other") == "Riutta auki, 2 °C"

    hass.states.async_set("binary_sensor.latu", "on", {"friendly_name": "Riutta"})
    assert _render(hass, {}, "") == "Riutta auki"


async def test_message_uses_trail_device_name(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain="hiihtoladut")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("hiihtoladut", "x")},
        name="Riuttan kuntorata, tykkilatu",
    )
    er.async_get(hass).async_get_or_create(
        "binary_sensor", "hiihtoladut", "x_in_use", device_id=device.id, suggested_object_id="latu"
    )
    hass.states.async_set("binary_sensor.latu", "on", {"friendly_name": "Käytössä"})
    assert _render(hass, {}, "") == "Riuttan kuntorata, tykkilatu auki"


async def test_groomed_blueprint(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Helsinki")
    freezer.move_to("2026-12-15T06:00:00+00:00")
    raw = load_yaml_dict(PATH.with_name("latu_kunnostettu.yaml"))
    blueprint = Blueprint(raw, expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
    assert set(blueprint.inputs) == {"trails", "notify_device", "title"}

    config = {key: value for key, value in raw.items() if key != "blueprint"}
    sensor = "sensor.latu"
    config = substitute(config, {"trails": [sensor], "notify_device": "abc", "title": "Latu"})
    # An event with the same content instead of a phone.
    message = config["actions"][0]["message"]
    config["actions"] = [{"event": "notified", "event_data": {"message": message}}]
    assert await async_setup_component(hass, "automation", {"automation": config})
    events = async_capture_events(hass, "notified")

    async def states(*values: str) -> None:
        for value in values:
            hass.states.async_set(sensor, value, {"friendly_name": "Riutta"})
            await hass.async_block_till_done()

    old, new = "2026-12-14T04:45:00+00:00", "2026-12-15T04:45:00+00:00"
    # First value after a start, a return from unavailable and a correction backwards.
    await states(old, "unavailable", new, old)
    assert events == []
    await states(new)
    assert [e.data["message"] for e in events] == ["Riutta kunnostettu klo 6.45"]
