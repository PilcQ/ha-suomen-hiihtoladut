"""An open status is doubted when only an old or undated claim supports it after a thaw."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hiihtoladut.const import CONF_AREA, CONF_PROVIDER, CONF_TRAILS, DOMAIN
from custom_components.hiihtoladut.coordinator import review
from custom_components.hiihtoladut.providers import Trail, TrailStatus
from custom_components.hiihtoladut.snow import FMI_WFS_URL, SnowDepth, parse_snow_depth

from .conftest import FakeProvider

NOW = datetime(2026, 12, 27, 16, tzinfo=UTC)
THAW = SnowDepth(0.0, NOW, mean_temperature=3.0)


def observations(depth: float, temperature: float, now: datetime = NOW, hours: int = 72) -> str:
    """Hourly snow depth and temperature in FMI's format."""
    rows = "".join(
        f"<BsWfs:BsWfsElement><BsWfs:Time>{now - timedelta(hours=h):%Y-%m-%dT%H:%M:%SZ}"
        f"</BsWfs:Time><BsWfs:ParameterName>{name}</BsWfs:ParameterName>"
        f"<BsWfs:ParameterValue>{value}</BsWfs:ParameterValue></BsWfs:BsWfsElement>"
        for h in range(hours)
        for name, value in (("snow_aws", depth), ("t2m", temperature))
    )
    return f'<r xmlns:BsWfs="http://xml.fmi.fi/schema/wfs/2.0">{rows}</r>'


def test_parse_thaw() -> None:
    snow = parse_snow_depth(observations(-1.0, 2.5))
    assert snow == SnowDepth(0.0, NOW, mean_temperature=2.5)
    assert snow.thawed(NOW)
    assert not snow.thawed(NOW + timedelta(hours=13))  # old measurements prove nothing
    assert not parse_snow_depth(observations(3.0, 2.5)).thawed(NOW)
    assert not parse_snow_depth(observations(-1.0, -2.5)).thawed(NOW)
    # Too few temperatures to know.
    assert parse_snow_depth(observations(-1.0, 2.5, hours=20)).mean_temperature is None


def test_undated_open_trail_is_doubted() -> None:
    """Riutta, December 2026: "in use" for two weeks, through ten days of rain."""
    trail = Trail("t", "Tykkilatu", TrailStatus.OPEN, open_km=0.99, extra={"segments": 62})
    reviewed = review(trail, THAW, NOW)
    assert reviewed.status is TrailStatus.UNKNOWN
    assert reviewed.is_open is None
    assert reviewed.km_open is None
    assert reviewed.extra == {"segments": 62, "source_status": "open"}
    assert trail.status is TrailStatus.OPEN  # the source's own data stays as it was


@pytest.mark.parametrize(("days", "expected"), [(2, TrailStatus.OPEN), (4, TrailStatus.UNKNOWN)])
@pytest.mark.parametrize("field", ["last_groomed", "condition_updated"])
def test_recent_confirmation_is_trusted(field: str, days: int, expected: TrailStatus) -> None:
    when = NOW - timedelta(days=days)
    trail = Trail("t", "Latu", TrailStatus.OPEN)
    if field == "last_groomed":
        trail.last_groomed = when
    else:
        trail.extra[field] = when
    assert review(trail, THAW, NOW).status is expected


@pytest.mark.parametrize(
    "snow",
    [
        None,
        SnowDepth(5.0, NOW, mean_temperature=3.0),
        SnowDepth(0.0, NOW, mean_temperature=-3.0),
        SnowDepth(0.0, NOW),
    ],
)
def test_no_doubt_without_thaw(snow: SnowDepth | None) -> None:
    trail = Trail("t", "Latu", TrailStatus.OPEN)
    assert review(trail, snow, NOW) is trail


def test_closed_stays_closed() -> None:
    trail = Trail("t", "Latu", TrailStatus.CLOSED)
    assert review(trail, THAW, NOW) is trail


async def test_entities_follow_the_thaw(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    FakeProvider.trails = [
        Trail("t1", "Tykkilatu", TrailStatus.OPEN, length_km=1.0),
        Trail("t2", "Kuntorata", TrailStatus.CLOSED, length_km=3.0),
    ]
    aioclient_mock.get(FMI_WFS_URL, text=observations(-1.0, 2.5))
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="fake_riihimaki",
        title="Riihimäki",
        data={CONF_PROVIDER: "fake", CONF_AREA: "riihimaki"},
        options={CONF_TRAILS: ["t1", "t2"]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    status = hass.states.get("sensor.tykkilatu_status")
    assert status.state == "unknown"
    assert status.attributes["source_status"] == "open"
    assert hass.states.get("binary_sensor.tykkilatu_in_use").state == "unknown"
    assert hass.states.get("sensor.tykkilatu_open_km").state == "unknown"
    assert hass.states.get("sensor.kuntorata_status").state == "closed"
    area = hass.states.get("sensor.riihimaki_trails_open_km")
    assert float(area.state) == 0.0
    assert area.attributes["trails_open"] == 0

    # Frost and new snow: the source's word counts again.
    later = NOW + timedelta(hours=1, minutes=1)
    aioclient_mock.clear_requests()
    aioclient_mock.get(FMI_WFS_URL, text=observations(12.0, -5.0, now=later))
    freezer.move_to(later)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    status = hass.states.get("sensor.tykkilatu_status")
    assert status.state == "open"
    assert "source_status" not in status.attributes
    assert float(hass.states.get("sensor.riihimaki_trails_open_km").state) == 1.0
