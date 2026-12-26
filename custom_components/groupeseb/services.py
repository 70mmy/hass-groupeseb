"""Services for the Groupe SEB integration (shadow desired-state commands)."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .const import DOMAIN

SERVICE_SEND_RECIPE = "send_recipe"
ATTR_DEVICE_ID = "device_id"
ATTR_RECIPE_ID = "recipe_id"
ATTR_VARIANT_ID = "variant_id"

SEND_RECIPE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Required(ATTR_RECIPE_ID): cv.string,
        vol.Required(ATTR_VARIANT_ID): cv.string,
    }
)


def _asset_for_device(hass: HomeAssistant, device_id: str) -> tuple:
    """Resolve a target device id to (coordinator, asset_id)."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(f"Unknown device {device_id}")
    asset_id = next(
        (ident[1] for ident in device.identifiers if ident[0] == DOMAIN), None
    )
    if asset_id is None:
        raise ServiceValidationError(f"Device {device_id} is not a Groupe SEB appliance")
    for coordinator in hass.data.get(DOMAIN, {}).values():
        if asset_id in coordinator.appliances:
            return coordinator, asset_id
    raise HomeAssistantError(f"No loaded Groupe SEB account owns device {device_id}")


def async_register_services(hass: HomeAssistant) -> None:
    """Register integration services once (idempotent)."""
    if hass.services.has_service(DOMAIN, SERVICE_SEND_RECIPE):
        return

    async def _handle_send_recipe(call: ServiceCall) -> None:
        recipe_id = call.data[ATTR_RECIPE_ID]
        variant_id = call.data[ATTR_VARIANT_ID]
        for device_id in call.data[ATTR_DEVICE_ID]:
            coordinator, asset_id = _asset_for_device(hass, device_id)
            await coordinator.async_send_recipe(asset_id, recipe_id, variant_id)

    hass.services.async_register(
        DOMAIN, SERVICE_SEND_RECIPE, _handle_send_recipe, schema=SEND_RECIPE_SCHEMA
    )


def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove integration services when the last entry unloads."""
    if hass.services.has_service(DOMAIN, SERVICE_SEND_RECIPE):
        hass.services.async_remove(DOMAIN, SERVICE_SEND_RECIPE)
