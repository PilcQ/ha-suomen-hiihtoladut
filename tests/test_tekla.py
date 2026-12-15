"""Tekla OGC WFS provider tests, using real (trimmed) Riihimäki data."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.providers import ProviderError, TrailStatus
from custom_components.hiihtoladut.providers.tekla_wfs import (
    SITES,
    TeklaWfsProvider,
    is_open,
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
    assert tykki.url == "https://kartta.riihimaki.fi/"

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
