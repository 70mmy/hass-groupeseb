"""Base entity for Tefal appliances."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .appliances import DeviceState
from .const import DOMAIN
from .coordinator import TefalDataUpdateCoordinator


class TefalEntity(CoordinatorEntity[TefalDataUpdateCoordinator]):
    """Common base: ties an entity to one appliance (by asset id)."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: TefalDataUpdateCoordinator, asset_id: str, key: str
    ) -> None:
        super().__init__(coordinator)
        self._asset_id = asset_id
        self._key = key
        self._attr_unique_id = f"{asset_id}_{key}"

    @property
    def _state(self) -> DeviceState | None:
        return self.coordinator.data.get(self._asset_id)

    @property
    def device_info(self) -> DeviceInfo:
        appliance = self.coordinator.appliances.get(self._asset_id)
        name = appliance.name if appliance else self._asset_id
        model = appliance.model if appliance else None
        sw = None
        state = self._state
        if state and state.shadow:
            fw = state.shadow.reported.firmware
            sw = fw.get("version") if isinstance(fw, dict) else fw
        return DeviceInfo(
            identifiers={(DOMAIN, self._asset_id)},
            manufacturer="Tefal",
            name=name,
            model=model,
            serial_number=appliance.serial_number if appliance else None,
            sw_version=sw,
        )

    @property
    def available(self) -> bool:
        state = self._state
        return super().available and state is not None and state.available
