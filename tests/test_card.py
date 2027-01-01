"""Dashboard card registration tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant

from custom_components.hiihtoladut import CARD_PATH, CARD_URL, async_setup


def test_card_file_ships() -> None:
    js = CARD_PATH.read_text(encoding="utf-8")
    assert 'customElements.define("hiihtoladut-card"' in js


def test_card_finds_trails_in_any_language() -> None:
    """Entity ids are translated (_status, _tila), so the card must not look at them."""
    js = CARD_PATH.read_text(encoding="utf-8")
    assert 'endsWith("_status")' not in js


async def test_card_registered(hass: HomeAssistant) -> None:
    http = MagicMock()
    http.async_register_static_paths = AsyncMock()
    hass.config.components.add("frontend")
    with (
        patch.object(hass, "http", http),
        patch("custom_components.hiihtoladut.add_extra_js_url") as add_js,
    ):
        assert await async_setup(hass, {})
    paths = http.async_register_static_paths.call_args.args[0]
    assert paths[0].url_path == CARD_URL
    assert paths[0].path == str(CARD_PATH)
    add_js.assert_called_once()
    assert add_js.call_args.args[1].startswith(f"{CARD_URL}?v=")


async def test_no_http(hass: HomeAssistant) -> None:
    with patch.object(hass, "http", None):
        assert await async_setup(hass, {})
