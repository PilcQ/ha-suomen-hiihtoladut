"""Ulkoliikunta.fi provider tests, using real (trimmed) API responses."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from freezegun import freeze_time
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.providers import (
    ProviderDataError,
    ProviderError,
    SkiStyle,
    TrailStatus,
)
from custom_components.hiihtoladut.providers.ulkoliikunta import (
    API_URL,
    UlkoliikuntaProvider,
    parse_unit,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@freeze_time("2026-12-15T09:00:00+02:00")
async def test_trails(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API_URL}/unit/", json=_load("ulkoliikunta_units.json"))
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))

    trails = {t.id: t for t in await provider.async_get_trails("helsinki")}
    assert len(trails) == 5

    # Maintained 8:25 today -> groomed, lit, both styles.
    hakuninmaa = trails["79380"]
    assert hakuninmaa.status is TrailStatus.GROOMED
    assert hakuninmaa.condition == "Tyydyttävä"
    assert hakuninmaa.lit is True
    assert hakuninmaa.length_km == 2.0
    assert hakuninmaa.style is SkiStyle.BOTH
    assert hakuninmaa.last_groomed == datetime.fromisoformat("2026-12-15T08:25:15.632459+02:00")

    # Maintained yesterday afternoon: still inside the 24 h window.
    malmi = trails["78904"]
    assert malmi.status is TrailStatus.GROOMED
    assert malmi.notes == "Etelä ja pohjoispäässä uusi reitti."
    assert malmi.lit is None
    assert malmi.extra["description"] == "Lenttokenttää ympäröivä hiihtolatu."

    # Maintained three days ago: open, not freshly groomed.
    kivikko = trails["79322"]
    assert kivikko.status is TrailStatus.OPEN
    assert kivikko.condition == "Latu pohjattu (ei latu-uraa)"
    assert kivikko.style is SkiStyle.UNKNOWN

    assert trails["79320"].status is TrailStatus.CLOSED
    assert trails["81024"].status is TrailStatus.UNKNOWN
    assert trails["81024"].last_groomed is None

    params = aioclient_mock.mock_calls[0][1].query
    assert params["municipality"] == "helsinki"
    assert params["service"] == "191,318"


async def test_pagination(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    units = _load("ulkoliikunta_units.json")
    page2_url = f"{API_URL}/unit/?page=2"
    first = {**units, "results": units["results"][:2], "next": page2_url}
    second = {**units, "results": units["results"][2:], "next": None}
    aioclient_mock.get(page2_url, json=second)
    aioclient_mock.get(f"{API_URL}/unit/", json=first)
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    assert len(await provider.async_get_trails("helsinki")) == 5


async def test_malformed_unit_skipped(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        f"{API_URL}/unit/",
        json={"results": [{"name": {"fi": "no id"}}, {"id": 1, "name": {"fi": "Ok"}}]},
    )
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    trails = await provider.async_get_trails("espoo")
    assert [t.name for t in trails] == ["Ok"]


async def test_areas(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API_URL}/service/191/", json=_load("ulkoliikunta_service.json"))
    aioclient_mock.get(
        f"{API_URL}/service/318/",
        json={"unit_count": {"municipality": {"espoo": 3, "sipoo": 1}}},
    )
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    areas = await provider.async_get_areas()
    assert [a.id for a in areas] == [
        "espoo",
        "helsinki",
        "inkoo",
        "kirkkonummi",
        "sipoo",
        "tuusula",
        "vantaa",
        "vihti",
    ]
    assert areas[0].name == "Espoo"


async def test_http_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API_URL}/unit/", status=503)
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderError):
        await provider.async_get_trails("helsinki")


@pytest.mark.parametrize(
    "payload", [[], {"units": []}, {"results": [{"name": {"fi": "no id"}}]}, {"results": ["x"]}]
)
async def test_changed_format(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, payload
) -> None:
    aioclient_mock.get(f"{API_URL}/unit/", json=payload)
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderDataError):
        await provider.async_get_trails("helsinki")


async def test_new_condition_values_reported(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    units = _load("ulkoliikunta_units.json")
    for unit in units["results"]:
        for observation in unit.get("observations") or []:
            if observation["property"] == "ski_trail_condition":
                observation["value"] = "splendid"
    aioclient_mock.get(f"{API_URL}/unit/", json=units)
    provider = UlkoliikuntaProvider(async_get_clientsession(hass))
    assert len(await provider.async_get_trails("helsinki")) == 5
    assert "splendid" in provider.data_problem


def test_no_snow_is_closed() -> None:
    observation = {
        "property": "ski_trail_condition",
        "value": "snowless",
        "name": {"fi": "Lumenpuute"},
        "time": "2026-12-20T10:00:00+02:00",
    }
    trail = parse_unit({"id": 1, "observations": [observation]}, dt_util.utcnow())
    assert trail.status is TrailStatus.CLOSED
    assert trail.condition == "Lumenpuute"


@pytest.mark.parametrize(("value", "limitation"), [("groomed", "prepared"), ("good", None)])
def test_base_without_tracks_is_told(value: str, limitation: str | None) -> None:
    """The trail is open, but the card must not promise tracks."""
    now = dt_util.utcnow()
    observation = {"property": "ski_trail_condition", "value": value, "time": now.isoformat()}
    trail = parse_unit({"id": 1, "observations": [observation]}, now)
    assert trail.status is TrailStatus.OPEN
    assert trail.extra["limitation"] == limitation
