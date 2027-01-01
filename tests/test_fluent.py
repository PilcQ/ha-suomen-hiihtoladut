"""Fluent Outdoors provider tests, using real (trimmed) responses."""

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

from custom_components.hiihtoladut.providers import ProviderDataError, ProviderError, TrailStatus
from custom_components.hiihtoladut.providers.fluent import (
    DOMAIN_LIST_URL,
    FluentProvider,
    geometry_length_km,
    parse_venue,
)

FIXTURES = Path(__file__).parent / "fixtures"
KUOPIO = "https://kuopio.fluentprogress.fi/outdoors/api"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _mock_kuopio(aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, json=_load("fluent_domains.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue-type/list", json=_load("fluent_types.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue-status/list", json=_load("fluent_statuses.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue/list", json=_load("fluent_venues.json"))


async def test_areas(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, json=_load("fluent_domains.json"))
    provider = FluentProvider(async_get_clientsession(hass))
    areas = await provider.async_get_areas()
    assert [(a.id, a.name) for a in areas] == [
        ("forssa", "Forssa"),
        ("helsinki", "Helsinki"),
        ("kuopio", "Kuopio"),
        ("sotkamo", "Sotkamo Vuokatti"),
    ]


@freeze_time("2026-12-15T09:00:00+02:00")
async def test_trails(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    trails = {t.id: t for t in await provider.async_get_trails("kuopio")}

    # The parking place is not a ski track.
    assert len(trails) == 4

    puijo = trails["83f5ca7f-bc8b-4d78-8cb9-2b46d971ef15"]
    assert puijo.status is TrailStatus.GROOMED
    assert puijo.last_groomed == datetime.fromisoformat("2026-12-15T04:20:06.378+00:00")
    assert puijo.extra["maintenance_source"] == "gps"
    assert puijo.notes.startswith("Ensilumenlatu on avattu")
    assert puijo.url == (
        "https://kuopio.fluentprogress.fi/outdoors/?venue=83f5ca7f-bc8b-4d78-8cb9-2b46d971ef15"
    )
    # Geometry is trimmed in the fixture, so only part of the trail is measured.
    assert puijo.length_km == pytest.approx(0.26, abs=0.01)

    antikkala = trails["bbe2880d-63da-4849-af64-8927a7d6f912"]
    assert antikkala.status is TrailStatus.CLOSED
    assert antikkala.last_groomed == datetime.fromisoformat("2026-12-04T12:01:37.047+00:00")

    sammakko = trails["8e068c2a-3c69-4546-b867-f25b71f1ffe7"]
    assert sammakko.status is TrailStatus.UNKNOWN
    assert sammakko.condition == "Tuntematon tila"
    assert sammakko.extra["maintenance_source"] == "manual"

    assert trails["ce6948c6-7361-44a3-96e3-7656775a8539"].status is TrailStatus.CLOSED


async def test_unknown_domain(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, json=_load("fluent_domains.json"))
    provider = FluentProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderError):
        await provider.async_get_trails("tampere")


async def test_no_ski_type(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, json=_load("fluent_domains.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue-type/list", json=[])
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    assert await provider.async_get_trails("kuopio") == []


async def test_malformed_and_hidden(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    ski = "817cafea-e39e-4ba2-ad6f-fb152dad0800"
    aioclient_mock.get(DOMAIN_LIST_URL, json=_load("fluent_domains.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue-type/list", json=_load("fluent_types.json"))
    aioclient_mock.get(f"{KUOPIO}/public/venue-status/list", json=[])
    aioclient_mock.get(
        f"{KUOPIO}/public/venue/list",
        json={
            "features": [
                {"properties": {"typeId": ski}},
                {"properties": {"typeId": ski, "id": "x", "isPublic": False}},
                {"properties": {"typeId": ski, "id": "ok", "name": "Ok"}, "geometry": None},
            ]
        },
    )
    provider = FluentProvider(async_get_clientsession(hass))
    trails = await provider.async_get_trails("kuopio")
    assert [t.id for t in trails] == ["ok"]
    assert trails[0].status is TrailStatus.UNKNOWN
    assert trails[0].length_km is None


async def test_http_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, status=500)
    provider = FluentProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderError):
        await provider.async_get_areas()


def test_geometry_length() -> None:
    # One degree of latitude is about 111.2 km.
    line = {"type": "LineString", "coordinates": [[25.0, 60.0], [25.0, 61.0]]}
    assert geometry_length_km(line) == pytest.approx(111.2, abs=0.1)
    assert geometry_length_km({"type": "Point", "coordinates": [25.0, 60.0]}) is None


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("venue-type/list", {"error": "gone"}),
        ("venue-status/list", {"error": "gone"}),
        ("venue/list", []),
        ("venue/list", {"items": []}),
        ("venue/list", {"features": [{"properties": {"typeId": "SKI"}}]}),
    ],
)
async def test_changed_format(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, path: str, payload
) -> None:
    ski = "817cafea-e39e-4ba2-ad6f-fb152dad0800"
    payload = json.loads(json.dumps(payload).replace("SKI", ski))
    aioclient_mock.get(f"{KUOPIO}/public/{path}", json=payload)  # the first match wins
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderDataError):
        await provider.async_get_trails("kuopio")


async def test_web_page_instead_of_json(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(DOMAIN_LIST_URL, text="<html>Moved</html>")
    provider = FluentProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderDataError):
        await provider.async_get_areas()


async def test_new_status_values_reported(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    venues = _load("fluent_venues.json")
    for feature in venues["features"]:
        feature["properties"]["status"] = "Auki"
    aioclient_mock.get(f"{KUOPIO}/public/venue/list", json=venues)
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    assert len(await provider.async_get_trails("kuopio")) == 4
    assert "Auki" in provider.data_problem


async def test_known_status_values_not_reported(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    await provider.async_get_trails("kuopio")
    assert provider.data_problem is None


async def test_moved_service_found_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The domain list is read again at once when the known address fails."""
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    await provider.async_get_trails("kuopio")

    aioclient_mock.clear_requests()
    for path in ("venue-type/list", "venue-status/list", "venue/list"):
        aioclient_mock.get(f"{KUOPIO}/public/{path}", status=404)
    new = "https://new.example.com/api"
    domains = json.loads(json.dumps(_load("fluent_domains.json")).replace(KUOPIO, new))
    aioclient_mock.get(DOMAIN_LIST_URL, json=domains)
    for path, name in (
        ("venue-type/list", "types"),
        ("venue-status/list", "statuses"),
        ("venue/list", "venues"),
    ):
        aioclient_mock.get(f"{new}/public/{path}", json=_load(f"fluent_{name}.json"))
    assert len(await provider.async_get_trails("kuopio")) == 4
    assert provider.addresses["kuopio"] == new


async def test_responses_recorded_without_values(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Diagnostics show the structure of the data, never coordinates."""
    _mock_kuopio(aioclient_mock)
    provider = FluentProvider(async_get_clientsession(hass))
    await provider.async_get_trails("kuopio")
    record = provider.responses[f"{KUOPIO}/public/venue/list"]
    assert record["status"] == 200
    assert record["structure"]["features"][0] == 5
    assert "status" in record["structure"]["features"][1]["properties"]
    coordinates = _load("fluent_venues.json")["features"][0]["geometry"]["coordinates"]
    while isinstance(coordinates, list):
        coordinates = coordinates[0]
    assert str(coordinates) not in json.dumps(record)


@pytest.mark.parametrize(
    ("status", "is_open", "expected", "condition"),
    [
        ("Prepared", True, TrailStatus.OPEN, "Pohjustettu (ei latu-uraa)"),
        ("BadCondition", True, TrailStatus.OPEN, "Huonossa kunnossa"),
        ("Unknown", True, TrailStatus.UNKNOWN, None),
        ("BrandNew", True, TrailStatus.OPEN, None),
        ("BrandNew", False, TrailStatus.CLOSED, None),
        ("BrandNew", None, TrailStatus.UNKNOWN, None),
    ],
)
def test_status_values(status, is_open, expected, condition) -> None:
    statuses = {
        "1": {"identifier": "Prepared", "name": {"fi": "Pohjustettu (ei latu-uraa)"}},
        "2": {"identifier": "BadCondition", "name": {"fi": "Huonossa kunnossa"}},
    }
    feature = {"properties": {"id": "x", "status": status, "isOpen": is_open}}
    trail = parse_venue(feature, statuses, KUOPIO, dt_util.utcnow())
    assert trail.status is expected
    assert trail.condition == condition
    limited = {"Prepared": "prepared", "BadCondition": "poor"}
    assert trail.extra["limitation"] == limited.get(status)
