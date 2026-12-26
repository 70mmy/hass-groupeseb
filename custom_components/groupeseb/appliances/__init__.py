"""Appliance profile registry.

``get_profile(appliance)`` returns the most specific profile whose matcher
accepts the appliance, falling back to the generic profile. Register a new
appliance by adding an ``(matcher, factory)`` entry to ``_PROFILES``.
"""

from __future__ import annotations

from collections.abc import Callable

from ..api.models import Appliance
from .base import ApplianceProfile, DeviceState
from .generic import generic_profile

# Matchers are tried in order; first match wins. Each entry is
# (matcher(appliance) -> bool, factory() -> ApplianceProfile).
_PROFILES: list[tuple[Callable[[Appliance], bool], Callable[[], ApplianceProfile]]] = []


def register(
    matcher: Callable[[Appliance], bool],
    factory: Callable[[], ApplianceProfile],
) -> None:
    _PROFILES.append((matcher, factory))


def get_profile(appliance: Appliance) -> ApplianceProfile:
    for matcher, factory in _PROFILES:
        if matcher(appliance):
            return factory()
    return generic_profile()


# --- Register known appliance profiles ------------------------------------
# Cook4me (domain PRO_COO). Field mappings confirmed against a live capture.
from .cook4me import COOK4ME_MATCH, cook4me_profile  # noqa: E402

register(COOK4ME_MATCH, cook4me_profile)

__all__ = ["ApplianceProfile", "DeviceState", "get_profile", "register"]
