"""Shared fixtures: a fake provider so the core can be tested without network."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from datetime import UTC, datetime
import functools
import importlib
from typing import ClassVar

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.hiihtoladut import providers
from custom_components.hiihtoladut.providers import (
    Area,
    ProviderError,
    SkiStyle,
    Trail,
    TrailProvider,
    TrailStatus,
)

GROOMED_AT = datetime(2026, 12, 15, 5, 30, tzinfo=UTC)


class FakeProvider(TrailProvider):
    """In-memory provider used by the tests."""

    key = "fake"
    name = "Fake trails"
    fail = False
    error: ClassVar[Exception | None] = None
    problem: ClassVar[str | None] = None
    trails: ClassVar[list[Trail]] = []

    async def async_get_areas(self) -> list[Area]:
        if FakeProvider.fail:
            raise ProviderError("boom")
        return [Area("riihimaki", "Riihimäki"), Area("tampere", "Tampere")]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        if FakeProvider.fail:
            raise ProviderError("boom")
        if FakeProvider.error:
            raise FakeProvider.error
        self.data_problem = FakeProvider.problem
        return list(FakeProvider.trails)


def make_trails() -> list[Trail]:
    return [
        Trail(
            id="t1",
            name="Peltosaari 5 km",
            status=TrailStatus.GROOMED,
            last_groomed=GROOMED_AT,
            style=SkiStyle.BOTH,
            length_km=5.0,
            lit=True,
            notes="Latu ajettu aamulla",
            url="https://example.com/t1",
        ),
        Trail(id="t2", name="Hirvijärvi 10 km", status=TrailStatus.CLOSED),
    ]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading custom integrations in every test."""


@pytest.fixture(autouse=True)
def storage_in_memory(hass_storage: dict) -> dict:
    """Keep the saved responses in memory instead of on disk."""
    return hass_storage


@pytest.fixture(autouse=True)
def fake_provider() -> Generator[type[FakeProvider]]:
    """Register only the fake provider for the duration of a test."""
    saved = dict(providers.PROVIDERS)
    providers.PROVIDERS.clear()
    providers.PROVIDERS[FakeProvider.key] = FakeProvider
    FakeProvider.fail = False
    FakeProvider.error = None
    FakeProvider.problem = None
    FakeProvider.trails = make_trails()
    yield FakeProvider
    providers.PROVIDERS.clear()
    providers.PROVIDERS.update(saved)


# Slow parsing that must run in an executor thread, never in Home Assistant's event loop.
# Add every new parser here as "module used from.function".
PARSERS = [
    "custom_components.hiihtoladut.providers.tekla_wfs.parse_trails",
    "custom_components.hiihtoladut.snow.parse_snow_depth",
    "custom_components.hiihtoladut.fmi_weather.build_weather",
    "custom_components.hiihtoladut.uv.parse_uv",
    "custom_components.hiihtoladut.uv.parse_forecast",
    "custom_components.hiihtoladut.providers.base.describe",
    "custom_components.hiihtoladut.providers.fluent.parse_venues",
    "custom_components.hiihtoladut.providers.ulkoliikunta.parse_units",
]


def _only_outside_event_loop(func, name):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return func(*args, **kwargs)
        raise AssertionError(f"{name} ran in the event loop; use an executor job")

    return wrapper


@pytest.fixture(autouse=True)
def no_parsing_in_event_loop(monkeypatch):
    """Fail every test in which a parser blocks the event loop."""
    for name in PARSERS:
        module, _, attribute = name.rpartition(".")
        owner = importlib.import_module(module)
        guarded = _only_outside_event_loop(getattr(owner, attribute), name)
        monkeypatch.setattr(owner, attribute, guarded)


@pytest.fixture(autouse=True)
def no_response_decoding_in_event_loop(monkeypatch):
    """Fail every test that decodes a response with response.text() or response.json().

    Both run in the event loop: read the bytes and decode them in an executor job.
    """

    async def fail(*args, **kwargs):
        raise AssertionError("response decoded in the event loop; use response.read()")

    monkeypatch.setattr(AiohttpClientMockResponse, "text", fail)
    monkeypatch.setattr(AiohttpClientMockResponse, "json", fail)
