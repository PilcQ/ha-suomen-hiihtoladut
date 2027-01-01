"""Snow depth (FMI) tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.snow import (
    FMI_WFS_URL,
    SnowDepthCoordinator,
    SnowDepthError,
    async_fetch_place,
    nearest_snow_station,
    parse_snow_depth,
)
from custom_components.hiihtoladut.store import AreaStore

FIXTURES = Path(__file__).parent / "fixtures"
SNOW_XML = (FIXTURES / "fmi_snow.xml").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def at_observation_time(freezer: FrozenDateTimeFactory) -> None:
    """Old observations are ignored, so run at the time of the fixture."""
    freezer.move_to("2026-12-15T08:00:00+00:00")


def test_parse_latest_valid() -> None:
    snow = parse_snow_depth(SNOW_XML)
    assert snow is not None
    # 07:00 is NaN, so 06:00 is the newest real value.
    assert snow.depth_cm == 6.0
    assert snow.observed == datetime(2026, 12, 15, 6, tzinfo=UTC)
    assert snow.latitude == pytest.approx(62.89256)


def test_parse_no_snow_and_empty() -> None:
    no_cover = SNOW_XML.replace("<BsWfs:ParameterValue>6.0", "<BsWfs:ParameterValue>-1.0")
    assert parse_snow_depth(no_cover).depth_cm == 0.0
    empty = '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0"/>'
    assert parse_snow_depth(empty) is None


async def test_fetch(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(FMI_WFS_URL, text=SNOW_XML)
    snow, _ = await async_fetch_place(async_get_clientsession(hass), "kuopio")
    assert snow.depth_cm == 6.0
    assert aioclient_mock.mock_calls[0][1].query["place"] == "kuopio"


async def test_fetch_ignores_old_depth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-16T08:00:00+00:00")
    aioclient_mock.get(FMI_WFS_URL, text=SNOW_XML)
    assert (await async_fetch_place(async_get_clientsession(hass), "kuopio"))[0] is None


async def test_fetch_unknown_place(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(
        FMI_WFS_URL,
        status=400,
        text=(FIXTURES / "fmi_no_location.xml").read_text(encoding="utf-8"),
    )
    assert await async_fetch_place(async_get_clientsession(hass), "nowhere") == (None, None)


@pytest.mark.parametrize(("status", "text"), [(500, "oops"), (200, "<not xml")])
async def test_fetch_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, text: str
) -> None:
    aioclient_mock.get(FMI_WFS_URL, status=status, text=text)
    with pytest.raises(SnowDepthError):
        await async_fetch_place(async_get_clientsession(hass), "kuopio")


async def test_snow_sensor(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(FMI_WFS_URL, text=SNOW_XML)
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

    state = hass.states.get("sensor.riihimaki_snow_depth")
    assert state.state == "6.0"
    # Trail sensors point the card to the area's weather and snow depth.
    trail = hass.states.get("sensor.peltosaari_5_km_status")
    assert trail.attributes["area_snow_entity"] == "sensor.riihimaki_snow_depth"
    assert trail.attributes["area_weather_entity"] == "weather.riihimaki"
    assert state.attributes["unit_of_measurement"] == "cm"
    assert state.attributes["observed"] == datetime(2026, 12, 15, 6, tzinfo=UTC)


async def test_snow_failure_does_not_block_trails(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(FMI_WFS_URL, status=503)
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
    assert hass.states.get("sensor.peltosaari_5_km_status").state == "groomed"
    assert hass.states.get("sensor.riihimaki_snow_depth").state == "unavailable"


def test_fmi_places() -> None:
    from custom_components.hiihtoladut import fmi_places

    assert fmi_places("Hyvinkää", "hyvinkaa") == ["Hyvinkää", "hyvinkaa"]
    assert fmi_places("Sotkamo Vuokatti", "sotkamo") == ["Sotkamo Vuokatti", "sotkamo", "Sotkamo"]
    assert fmi_places("Hyrynsalmi-Puolanka", "hyrynspuolanka") == [
        "Hyrynsalmi-Puolanka",
        "hyrynspuolanka",
        "Hyrynsalmi",
    ]
    assert fmi_places(None, "espoo") == ["espoo"]


async def test_place_fallback(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    from custom_components.hiihtoladut.snow import SnowDepthCoordinator

    no_location = (FIXTURES / "fmi_no_location.xml").read_text(encoding="utf-8")
    aioclient_mock.get(
        FMI_WFS_URL, params={"place": "Sotkamo Vuokatti"}, status=400, text=no_location
    )
    aioclient_mock.get(FMI_WFS_URL, params={"place": "sotkamo"}, text=SNOW_XML)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    coordinator = SnowDepthCoordinator(
        hass,
        entry,
        async_get_clientsession(hass),
        ["Sotkamo Vuokatti", "sotkamo"],
        AreaStore(hass, entry),
    )
    await coordinator.async_refresh()
    assert coordinator.data.depth_cm == 6.0
    assert coordinator.place == "sotkamo"


def observations(*stations: tuple[float, float, str]) -> str:
    """A response with one snow depth per station, at the fixture's time."""
    members = "".join(
        f"<wfs:member><BsWfs:BsWfsElement><BsWfs:Location><gml:Point><gml:pos>{lat} {lon} "
        "</gml:pos></gml:Point></BsWfs:Location><BsWfs:Time>2026-12-15T07:00:00Z</BsWfs:Time>"
        "<BsWfs:ParameterName>snow_aws</BsWfs:ParameterName>"
        f"<BsWfs:ParameterValue>{value}</BsWfs:ParameterValue></BsWfs:BsWfsElement></wfs:member>"
        for lat, lon, value in stations
    )
    return (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:BsWfs="http://xml.fmi.fi/schema/wfs/2.0" '
        f'xmlns:gml="http://www.opengis.net/gml/3.2">{members}</wfs:FeatureCollection>'
    )


