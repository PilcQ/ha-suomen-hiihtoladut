"""Last successful responses of an area, kept on disk.

Everything shown comes from here first, so a slow or broken source never delays
Home Assistant's start and never hides what was already known.
"""

from __future__ import annotations

from collections.abc import Callable
import dataclasses
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
_DATETIME = "__datetime__"


def encode(value: Any) -> Any:
    """Turn dataclasses and times into plain JSON values."""
    if dataclasses.is_dataclass(value):
        return {f.name: encode(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, datetime):
        return {_DATETIME: value.isoformat()}
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [encode(v) for v in value]
    return value


def decode(value: Any) -> Any:
    """Bring the times back; the caller rebuilds its own dataclasses."""
    if isinstance(value, dict):
        if value.keys() == {_DATETIME}:
            return datetime.fromisoformat(value[_DATETIME])
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


class AreaStore:
    """What was last fetched for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Point the store at the entry's own file."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._area = entry.unique_id
        self._data: dict[str, Any] = {}

    async def async_load(self) -> None:
        """Read the file. Data of another area, from before a reconfigure, is ignored."""
        data = await self._store.async_load()
        if isinstance(data, dict) and data.get("area") == self._area:
            self._data = data

    def get[T](self, key: str, build: Callable[[Any], T]) -> T | None:
        """Return a saved response, or None when there is none that can be read."""
        if (saved := self._data.get(key)) is None:
            return None
        try:
            return build(decode(saved))
        except (AttributeError, LookupError, TypeError, ValueError) as err:
            # E.g. saved by another version of the integration.
            _LOGGER.debug("Ignoring saved %s: %r", key, err)
            return None

    async def async_set(self, key: str, value: Any) -> None:
        """Save a successful response."""
        self._data = {**self._data, "area": self._area, key: encode(value)}
        await self._store.async_save(self._data)

    async def async_remove(self) -> None:
        """Delete the file."""
        await self._store.async_remove()
