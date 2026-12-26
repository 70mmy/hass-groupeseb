"""Generic fallback profile.

Every paired appliance gets at least these entities, which is what makes an
unknown appliance type usable on day one. Built only from the generic shadow
fields (connectivity, firmware) that all SEB IoT appliances share — confirmed
against a real Cook4me shadow.
"""

from __future__ import annotations

import datetime as dt
import json

from .base import (
    ApplianceProfile,
    DeviceState,
    TefalBinarySensorDescription,
    TefalSensorDescription,
)

GENERIC_BINARY_SENSORS = [
    TefalBinarySensorDescription(
        key="connected",
        name="Connected",
        device_class="connectivity",
        value_fn=lambda s: s.shadow.reported.status.connected if s.shadow else None,
    ),
    TefalBinarySensorDescription(
        key="synchronizing",
        name="Synchronizing",
        value_fn=lambda s: s.shadow.reported.status.synchronizing if s.shadow else None,
        entity_category="diagnostic",
    ),
    TefalBinarySensorDescription(
        key="updating",
        name="Updating firmware",
        device_class="update",
        value_fn=lambda s: s.shadow.reported.status.updating if s.shadow else None,
        entity_category="diagnostic",
    ),
]

GENERIC_SENSORS = [
    TefalSensorDescription(
        key="last_connection",
        name="Last connection",
        device_class="timestamp",
        entity_category="diagnostic",
        value_fn=lambda s: _epoch_ms(
            s.shadow.reported.status.last_connection if s.shadow else None
        ),
    ),
    TefalSensorDescription(
        key="last_disconnection",
        name="Last disconnection",
        device_class="timestamp",
        entity_category="diagnostic",
        value_fn=lambda s: _epoch_ms(
            s.shadow.reported.status.last_disconnection if s.shadow else None
        ),
    ),
    TefalSensorDescription(
        key="firmware",
        name="Firmware",
        entity_category="diagnostic",
        icon="mdi:chip",
        value_fn=lambda s: s.shadow.reported.firmware_version if s.shadow else None,
    ),
    TefalSensorDescription(
        key="raw_state",
        name="Raw state",
        icon="mdi:code-json",
        entity_category="diagnostic",
        value_fn=lambda s: _raw_state(s),
    ),
]


def _epoch_ms(value) -> dt.datetime | None:
    """Convert an epoch-milliseconds integer to an aware datetime."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return dt.datetime.fromtimestamp(value / 1000.0, tz=dt.timezone.utc)


def _raw_state(state: DeviceState):
    """Compact JSON of the reported shadow; capped so HA accepts it (<255 chars)."""
    if not state.shadow:
        return None
    try:
        text = json.dumps(state.shadow.reported.raw, separators=(",", ":"))
    except (TypeError, ValueError):
        return None
    return text[:255]


def generic_profile() -> ApplianceProfile:
    return ApplianceProfile(
        key="generic",
        sensors=list(GENERIC_SENSORS),
        binary_sensors=list(GENERIC_BINARY_SENSORS),
        has_cooking_status=False,
    )
