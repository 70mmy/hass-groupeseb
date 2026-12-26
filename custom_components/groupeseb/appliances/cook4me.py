"""Cook4me multicooker profile.

Cook4me reports a generic shadow (connectivity/firmware, via the generic
descriptors) plus a cooking-status payload (``fe0.a``: status, mode, timers,
current program/recipe). The cooking sensors below are derived from that
payload. Field spellings are confirmed against a live capture; see
``docs/api.md``.
"""

from __future__ import annotations

from ..api.models import Appliance, CookingMode, CookingStatusValue
from .base import (
    ApplianceProfile,
    DeviceState,
    TefalBinarySensorDescription,
    TefalSensorDescription,
)
from .generic import GENERIC_BINARY_SENSORS, GENERIC_SENSORS

# Cook4me is the "PRO_COO" cooking domain. Also match obvious thing types.
COOK4ME_DOMAINS = {"PRO_COO"}


def COOK4ME_MATCH(appliance: Appliance) -> bool:
    if COOK4ME_DOMAINS.intersection(appliance.domains):
        return True
    tt = (appliance.thing_type or "").lower()
    return "cook4me" in tt or "cook_4_me" in tt


def _enum_value(v):
    return v.value if v is not None else None


COOK4ME_SENSORS = [
    TefalSensorDescription(
        key="cooking_status",
        name="Status",
        icon="mdi:pot-steam",
        options=[e.value for e in CookingStatusValue],
        value_fn=lambda s: _enum_value(s.cooking.status) if s.cooking else None,
    ),
    TefalSensorDescription(
        key="cooking_mode",
        name="Mode",
        icon="mdi:tune",
        options=[e.value for e in CookingMode],
        value_fn=lambda s: _enum_value(s.cooking.mode) if s.cooking else None,
    ),
    TefalSensorDescription(
        key="remaining_time",
        name="Remaining time",
        device_class="duration",
        native_unit_of_measurement="s",
        icon="mdi:timer-sand",
        value_fn=lambda s: s.cooking.remaining_time if s.cooking else None,
    ),
    TefalSensorDescription(
        key="elapsed_time",
        name="Elapsed time",
        device_class="duration",
        native_unit_of_measurement="s",
        icon="mdi:timer",
        value_fn=lambda s: s.cooking.elapsed_time if s.cooking else None,
    ),
    TefalSensorDescription(
        key="progress",
        name="Progress",
        native_unit_of_measurement="%",
        state_class="measurement",
        icon="mdi:progress-clock",
        value_fn=lambda s: s.cooking.progress if s.cooking else None,
    ),
    # Current step number, 1-based to match the app ("Pasul 3/10" -> 3).
    # The live cooking status carries only the index + step type; the total
    # step count and the step description text live in the recipe detail,
    # which this integration does not fetch.
    TefalSensorDescription(
        key="current_step",
        name="Current step",
        icon="mdi:format-list-numbered",
        value_fn=lambda s: (s.cooking.step_index + 1)
        if s.cooking and s.cooking.step_index is not None
        else None,
    ),
    TefalSensorDescription(
        key="step_type",
        name="Step type",
        icon="mdi:shape-outline",
        value_fn=lambda s: s.cooking.step_type if s.cooking else None,
    ),
    TefalSensorDescription(
        key="current_recipe",
        name="Current recipe",
        icon="mdi:chef-hat",
        value_fn=lambda s: s.cooking.recipe_title if s.cooking else None,
    ),
    # The two ids needed to re-send this recipe via the groupeseb.send_recipe action.
    TefalSensorDescription(
        key="recipe_id",
        name="Recipe ID",
        icon="mdi:identifier",
        entity_category="diagnostic",
        value_fn=lambda s: s.cooking.recipe_functional_id if s.cooking else None,
    ),
    TefalSensorDescription(
        key="variant_id",
        name="Variant ID",
        icon="mdi:identifier",
        entity_category="diagnostic",
        value_fn=lambda s: s.cooking.recipe_variant_id if s.cooking else None,
    ),
    TefalSensorDescription(
        key="current_program",
        name="Current program",
        icon="mdi:application-cog",
        value_fn=lambda s: (s.cooking.program_name or s.cooking.program_key)
        if s.cooking
        else None,
    ),
]

COOK4ME_BINARY_SENSORS = [
    TefalBinarySensorDescription(
        key="cooking",
        name="Cooking",
        device_class="running",
        icon="mdi:pot-steam",
        value_fn=lambda s: (
            s.cooking.status
            in (
                CookingStatusValue.COOKING,
                CookingStatusValue.WARMING,
                CookingStatusValue.DEPRESSURIZATION,
            )
        )
        if s.cooking and s.cooking.status
        else None,
    ),
    TefalBinarySensorDescription(
        key="alert",
        name="Alert",
        device_class="problem",
        value_fn=lambda s: (
            s.cooking.status == CookingStatusValue.ALERT
            or bool(s.cooking.error)
        )
        if s.cooking
        else None,
    ),
]


def cook4me_profile() -> ApplianceProfile:
    return ApplianceProfile(
        key="cook4me",
        sensors=[*GENERIC_SENSORS, *COOK4ME_SENSORS],
        binary_sensors=[*GENERIC_BINARY_SENSORS, *COOK4ME_BINARY_SENSORS],
        has_cooking_status=True,
    )
