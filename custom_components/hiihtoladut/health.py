"""Tell the user when a trail source stops working or changes its data.

The sources are partly unofficial and can change in the middle of the season.
A short outage is normal and raises nothing. A problem that lasts becomes a
repair issue, which disappears by itself when the source works again.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

#: A problem is reported after it has lasted this long ...
REPORT_AFTER = timedelta(hours=3)
#: ... and has been seen in this many updates in a row (for long intervals).
REPORT_AFTER_UPDATES = 3

UNREACHABLE = "source_unreachable"
CHANGED = "source_changed"
TRAILS_MISSING = "trails_missing"

REPOSITORY = "https://github.com/PilcQ/ha-suomen-hiihtoladut"
LEARN_MORE = {
    UNREACHABLE: f"{REPOSITORY}#troubleshooting",
    CHANGED: f"{REPOSITORY}/issues",
    TRAILS_MISSING: f"{REPOSITORY}#troubleshooting",
}


@dataclass
class Streak:
    """The same problem in consecutive updates."""

    since: datetime | None = None
    updates: int = 0

    def add(self) -> bool:
        """Count one more update; return whether it is time to report."""
        now = dt_util.utcnow()
        self.since = self.since or now
        self.updates += 1
        return self.updates >= REPORT_AFTER_UPDATES and now - self.since >= REPORT_AFTER

    def reset(self) -> None:
        """Forget the problem."""
        self.since = None
        self.updates = 0


@dataclass
class SourceHealth:
    """What is known about the source of one config entry."""

    problem: str | None = None
    error: str | None = None
    last_success: datetime | None = None
    source: Streak = field(default_factory=Streak)
    missing: Streak = field(default_factory=Streak)

    @callback
    def async_source_problem(
        self, hass: HomeAssistant, entry: ConfigEntry, source: str, problem: str, error: str
    ) -> None:
        """Record an update in which the source failed or was not understood."""
        self.problem, self.error = problem, error
        if self.source.add():
            _create_issue(hass, entry, "source", problem, source=source, error=error)

    @callback
    def async_source_ok(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Record an update in which everything was understood."""
        self.problem = self.error = None
        self.source.reset()
        ir.async_delete_issue(hass, DOMAIN, f"source_{entry.entry_id}")

    @callback
    def async_check_trails(
        self, hass: HomeAssistant, entry: ConfigEntry, source: str, missing: Iterable[str]
    ) -> None:
        """Record which followed trails the source no longer has."""
        if not (missing := list(missing)):
            self.missing.reset()
            ir.async_delete_issue(hass, DOMAIN, f"{TRAILS_MISSING}_{entry.entry_id}")
        elif self.missing.add():
            names = ", ".join(sorted(_trail_name(hass, entry, trail) for trail in missing))
            _create_issue(hass, entry, TRAILS_MISSING, TRAILS_MISSING, source=source, trails=names)


# Kept outside the coordinator: Home Assistant makes a new coordinator for every
# retry of a failed setup, and the outage must still count as one.
DATA_HEALTH: HassKey[dict[str, SourceHealth]] = HassKey(DOMAIN)


@callback
def async_get_health(hass: HomeAssistant, entry: ConfigEntry) -> SourceHealth:
    """Return the health record of an entry."""
    return hass.data.setdefault(DATA_HEALTH, {}).setdefault(entry.entry_id, SourceHealth())


@callback
def async_clear_health(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Forget the entry and remove its repair issues."""
    hass.data.get(DATA_HEALTH, {}).pop(entry.entry_id, None)
    for kind in ("source", TRAILS_MISSING):
        ir.async_delete_issue(hass, DOMAIN, f"{kind}_{entry.entry_id}")


def _trail_name(hass: HomeAssistant, entry: ConfigEntry, trail_id: str) -> str:
    """Name of a trail the source has dropped: its device still remembers it."""
    device = dr.async_get(hass).async_get_device(
        identifiers={(DOMAIN, f"{entry.unique_id}_{trail_id}")}
    )
    return (device.name_by_user or device.name if device else None) or trail_id


def _create_issue(
    hass: HomeAssistant, entry: ConfigEntry, kind: str, translation_key: str, **placeholders: str
) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{kind}_{entry.entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=translation_key,
        translation_placeholders={"area": entry.title, **placeholders},
        learn_more_url=LEARN_MORE[translation_key],
    )
