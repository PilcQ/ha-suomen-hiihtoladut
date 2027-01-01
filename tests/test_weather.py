"""FMI weather tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from freezegun import freeze_time
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.weather import (
    DOMAIN as WEATHER_DOMAIN,
    SERVICE_GET_FORECASTS,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.fmi_weather import (
    FMI_WFS_URL,
    FmiWeatherError,
    async_fetch_weather,
    build_weather,
    symbol_to_condition,
)

FIXTURES = Path(__file__).parent / "fixtures"
OBS = (FIXTURES / "fmi_observations.xml").read_text(encoding="utf-8")
FC = (FIXTURES / "fmi_forecast.xml").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 15, 10, 5, tzinfo=UTC)


def test_build_weather() -> None:
    weather = build_weather(OBS, FC, NOW)
    assert weather.temperature == -9.1  # 10:00 observation is NaN
    assert weather.wind_speed == 1.4
    assert weather.humidity == 90.0
    assert weather.observed == datetime(2026, 12, 15, 9, 50, tzinfo=UTC)
    # Forecast starts from the current hour (09:00 is over an hour old).
    assert [h.time.hour for h in weather.forecast] == [10, 11, 12, 13]
    assert weather.condition == "cloudy"
    assert weather.forecast[2].condition == "snowy"
    assert weather.forecast[3].condition is None


def test_forecast_temperature_fallback() -> None:
    weather = build_weather(None, FC, NOW)
    assert weather.temperature == -8.79
    assert weather.observed is None


@pytest.mark.parametrize(
    ("symbol", "condition"),
    [
        (1, "sunny"),
        (2, "partlycloudy"),
        (33, "pouring"),
        (53, "snowy"),
        (82, "snowy-rainy"),
        (91, "fog"),
        (64, "lightning-rainy"),
        (99, None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_symbols(symbol: float | None, condition: str | None) -> None:
    assert symbol_to_condition(symbol) == condition


async def test_fetch(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(
        FMI_WFS_URL, params={"storedquery_id": "fmi::observations::weather::simple"}, text=OBS
    )
    aioclient_mock.get(FMI_WFS_URL, text=FC)
    with freeze_time(NOW):
        weather = await async_fetch_weather(async_get_clientsession(hass), "kuopio")
    assert weather.temperature is not None
    assert weather.forecast


async def test_fetch_unknown_place(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(FMI_WFS_URL, status=400, text="No locations found for the place")
    assert await async_fetch_weather(async_get_clientsession(hass), "nowhere") is None


@pytest.mark.parametrize(("status", "text"), [(500, "oops"), (200, "<broken")])
async def test_fetch_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, text: str
) -> None:
    aioclient_mock.get(FMI_WFS_URL, status=status, text=text)
    with pytest.raises(FmiWeatherError):
        await async_fetch_weather(async_get_clientsession(hass), "kuopio")


async def test_weather_entity(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(NOW)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1"]},
    )
    entry.add_to_hass(hass)
    weather = build_weather(OBS, FC.replace(">3.0<", ">1.0<"), NOW)
    with (
        patch(
            "custom_components.hiihtoladut.fmi_weather.async_fetch_weather",
            return_value=weather,
        ),
        patch("custom_components.hiihtoladut.weather.is_up", return_value=False),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    state = hass.states.get("weather.riihimaki")
    assert state.state == "clear-night"  # sunny symbol, sun is down
    assert state.attributes["temperature"] == -9.1
    assert state.attributes["humidity"] == 90.0
    assert "Ilmatieteen laitos" in state.attributes["attribution"]

    result = await hass.services.async_call(
        WEATHER_DOMAIN,
        SERVICE_GET_FORECASTS,
        {"entity_id": "weather.riihimaki", "type": "hourly"},
        blocking=True,
        return_response=True,
    )
    forecast = result["weather.riihimaki"]["forecast"]
    assert len(forecast) == 4
    assert forecast[0]["temperature"] == -8.8


async def test_weather_unavailable(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1"]},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.hiihtoladut.fmi_weather.async_fetch_weather",
        side_effect=FmiWeatherError("down"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("weather.riihimaki").state == "unavailable"
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"


def test_old_weather_is_read_from_the_forecast() -> None:
    """When fetches fail, the forecast for the hour replaces the old observation."""
    weather = build_weather(OBS, FC, NOW)
    assert weather.at(NOW).temperature == weather.temperature
    last = weather.forecast[-1]
    later = weather.at(last.time)
    assert later.forecast[-1] == last
    far = weather.at(last.time + timedelta(days=3))
    assert far.forecast == []
    assert (far.temperature, far.observed) == (weather.temperature, weather.observed)
