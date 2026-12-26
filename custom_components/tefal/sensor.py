"""Sensor platform — built entirely from appliance profile descriptors."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .appliances.base import TefalSensorDescription
from .const import DOMAIN
from .coordinator import TefalDataUpdateCoordinator
from .entity import TefalEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TefalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[TefalSensor] = []
    for asset_id, appliance in coordinator.appliances.items():
        profile = coordinator.profile_for(asset_id)
        if profile is None:
            continue
        for description in profile.sensors:
            entities.append(TefalSensor(coordinator, asset_id, description))
    async_add_entities(entities)


class TefalSensor(TefalEntity, SensorEntity):
    def __init__(
        self,
        coordinator: TefalDataUpdateCoordinator,
        asset_id: str,
        description: TefalSensorDescription,
    ) -> None:
        super().__init__(coordinator, asset_id, description.key)
        self._desc = description
        self._attr_name = description.name
        self._attr_device_class = description.device_class
        self._attr_state_class = description.state_class
        self._attr_native_unit_of_measurement = description.native_unit_of_measurement
        self._attr_icon = description.icon
        self._attr_entity_category = (
            EntityCategory(description.entity_category)
            if description.entity_category
            else None
        )
        if description.options:
            self._attr_options = description.options
            self._attr_device_class = description.device_class or "enum"

    @property
    def native_value(self):
        state = self._state
        if state is None:
            return None
        return self._desc.value_fn(state)

    @property
    def available(self) -> bool:
        if self._desc.available_fn and self._state is not None:
            return super().available and self._desc.available_fn(self._state)
        return super().available
