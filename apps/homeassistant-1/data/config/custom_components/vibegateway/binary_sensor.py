"""Binary sensor platform for VibeGateway."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import GAS_SENSOR_TYPES
from .coordinator import VibeGatewayCoordinator
from .entity import VibeGatewayEntity, device_device_info, hub_device_info


def _is_true(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() in ("1", "true", "on", "yes")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway binary sensors dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    # Static hub scan status sensor
    async_add_entities([VibeGatewayScanActiveSensor(coordinator)])

    @callback
    def _sync_entities() -> None:
        new_entities: list[BinarySensorEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id in data.get("motion_sensors", {}):
            uid = f"ms_{dev_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(VibeGatewayMotionBinarySensor(coordinator, dev_id))

        for dev_id, sensor in data.get("sensors", {}).items():
            if str(sensor.get("device_type", "")).strip() in GAS_SENSOR_TYPES:
                uid = f"gas_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayGasBinarySensor(coordinator, dev_id))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayScanActiveSensor(VibeGatewayEntity, BinarySensorEntity):
    """Indicates whether hardware device scanning is currently active."""

    _attr_name = "Device Scan Active"
    _attr_icon = "mdi:radar"

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_scan_active"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def is_on(self) -> bool:
        return bool(self._data.get("scan_active", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        room_id = self._data.get("scan_room_id")
        return {
            "scan_room_id": room_id,
            "scan_room_name": self.coordinator.get_room_name(room_id),
        }


class VibeGatewayMotionBinarySensor(VibeGatewayEntity, BinarySensorEntity):
    """Motion sensor triggered state."""

    _attr_name = "Motion"
    _attr_device_class = BinarySensorDeviceClass.MOTION

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_motion"

    @property
    def _sensor(self) -> dict[str, Any]:
        return self._data.get("sensors", {}).get(self._device_id, {})

    @property
    def _motion(self) -> dict[str, Any]:
        return self._data.get("motion_sensors", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator,
            self._device_id,
            self._sensor,
            fallback_model="motion_sensor",
        )

    @property
    def is_on(self) -> bool:
        return _is_true(self._motion.get("triggered"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "device_id": self._device_id,
            "armed": _is_true(self._motion.get("armed")),
            "disabled": _is_true(self._motion.get("disabled")),
            "sensitivity": self._motion.get("sensitivity"),
            "duration": self._motion.get("duration"),
            "retrigger": _is_true(self._motion.get("retrigger")),
            "triggers": self._data.get("motion_triggers", {}).get(self._device_id, []),
        }


class VibeGatewayGasBinarySensor(VibeGatewayEntity, BinarySensorEntity):
    """Gas sensor status entity (plus metadata for shutoff valve button/service)."""

    _attr_name = "Gas Alert"
    _attr_device_class = BinarySensorDeviceClass.GAS

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_gas"

    @property
    def _sensor(self) -> dict[str, Any]:
        return self._data.get("sensors", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator,
            self._device_id,
            self._sensor,
            fallback_model="gas_sensor",
        )

    @property
    def is_on(self) -> bool:
        return str(self._sensor.get("device_state", "off")).lower() in (
            "on",
            "alert",
            "triggered",
        )