KAJAANI = (64.2829, 27.67114)
VUOKATTI = (64.11197, 28.33639)


def test_nearest_snow_station() -> None:
    xml = observations(
        (*KAJAANI, "NaN"), (63.3, 28.6, "13.0"), (*VUOKATTI, "12.0"), (63.9, 25.7, "17.0")
    )
    assert nearest_snow_station(xml, KAJAANI) == VUOKATTI
    # Too far away to say anything about the place.
    assert nearest_snow_station(observations((63.3, 28.6, "13.0")), KAJAANI) is None
    assert nearest_snow_station(observations((*KAJAANI, "NaN")), KAJAANI) is None


async def test_nearby_station_stands_in(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The place's station has no snow depth, so the nearest one that has is used."""
    responses = {
        "place": observations((*KAJAANI, "NaN")),
        "search": observations((*KAJAANI, "NaN"), (*VUOKATTI, "12.0")),
        "station": observations((*VUOKATTI, "12.0")),
    }
    asked = []

    async def answer(method, url, data):
        if "place" in url.query:
            kind = "place"
        elif url.query["parameters"] == "snow_aws":
            kind = "search"
        else:
            kind = "station"
        asked.append(kind)
        return AiohttpClientMockResponse(method, url, text=responses[kind])

    aioclient_mock.get(FMI_WFS_URL, side_effect=answer)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    coordinator = SnowDepthCoordinator(
        hass, entry, async_get_clientsession(hass), ["Kajaani"], AreaStore(hass, entry)
    )
    await coordinator.async_refresh()
    assert coordinator.data.depth_cm == 12.0
    assert (coordinator.data.latitude, coordinator.data.longitude) == VUOKATTI
    assert asked == ["place", "search", "station"]

    # The next time the station is not searched for again.
    asked.clear()
    await coordinator.async_refresh()
    assert asked == ["place", "station"]

    # The place's own station is used again as soon as it measures snow.
    responses["place"] = observations((*KAJAANI, "7.0"))
    await coordinator.async_refresh()
    assert coordinator.data.depth_cm == 7.0
