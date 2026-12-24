"""Button platform for VibeGateway."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import GAS_SENSOR_TYPES
from .coordinator import VibeGatewayCoordinator
from .entity import (
    VibeGatewayEntity,
    device_device_info,
    hub_device_info,
    room_device_info,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway action buttons dynamically."""
    coordinator = entry.runtime_data

    async_add_entities(
        [
            VibeGatewaySyncButton(coordinator),
            VibeGatewayBlinkLedButton(coordinator),
            VibeGatewayCancelScanButton(coordinator),
            VibeGatewaySyncTimeButton(coordinator),
        ]
    )

    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[ButtonEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for room_id in data.get("rooms", {}):
            uid = f"room_scan_{room_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(VibeGatewayRoomScanButton(coordinator, room_id))

        for dev_id, sensor in data.get("sensors", {}).items():
            if str(sensor.get("device_type", "")).strip() in GAS_SENSOR_TYPES:
                uid = f"valve_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayGasValveButton(coordinator, dev_id))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewaySyncButton(VibeGatewayEntity, ButtonEntity):
    """Triggers an immediate full poll of the gateway."""

    _attr_name = "Sync Now"
    _attr_icon = "mdi:sync"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_sync_now"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class VibeGatewayBlinkLedButton(VibeGatewayEntity, ButtonEntity):
    """Blinks the physical gateway status LED for 5 seconds."""

    _attr_name = "Blink Gateway LED"
    _attr_icon = "mdi:led-on"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_blink_led"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    async def async_press(self) -> None:
        await self.coordinator.async_blink_led("on", "5")


class VibeGatewayCancelScanButton(VibeGatewayEntity, ButtonEntity):
    """Cancels an active hardware device scan."""

    _attr_name = "Cancel Device Scan"
    _attr_icon = "mdi:stop-circle-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_cancel_scan"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    async def async_press(self) -> None:
        await self.coordinator.async_cancel_device_scan()
        self.coordinator.set_scan_state(False)
        await self.coordinator.async_request_refresh()


class VibeGatewaySyncTimeButton(VibeGatewayEntity, ButtonEntity):
    """Syncs the gateway clock to Home Assistant's current local time."""

    _attr_name = "Sync Gateway Time"
    _attr_icon = "mdi:clock-sync"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_sync_time"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    async def async_press(self) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        await self.coordinator.client.async_update_gateway_time(now_str)
        await self.coordinator.async_request_refresh()


class VibeGatewayRoomScanButton(VibeGatewayEntity, ButtonEntity):
    """Starts RF/serial device discovery for a specific room."""

    _attr_name = "Scan Devices"
    _attr_icon = "mdi:radar"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: VibeGatewayCoordinator, room_id: str) -> None:
        super().__init__(coordinator)
        self._room_id = room_id
        self._attr_unique_id = f"{self._gateway_id}_rooms_{room_id}_scan"

    @property
    def _room(self) -> dict[str, Any]:
        return self._data.get("rooms", {}).get(self._room_id, {})

    @property
    def device_info(self):
        return room_device_info(
            self.coordinator, self._room_id, str(self._room.get("room_name", ""))
        )

    async def async_press(self) -> None:
        await self.coordinator.async_search_devices(self._room_id)
        self.coordinator.set_scan_state(True, self._room_id)
        await self.coordinator.async_request_refresh()


class VibeGatewayGasValveButton(VibeGatewayEntity, ButtonEntity):
    """Switches off a gas sensor's shutoff valve."""

    _attr_name = "Switch Off Gas Valve"
    _attr_icon = "mdi:valve-closed"

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_valve"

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

    async def async_press(self) -> None:
        await self.coordinator.client.async_switch_off_valve(self._device_id)
        await self.coordinator.async_request_refresh()
