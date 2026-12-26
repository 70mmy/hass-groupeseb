"""Diagnostics: redacted account + raw shadow dump (helps add appliances)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_REFRESH_TOKEN, DOMAIN
from .coordinator import TefalDataUpdateCoordinator

TO_REDACT = {
    CONF_REFRESH_TOKEN,
    "access_token",
    "id_token",
    "serialNumber",
    "serial_number",
    "cmmf",
    "assetId",
    "functionalId",
    "email",
    "firstName",
    "lastName",
    "phone",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator: TefalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    appliances = []
    for asset_id, appliance in coordinator.appliances.items():
        state = coordinator.data.get(asset_id) if coordinator.data else None
        appliances.append(
            {
                "thing_type": appliance.thing_type,
                "model": appliance.model,
                "domains": appliance.domains,
                "profile": (
                    coordinator.profile_for(asset_id).key
                    if coordinator.profile_for(asset_id)
                    else None
                ),
                "shadow_reported": (
                    async_redact_data(state.shadow.reported.raw, TO_REDACT)
                    if state and state.shadow
                    else None
                ),
                "cooking": (
                    async_redact_data(state.cooking.raw, TO_REDACT)
                    if state and state.cooking
                    else None
                ),
            }
        )
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "appliance_count": len(coordinator.appliances),
        "appliances": appliances,
    }
