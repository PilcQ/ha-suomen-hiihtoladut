"""Constants for the Suomen hiihtoladut integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "hiihtoladut"

CONF_PROVIDER: Final = "provider"
CONF_AREA: Final = "area"
CONF_AREA_NAME: Final = "area_name"
#: Address of the area's own service, remembered over restarts.
CONF_ADDRESS: Final = "address"
CONF_TRAILS: Final = "trails"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Sources are polled gently: unofficial endpoints must not be hammered.
DEFAULT_SCAN_INTERVAL: Final = timedelta(minutes=30)
MIN_SCAN_INTERVAL_MINUTES: Final = 15
MAX_SCAN_INTERVAL_MINUTES: Final = 240

ATTRIBUTION: Final = "Data provided by the municipality's trail service"
