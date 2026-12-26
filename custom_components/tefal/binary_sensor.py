"""Binary sensor platform — built from appliance profile descriptors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .appliances.base import TefalBinarySensorDescription
from .const import DOMAIN
from .coordinator import TefalDataUpdateCoordinator
from .entity import TefalEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TefalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[TefalBinarySensor] = []
    for asset_id in coordinator.appliances:
        profile = coordinator.profile_for(asset_id)
        if profile is None:
            continue
        for description in profile.binary_sensors:
            entities.append(TefalBinarySensor(coordinator, asset_id, description))
    async_add_entities(entities)


class TefalBinarySensor(TefalEntity, BinarySensorEntity):
    def __init__(
        self,
        coordinator: TefalDataUpdateCoordinator,
        asset_id: str,
        description: TefalBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, asset_id, description.key)
        self._desc = description
        self._attr_name = description.name
        self._attr_device_class = description.device_class
        self._attr_icon = description.icon
        self._attr_entity_category = (
            EntityCategory(description.entity_category)
            if description.entity_category
            else None
        )

    @property
    def is_on(self) -> bool | None:
        state = self._state
        if state is None:
            return None
        return self._desc.value_fn(state)

    @property
    def available(self) -> bool:
        if self._desc.available_fn and self._state is not None:
            return super().available and self._desc.available_fn(self._state)
        return super().available
