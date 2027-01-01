"""Diagnostics for Suomen hiihtoladut.

The entry holds only public names (municipality and trails), no coordinates.
Responses of the source are described by their structure, never by their values.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_TRAILS
from .coordinator import HiihtoladutConfigEntry
from .health import async_get_health


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HiihtoladutConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for an area."""
    health = async_get_health(hass, entry)
    result: dict[str, Any] = {
        "entry": {"data": dict(entry.data), "options": dict(entry.options)},
        "state": entry.state.value,
        "source": {
            "problem": health.problem,
            "error": health.error,
            "failing_since": health.source.since.isoformat() if health.source.since else None,
            "failed_updates": health.source.updates,
            "last_success": health.last_success.isoformat() if health.last_success else None,
        },
    }
    # Not there when the source has been down since Home Assistant started.
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return result

    error = coordinator.last_exception
    followed = entry.options.get(CONF_TRAILS, [])
    return result | {
        "responses": coordinator.provider.responses,
        "last_update_success": coordinator.last_update_success,
        "data_fetched": coordinator.fetched.isoformat() if coordinator.fetched else None,
        "last_error": repr(error) if error else None,
        "update_interval": str(coordinator.update_interval),
        "trail_count": len(coordinator.data),
        "followed_missing": [t for t in followed if t not in coordinator.data],
        "trails": {
            trail_id: {
                "name": trail.name,
                "status": trail.status.value,
                "source_status": trail.extra.get("source_status"),
                "last_groomed": trail.last_groomed.isoformat() if trail.last_groomed else None,
                "length_km": trail.length_km,
                "open_km": trail.open_km,
            }
            for trail_id in followed
            if (trail := coordinator.trail(trail_id))
        },
        "snow_update_success": coordinator.snow.last_update_success if coordinator.snow else None,
        "weather_update_success": (
            coordinator.weather.last_update_success if coordinator.weather else None
        ),
        "uv_update_success": coordinator.uv.last_update_success if coordinator.uv else None,
        "uv_source": coordinator.uv.data.source if coordinator.uv and coordinator.uv.data else None,
    }
