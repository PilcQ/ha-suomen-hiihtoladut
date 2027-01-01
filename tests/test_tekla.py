"""Tekla OGC WFS provider tests, using real (trimmed) Riihimäki data."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.providers import ProviderDataError, ProviderError, TrailStatus
from custom_components.hiihtoladut.providers.tekla_wfs import (
    SITES,
    TeklaSite,
    TeklaWfsProvider,
    is_open,
    map_link,
    trail_name,
)

FIXTURES = Path(__file__).parent / "fixtures"
URL = SITES["riihimaki"].wfs_url


async def test_areas(hass: HomeAssistant) -> None:
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    areas = await provider.async_get_areas()
    assert [(a.id, a.name) for a in areas] == [("riihimaki", "Riihimäki")]
    assert provider.default_scan_interval == timedelta(hours=1)


async def test_trails(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(URL, text=(FIXTURES / "tekla_ladut.xml").read_text(encoding="utf-8"))
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    trails = {t.id: t for t in await provider.async_get_trails("riihimaki")}

    # All features in one request, with the 100-feature default lifted.
    query = aioclient_mock.mock_calls[0][1].query
    assert query["TYPENAME"] == "GIS:Ladut"
    assert query["MAXFEATURES"] == "5000"

    # Unnamed connector segments are left out.
    assert set(trails) == {
        "riuttan_kuntorata_tykkilatu",
        "riuttan_kuntorata_valaistu_latu",
        "riuttan_ulkoilureitti_valaistu_yhdyslatu",
        "vahteriston_ulkoilureitti_valaistu_latu",
        "varuskunnan_kuntorata_latu",
        "varuskunnan_kuntorata_valaistu_latu",
    }

    tykki = trails["riuttan_kuntorata_tykkilatu"]
    assert tykki.name == "Riuttan kuntorata, tykkilatu"
    assert tykki.status is TrailStatus.OPEN
    assert tykki.lit is False
    assert tykki.open_km == tykki.length_km == 0.08
    assert tykki.extra == {"segments": 3, "segments_open": 3}
    # The map opens at the trail, with the trail layers on.
    url = urlsplit(tykki.url)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://kartta.riihimaki.fi/IMS/"
    query = parse_qs(url.query)
    assert query["layers"] == ["Opaskartta"]
    assert query["lon"] == ["Latujen kunnossapitotieto", "Kuntopolut/Hiihtoladut"]
    north, east = map(int, query["cp"][0].split(","))
    assert 6_734_800 < north < 6_735_050
    assert 25_483_350 < east < 25_483_600
    assert query["z"] == ["1"]

    # One segment in use out of four does not open the trail.
    varuskunta = trails["varuskunnan_kuntorata_valaistu_latu"]
    assert varuskunta.status is TrailStatus.CLOSED
    assert varuskunta.lit is True
    assert varuskunta.open_km == 0.05
    assert varuskunta.km_open == 0.05
    assert varuskunta.extra == {"segments": 4, "segments_open": 1}

    vahteristo = trails["vahteriston_ulkoilureitti_valaistu_latu"]
    assert vahteristo.status is TrailStatus.CLOSED
    assert vahteristo.open_km == 0.0


def test_map_link() -> None:
    site = SITES["riihimaki"]
    # A long trail is opened zoomed out, and a huge one at the widest level.
    assert map_link(site, [(0, 0), (2600, 1400)]).endswith("&cp=700,1300&z=4")
    assert map_link(site, [(0, 0), (90000, 0)]).endswith("&z=16")
    # Without coordinates the layers are still turned on.
    assert map_link(site, []).endswith("&lon=Kuntopolut%2FHiihtoladut")
    plain = TeklaSite(id="x", name="X", wfs_url="", typename="", map_url="https://example.com/")
    assert map_link(plain, [(0, 0)]) == "https://example.com/"


def test_open_rule() -> None:
    assert is_open(0.99, 0.99)
    assert not is_open(0.05, 5.6)  # Varuskunta: one stray segment
    assert is_open(2.5, 6.5)  # long trail partly open
    assert not is_open(0.0, 0.0)


def test_trail_name() -> None:
    assert trail_name("Vahteriston ulkoilureitti/latu", "t_Valaistu_latu") == (
        "Vahteriston ulkoilureitti, valaistu latu"
    )
    assert trail_name("Uusi latu", "t_Kilpa_latu") == "Uusi latu, kilpa latu"


async def test_errors(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderError):
        await provider.async_get_trails("nowhere")

    aioclient_mock.get(URL, status=500)
    with pytest.raises(ProviderError):
        await provider.async_get_trails("riihimaki")

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, text="<ServiceExceptionReport>Unknown type</ServiceExceptionReport>")
    with pytest.raises(ProviderError, match="Unknown type"):
        await provider.async_get_trails("riihimaki")

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, text="not xml")
    with pytest.raises(ProviderError, match="invalid XML"):
        await provider.async_get_trails("riihimaki")


async def test_changed_fields(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    xml = (FIXTURES / "tekla_ladut.xml").read_text(encoding="utf-8")
    aioclient_mock.get(URL, text=xml.replace("GIS:Nimi>", "GIS:Name>"))
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    with pytest.raises(ProviderDataError, match="Name"):
        await provider.async_get_trails("riihimaki")


async def test_new_state_values_are_not_closed(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A state we cannot read is unknown: never claim that the trail is closed."""
    xml = (FIXTURES / "tekla_ladut.xml").read_text(encoding="utf-8")
    aioclient_mock.get(URL, text=xml.replace("äytössä<", "uollossa<"))
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    trails = await provider.async_get_trails("riihimaki")
    assert {t.status for t in trails} == {TrailStatus.UNKNOWN}
    assert {t.km_open for t in trails} == {None}
    assert "uollossa" in provider.data_problem


async def test_known_states_not_reported(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(URL, text=(FIXTURES / "tekla_ladut.xml").read_text(encoding="utf-8"))
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    await provider.async_get_trails("riihimaki")
    assert provider.data_problem is None
    assert provider.responses[URL]["status"] == 200


async def test_charset_of_the_response(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    xml = (FIXTURES / "tekla_ladut.xml").read_text(encoding="utf-8")
    headers = {"Content-Type": 'text/xml; charset="ISO-8859-1"'}
    aioclient_mock.get(URL, content=xml.encode("latin-1"), headers=headers)
    provider = TeklaWfsProvider(async_get_clientsession(hass))
    assert len(await provider.async_get_trails("riihimaki")) == 6
    assert provider.data_problem is None
