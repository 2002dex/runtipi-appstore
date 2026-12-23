"""Fan platform for VibeGateway (RF/serial fans and VAYU Wi-Fi BLDC fans)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.fan import (
    DIRECTION_FORWARD,
    DIRECTION_REVERSE,
    FanEntity,
    FanEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from . import VibeGatewayConfigEntry
from .const import FAN_DEVICE_TYPES, INTENSITY_UNCHANGED, VAYU_FAN_SPEEDS
from .coordinator import (
    VibeGatewayCoordinator,
    scale_ha_to_vibe,
    scale_vibe_to_ha,
)
from .entity import VibeGatewayEntity, device_device_info, wifi_device_info

VAYU_SPEED_RANGE = (1, len(VAYU_FAN_SPEEDS) - 1)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway fans dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[FanEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id, dev in data.get("devices", {}).items():
            if str(dev.get("device_type", "")).strip() in FAN_DEVICE_TYPES:
                uid = f"fan_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayFan(coordinator, dev_id))

        for wid, wdev in data.get("wifi_devices", {}).items():
            if str(wdev.get("wifi_device_type", "")).strip().lower() == "vayu":
                uid = f"vayu_fan_{wid}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayVayuFan(coordinator, wid))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayFan(VibeGatewayEntity, FanEntity):
    """RF/serial VibeGateway fan (percentage scaled 0-100 <-> 0-50)."""

    _attr_name = None
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_devices_{device_id}"

    @property
    def _dev(self) -> dict[str, Any]:
        return self._data.get("devices", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(self.coordinator, self._device_id, self._dev)

    @property
    def available(self) -> bool:
        return super().available and self._device_id in self._data.get("devices", {})

    @property
    def is_on(self) -> bool:
        return str(self._dev.get("device_state", "off")).lower() == "on"

    @property
    def percentage(self) -> int:
        if not self.is_on:
            return 0
        return scale_vibe_to_ha(self._dev.get("device_intensity", 0), 100)

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage <= 0:
            await self.async_turn_off()
            return
        intensity = scale_ha_to_vibe(percentage, 100)
        await self.coordinator.async_control_device(
            self._device_id, "on", intensity
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        intensity = (
            scale_ha_to_vibe(percentage, 100)
            if percentage is not None
            else INTENSITY_UNCHANGED
        )
        await self.coordinator.async_control_device(
            self._device_id, "on", intensity
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(self._device_id, "off", 0)
        await self.coordinator.async_request_refresh()


class VibeGatewayVayuFan(VibeGatewayEntity, FanEntity):
    """VAYU Wi-Fi BLDC fan with 15 speed steps and direction control."""

    _attr_name = None
    _attr_speed_count = len(VAYU_FAN_SPEEDS) - 1
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.DIRECTION
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: VibeGatewayCoordinator, wifi_device_id: str) -> None:
        super().__init__(coordinator)
        self._wifi_device_id = wifi_device_id
        self._attr_unique_id = f"{self._gateway_id}_wifi_devices_{wifi_device_id}"

    @property
    def _dev(self) -> dict[str, Any]:
        return self._data.get("wifi_devices", {}).get(self._wifi_device_id, {})

    @property
    def _attrs(self) -> dict[str, Any]:
        raw = self._dev.get("wifi_device_attributes")
        return raw if isinstance(raw, dict) else {}

    @property
    def device_info(self):
        return wifi_device_info(self.coordinator, self._wifi_device_id, self._dev)

    @property
    def available(self) -> bool:
        return super().available and self._wifi_device_id in self._data.get(
            "wifi_devices", {}
        )

    @property
    def is_on(self) -> bool:
        return str(self._attrs.get("state", "off")).lower() == "on"

    @property
    def percentage(self) -> int:
        if not self.is_on:
            return 0
        try:
            speed_idx = int(self._attrs.get("speed", 0))
        except (TypeError, ValueError):
            speed_idx = 0
        if speed_idx <= 0:
            return 0
        return ranged_value_to_percentage(VAYU_SPEED_RANGE, speed_idx)

    @property
    def current_direction(self) -> str:
        try:
            return (
                DIRECTION_REVERSE
                if int(self._attrs.get("direction", 0)) == 1
                else DIRECTION_FORWARD
            )
        except (TypeError, ValueError):
            return DIRECTION_FORWARD

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage <= 0:
            await self.async_turn_off()
            return
        speed_idx = round(percentage_to_ranged_value(VAYU_SPEED_RANGE, percentage))
        speed_idx = max(VAYU_SPEED_RANGE[0], min(VAYU_SPEED_RANGE[1], speed_idx))
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on", speed=speed_idx
        )
        await self.coordinator.async_request_refresh()

    async def async_set_direction(self, direction: str) -> None:
        dir_val = 1 if direction == DIRECTION_REVERSE else 0
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on", direction=dir_val
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        speed_idx: int | None = None
        if percentage is not None and percentage > 0:
            speed_idx = max(
                VAYU_SPEED_RANGE[0],
                min(
                    VAYU_SPEED_RANGE[1],
                    round(percentage_to_ranged_value(VAYU_SPEED_RANGE, percentage)),
                ),
            )
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on", speed=speed_idx
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="off", speed=0
        )
        await self.coordinator.async_request_refresh()
