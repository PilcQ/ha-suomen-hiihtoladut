"""Shared fixtures: a fake provider so the core can be tested without network."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from typing import ClassVar

import pytest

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
    trails: ClassVar[list[Trail]] = []

    async def async_get_areas(self) -> list[Area]:
        if FakeProvider.fail:
            raise ProviderError("boom")
        return [Area("riihimaki", "Riihimäki"), Area("tampere", "Tampere")]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        if FakeProvider.fail:
            raise ProviderError("boom")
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
        ),
        Trail(id="t2", name="Hirvijärvi 10 km", status=TrailStatus.CLOSED),
    ]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading custom integrations in every test."""


@pytest.fixture(autouse=True)
def fake_provider() -> Generator[type[FakeProvider]]:
    """Register only the fake provider for the duration of a test."""
    saved = dict(providers.PROVIDERS)
    providers.PROVIDERS.clear()
    providers.PROVIDERS[FakeProvider.key] = FakeProvider
    FakeProvider.fail = False
    FakeProvider.trails = make_trails()
    yield FakeProvider
    providers.PROVIDERS.clear()
    providers.PROVIDERS.update(saved)
