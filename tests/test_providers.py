"""Provider registry tests."""

from __future__ import annotations

import pytest

from custom_components.hiihtoladut import providers
from custom_components.hiihtoladut.providers import ProviderError, get_provider, register

from .conftest import FakeProvider


def test_register_and_get() -> None:
    providers.PROVIDERS.clear()

    @register
    class Registered(FakeProvider):
        key = "registered"

    assert isinstance(get_provider("registered", None), Registered)  # type: ignore[arg-type]


def test_unknown_provider() -> None:
    with pytest.raises(ProviderError):
        get_provider("nope", None)  # type: ignore[arg-type]
