"""UV index tests, with real FMI measurements and Open-Meteo data of 15 April 2026."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict, substitute
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.diagnostics import async_get_config_entry_diagnostics
from custom_components.hiihtoladut.fmi_weather import FmiWeather, parse_position
from custom_components.hiihtoladut.uv import (
    FMI_WFS_URL,
    OPEN_METEO_URL,
    UvData,
    UvError,
    async_fetch_forecast,
    async_fetch_uv,
    nearest_reading,
    parse_forecast,
    parse_uv,
)

FIXTURES = Path(__file__).parent / "fixtures"
UV_XML = (FIXTURES / "fmi_uv.xml").read_text(encoding="utf-8")
FORECAST = json.loads((FIXTURES / "open_meteo_uv.json").read_text(encoding="utf-8"))
MEASURED = datetime(2026, 4, 15, 11, 0, tzinfo=UTC)
NOW = MEASURED + timedelta(minutes=10)
BLUEPRINT = (
    Path(__file__).parents[1] / "blueprints" / "automation" / "hiihtoladut" / "uv_varoitus.yaml"
)
SENSOR = "sensor.riihimaki_uv_index"

RIIHIMAKI = (60.74, 24.78)


def test_parse_newest_of_every_station() -> None:
    readings = parse_uv(UV_XML)
    assert {r.station: r.value for r in readings} == {
        "Parainen Utö": 2.6,
        "Helsinki Kumpula": 2.4,
        "Jokioinen Ilmala": 2.6,
        "Sotkamo Kuolaniemi": 0.6,
        "Sodankylä Tähtelä": 1.8,
    }
    assert all(r.observed == MEASURED for r in readings)


def test_parse_skips_missing_values() -> None:
    readings = parse_uv(UV_XML.replace(">2.6<", ">NaN<"))
    assert next(r for r in readings if r.station == "Jokioinen Ilmala").value == 2.3


@pytest.mark.parametrize(
    ("position", "station"),
    [
        (RIIHIMAKI, "Helsinki Kumpula"),
        ((61.5, 23.8), "Jokioinen Ilmala"),  # Tampere
        ((65.01, 25.47), "Sotkamo Kuolaniemi"),  # Oulu
        ((69.9, 27.0), "Sodankylä Tähtelä"),  # Utsjoki
        ((63.1, 21.6), "Jokioinen Ilmala"),  # Vaasa
    ],
)
def test_nearest_station(position: tuple[float, float], station: str) -> None:
    assert nearest_reading(parse_uv(UV_XML), position, NOW).station == station


def test_nearest_ignores_old_and_distant() -> None:
    readings = parse_uv(UV_XML)
    assert nearest_reading(readings, RIIHIMAKI, NOW + timedelta(hours=1)) is None
    lapland = [r for r in readings if r.station == "Sodankylä Tähtelä"]
    assert nearest_reading(lapland, RIIHIMAKI, NOW) is None


@pytest.mark.parametrize(
    ("value", "index", "level"),
    [
        (0.0, 0, "low"),
        (2.4, 2, "low"),
        (2.5, 3, "moderate"),
        (5.5, 6, "high"),
        (7.5, 8, "very_high"),
    ],
)
def test_levels(value: float, index: int, level: str) -> None:
    data = UvData(value, "open_meteo")
    assert (data.index, data.level) == (index, level)


async def test_forecast(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Helsinki")
    forecast = parse_forecast(FORECAST, NOW)
    values = dict(forecast.hours)
    noon = datetime(2026, 4, 15, 12, 0, tzinfo=UTC)
    assert forecast.value_at(noon) == values[noon]
    half = (values[noon] + values[noon + timedelta(hours=1)]) / 2
    assert forecast.value_at(noon + timedelta(minutes=30)) == pytest.approx(half)
    assert forecast.value_at(noon + timedelta(days=3)) is None

    time, peak = forecast.peak(NOW)
    assert time.date() == NOW.date()
    assert peak == max(v for t, v in values.items() if t.date() == NOW.date())


@pytest.mark.parametrize(
    "data",
    [
        {},
        [],
        {"hourly": {"time": [1], "uv_index": [None]}},
        {"hourly": {"time": [1, 2], "uv_index": [1.0]}},
    ],
)
def test_forecast_unexpected_data(data: object) -> None:
    with pytest.raises(UvError):
        parse_forecast(data, NOW)


@pytest.mark.parametrize(("status", "text"), [(429, "{}"), (200, "<html>"), (200, "{}")])
async def test_forecast_fetch_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, text: str
) -> None:
    aioclient_mock.get(OPEN_METEO_URL, status=status, text=text)
    with pytest.raises(UvError):
        await async_fetch_forecast(async_get_clientsession(hass), RIIHIMAKI)


def test_position() -> None:
    forecast = (FIXTURES / "fmi_forecast.xml").read_text(encoding="utf-8")
    assert parse_position(forecast) == (62.89256, 27.63331)
    assert parse_position("<a/>") is None


@pytest.mark.parametrize(("status", "text"), [(500, "oops"), (200, "<broken")])
async def test_fetch_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, text: str
) -> None:
    aioclient_mock.get(FMI_WFS_URL, status=status, text=text)
    with pytest.raises(UvError):
        await async_fetch_uv(async_get_clientsession(hass))


async def _setup(hass: HomeAssistant, weather: FmiWeather | None) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1"]},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.hiihtoladut.fmi_weather.async_fetch_weather", return_value=weather
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _forecast_calls(aioclient_mock: AiohttpClientMocker) -> list:
    return [c for c in aioclient_mock.mock_calls if c[1].host == "air-quality-api.open-meteo.com"]


async def test_uv_sensor_forecast(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    morning = datetime(2026, 4, 15, 5, 0, tzinfo=UTC)
    freezer.move_to(morning)
    aioclient_mock.get(FMI_WFS_URL, status=503)
    aioclient_mock.get(OPEN_METEO_URL, json=FORECAST)
    entry = await _setup(hass, FmiWeather(position=RIIHIMAKI))
    coordinator = entry.runtime_data.uv
    time, peak = coordinator.data.peak_time, coordinator.data.peak

    state = hass.states.get(SENSOR)
    assert int(state.state) < int(peak + 0.5)
    assert state.attributes["peak_today"] == int(peak + 0.5)
    assert state.attributes["peak_time"] == time
    assert state.attributes["source"] == "open_meteo"
    assert "Open-Meteo.com" in state.attributes["attribution"]
    assert "station" not in state.attributes
    query = _forecast_calls(aioclient_mock)[0][1].query
    assert (query["latitude"], query["longitude"]) == ("60.74", "24.78")

    # The value follows the clock without a new request.
    freezer.move_to(time)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state == str(int(peak + 0.5))
    assert len(_forecast_calls(aioclient_mock)) == 1 + (time - morning >= timedelta(hours=6))

    # An outage: the old forecast is used for a day, then nothing is invented.
    aioclient_mock.clear_requests()
    aioclient_mock.get(OPEN_METEO_URL, status=500)
    aioclient_mock.get(FMI_WFS_URL, status=503)
    freezer.move_to(morning + timedelta(hours=20))
    await coordinator.async_refresh()
    assert coordinator.data.source == "open_meteo"
    freezer.move_to(time + timedelta(hours=25))
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False


async def test_uv_sensor_station(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Without the forecast the nearest station is used."""
    freezer.move_to(NOW)
    aioclient_mock.get(OPEN_METEO_URL, status=500)
    aioclient_mock.get(FMI_WFS_URL, text=UV_XML.replace(">2.4<", ">2.5<"))
    entry = await _setup(hass, FmiWeather(position=RIIHIMAKI))

    state = hass.states.get(SENSOR)
    assert state.state == "3"
    assert state.attributes["level"] == "moderate"
    assert state.attributes["source"] == "fmi_station"
    assert state.attributes["peak_today"] is None
    assert "Ilmatieteen laitos" in state.attributes["attribution"]
    assert state.attributes["station"] == "Helsinki Kumpula"
    assert state.attributes["distance_km"] == 61
    assert state.attributes["observed"] == MEASURED
    trail = hass.states.get("sensor.peltosaari_5_km_status")
    assert trail.attributes["area_uv_entity"] == SENSOR

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["uv_source"] == "fmi_station"
    assert diagnostics["uv_update_success"] is True


