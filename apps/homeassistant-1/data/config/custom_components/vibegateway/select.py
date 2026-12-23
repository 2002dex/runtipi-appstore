"""Select platform for VibeGateway (motion sensitivity, RGBW mode/speed)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import MOTION_SENSITIVITIES, RGBW_DEVICE_TYPES, RGBW_MODES, RGBW_SPEEDS
from .coordinator import VibeGatewayCoordinator
from .entity import VibeGatewayEntity, device_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway select entities dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[SelectEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id in data.get("motion_sensors", {}):
            uid = f"ms_sens_{dev_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(
                    VibeGatewayMotionSensitivitySelect(coordinator, dev_id)
                )

        for dev_id, dev in data.get("devices", {}).items():
            if (
                str(dev.get("device_type", "")).strip() in RGBW_DEVICE_TYPES
                or dev_id in data.get("rgbw", {})
            ):
                for kind, cls in (
                    ("mode", VibeGatewayRgbwModeSelect),
                    ("speed", VibeGatewayRgbwSpeedSelect),
                ):
                    uid = f"rgbw_{kind}_{dev_id}"
                    current.add(uid)
                    if uid not in added:
                        added.add(uid)
                        new_entities.append(cls(coordinator, dev_id))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayMotionSensitivitySelect(VibeGatewayEntity, SelectEntity):
    """Configures motion sensor sensitivity (low / high)."""

    _attr_name = "Sensitivity"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(MOTION_SENSITIVITIES)
    _attr_icon = "mdi:motion-sensor"

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_sensitivity"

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
    def current_option(self) -> str | None:
        val = str(self._motion.get("sensitivity", "")).lower()
        return val if val in MOTION_SENSITIVITIES else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.client.async_set_motion_sensor(
            self._device_id, sensitivity=option
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayRgbwModeSelect(VibeGatewayEntity, SelectEntity):
    """Selects RGBW animation mode."""

    _attr_name = "Mode"
    _attr_options = list(RGBW_MODES)
    _attr_icon = "mdi:led-strip-variant"

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_devices_{device_id}_mode"

    @property
    def _dev(self) -> dict[str, Any]:
        return self._data.get("devices", {}).get(self._device_id, {})

    @property
    def _rgbw(self) -> dict[str, Any]:
        return self._data.get("rgbw", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator, self._device_id, self._dev, fallback_model="rgbw"
        )

    @property
    def current_option(self) -> str | None:
        val = str(self._rgbw.get("rgbw_mode", "static")).lower()
        return val if val in RGBW_MODES else "static"

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.client.async_set_rgbw(
            self._device_id, rgbw_mode=option
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayRgbwSpeedSelect(VibeGatewayEntity, SelectEntity):
    """Selects RGBW animation speed (1-5)."""

    _attr_name = "Animation Speed"
    _attr_options = list(RGBW_SPEEDS)
    _attr_icon = "mdi:speedometer"

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_devices_{device_id}_speed"

    @property
    def _dev(self) -> dict[str, Any]:
        return self._data.get("devices", {}).get(self._device_id, {})

    @property
    def _rgbw(self) -> dict[str, Any]:
        return self._data.get("rgbw", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator, self._device_id, self._dev, fallback_model="rgbw"
        )

    @property
    def current_option(self) -> str | None:
        val = str(self._rgbw.get("rgbw_speed", "1"))
        return val if val in RGBW_SPEEDS else "1"

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.client.async_set_rgbw(
            self._device_id, rgbw_speed=int(option)
        )
        await self.coordinator.async_request_refresh()
