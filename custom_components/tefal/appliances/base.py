"""Appliance profile framework.

An :class:`ApplianceProfile` declares, per appliance kind, which Home Assistant
entities to create and how to compute each one's value from the device's live
state (:class:`DeviceState`). ``sensor.py`` / ``binary_sensor.py`` build entities
purely from these descriptors, so adding a new appliance means adding a profile
— no new platform code.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..api.models import Appliance, CookingStatus, ShadowDocument


@dataclass(slots=True)
class DeviceState:
    """Everything known about one appliance at a moment in time.

    ``shadow`` is the AWS IoT device shadow (always present once connected).
    ``cooking`` is the cooking-status payload for cooking appliances, or
    ``None`` for appliances that do not report one.
    """

    appliance: Appliance
    shadow: ShadowDocument | None = None
    cooking: CookingStatus | None = None
    alert: dict[str, Any] | None = None

    @property
    def available(self) -> bool:
        return self.shadow is not None


# A value function reads DeviceState and returns the entity's native value.
ValueFn = Callable[[DeviceState], Any]
AvailableFn = Callable[[DeviceState], bool]


@dataclass(frozen=True, kw_only=True)
class TefalSensorDescription:
    key: str
    name: str
    value_fn: ValueFn
    device_class: str | None = None
    state_class: str | None = None
    native_unit_of_measurement: str | None = None
    icon: str | None = None
    entity_category: str | None = None
    options: list[str] | None = None
    available_fn: AvailableFn | None = None


@dataclass(frozen=True, kw_only=True)
class TefalBinarySensorDescription:
    key: str
    name: str
    value_fn: Callable[[DeviceState], bool | None]
    device_class: str | None = None
    icon: str | None = None
    entity_category: str | None = None
    available_fn: AvailableFn | None = None


@dataclass(slots=True)
class ApplianceProfile:
    """Declares the entities for a family of appliances."""

    key: str
    sensors: list[TefalSensorDescription] = field(default_factory=list)
    binary_sensors: list[TefalBinarySensorDescription] = field(default_factory=list)
    # Does this appliance report a cooking-status payload (separate topic)?
    has_cooking_status: bool = False

    def matches(self, appliance: Appliance) -> bool:  # overridden by registry
        return False