@pytest.mark.parametrize("weather", [None, FmiWeather(position=RIIHIMAKI)])
async def test_uv_failure_does_not_block_trails(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, weather: FmiWeather | None
) -> None:
    aioclient_mock.get(OPEN_METEO_URL, status=500)
    aioclient_mock.get(FMI_WFS_URL, status=503)
    await _setup(hass, weather)
    assert hass.states.get(SENSOR).state == "unavailable"
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"


def test_blueprint_valid() -> None:
    blueprint = Blueprint(
        load_yaml_dict(BLUEPRINT), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    assert set(blueprint.inputs) == {
        "uv_sensor",
        "notify_device",
        "uv_limit",
        "morning_time",
        "trails",
        "title",
    }


async def _automation(hass: HomeAssistant, trails: list[str]) -> list:
    raw = load_yaml_dict(BLUEPRINT)
    raw.pop("blueprint")
    config = substitute(
        raw,
        {
            "uv_sensor": SENSOR,
            "notify_device": "abc",
            "uv_limit": 3,
            "morning_time": "08:00:00",
            "trails": trails,
            "title": "UV",
        },
    )
    # An event with the same content instead of a phone.
    message = config["actions"][0]["message"]
    config["actions"] = [{"event": "notified", "event_data": {"message": message}}]
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()
    return async_capture_events(hass, "notified")


async def _stop(hass: HomeAssistant) -> None:
    """Turn the automation off, so that its daily timer does not outlive the test."""
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def _states(hass: HomeAssistant, *values: str) -> None:
    for value in values:
        hass.states.async_set(SENSOR, value)
        await hass.async_block_till_done()


async def test_blueprint_once_a_day(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(NOW)
    events = await _automation(hass, [])
    # First value after a start, and a return from unavailable: no notification.
    await _states(hass, "3", "unavailable", "4", "2")
    assert events == []

    await _states(hass, "3", "4", "2", "3")
    assert [e.data["message"] for e in events] == [
        "UV-indeksi 3. Lumi heijastaa säteilyä: ota aurinkolasit ja suojakerroin."
    ]

    freezer.move_to(NOW + timedelta(days=1))
    await _states(hass, "2", "3")
    assert len(events) == 2
    await _stop(hass)


async def test_blueprint_only_with_open_trail(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.latu", "off")
    events = await _automation(hass, ["binary_sensor.latu"])
    await _states(hass, "2", "3", "2")
    assert events == []
    hass.states.async_set("binary_sensor.latu", "on")
    await _states(hass, "3")
    assert len(events) == 1
    await _stop(hass)


@pytest.mark.parametrize("as_text", [False, True])
async def test_blueprint_morning(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, as_text: bool
) -> None:
    await hass.config.async_set_time_zone("Europe/Helsinki")
    freezer.move_to("2026-04-15T04:00:00+00:00")
    peak_time = datetime(2026, 4, 15, 10, 0, tzinfo=UTC)
    peak = {"peak_time": peak_time.isoformat() if as_text else peak_time}
    events = await _automation(hass, [])

    async def morning(day: int, state: str, attributes: dict) -> None:
        hass.states.async_set(SENSOR, state, attributes)
        freezer.move_to(datetime(2026, 4, day, 5, 0, tzinfo=UTC))  # 8:00 in Finland
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    await morning(15, "0", {"peak_today": 2, **peak})
    await morning(16, "unavailable", {})
    await morning(17, "0", {"peak_today": None, "peak_time": None})
    assert events == []

    await morning(18, "0", {"peak_today": 4, **peak})
    assert [e.data["message"] for e in events] == [
        "UV-indeksi nousee tänään arvoon 4 (klo 13.00). "
        "Lumi heijastaa säteilyä: ota aurinkolasit ja suojakerroin."
    ]
    # The rise on the same day is not notified again.
    await _states(hass, "3")
    assert len(events) == 1
    await _stop(hass)
