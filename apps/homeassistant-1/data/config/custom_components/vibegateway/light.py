"""Light platform for VibeGateway (LED dimmers, RGBW strips, VAYU fan LEDs)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGBW_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import (
    DIMMER_DEVICE_TYPES,
    INTENSITY_UNCHANGED,
    RGBW_DEVICE_TYPES,
    RGBW_MODES,
    VAYU_LED_LEVELS,
)
from .coordinator import (
    VibeGatewayCoordinator,
    scale_ha_to_vibe,
    scale_vibe_to_ha,
)
from .entity import VibeGatewayEntity, device_device_info, wifi_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway lights dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[LightEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id, dev in data.get("devices", {}).items():
            dtype = str(dev.get("device_type", "")).strip()
            if dtype in DIMMER_DEVICE_TYPES:
                uid = f"led_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayDimmerLight(coordinator, dev_id))
            elif dtype in RGBW_DEVICE_TYPES or dev_id in data.get("rgbw", {}):
                uid = f"rgbw_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayRgbwLight(coordinator, dev_id))

        for wid, wdev in data.get("wifi_devices", {}).items():
            if str(wdev.get("wifi_device_type", "")).strip().lower() == "vayu":
                uid = f"vayu_led_{wid}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayVayuLedLight(coordinator, wid))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayDimmerLight(VibeGatewayEntity, LightEntity):
    """Dimmable LED device (intensity scaled 0-50 <-> 0-255)."""

    _attr_name = None
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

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
    def brightness(self) -> int:
        return scale_vibe_to_ha(self._dev.get("device_intensity", 0), 255)

    async def async_turn_on(self, **kwargs: Any) -> None:
        if ATTR_BRIGHTNESS in kwargs:
            intensity = scale_ha_to_vibe(kwargs[ATTR_BRIGHTNESS], 255)
        else:
            intensity = INTENSITY_UNCHANGED
        await self.coordinator.async_control_device(
            self._device_id, "on", intensity
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(self._device_id, "off", 0)
        await self.coordinator.async_request_refresh()


class VibeGatewayRgbwLight(VibeGatewayEntity, LightEntity):
    """RGBW light with effects and brightness scaled 0-50 <-> 0-255."""

    _attr_name = None
    _attr_color_mode = ColorMode.RGBW
    _attr_supported_color_modes = {ColorMode.RGBW}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = list(RGBW_MODES)

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_devices_{device_id}"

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
    def available(self) -> bool:
        return super().available and self._device_id in self._data.get("devices", {})

    @property
    def is_on(self) -> bool:
        state = self._rgbw.get("device_state") or self._dev.get("device_state") or "off"
        return str(state).lower() == "on"

    @property
    def brightness(self) -> int:
        raw = self._rgbw.get("device_intensity")
        if raw is None:
            raw = self._dev.get("device_intensity", 0)
        return scale_vibe_to_ha(raw, 255)

    @property
    def rgbw_color(self) -> tuple[int, int, int, int]:
        def _c(key: str) -> int:
            try:
                return max(0, min(255, int(self._rgbw.get(key, 0))))
            except (TypeError, ValueError):
                return 0

        return (
            _c("red_intensity"),
            _c("green_intensity"),
            _c("blue_intensity"),
            _c("white_intensity"),
        )

    @property
    def effect(self) -> str | None:
        mode = self._rgbw.get("rgbw_mode")
        return str(mode) if mode in RGBW_MODES else "static"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "device_id": self._device_id,
            "rgbw_speed": self._rgbw.get("rgbw_speed"),
            "rgbw_mode": self._rgbw.get("rgbw_mode"),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        params: dict[str, Any] = {"rgbw_state": "on"}
        if ATTR_BRIGHTNESS in kwargs:
            params["brightness"] = scale_ha_to_vibe(kwargs[ATTR_BRIGHTNESS], 255)
        if ATTR_RGBW_COLOR in kwargs:
            r, g, b, w = kwargs[ATTR_RGBW_COLOR]
            params["red_intensity"] = r
            params["green_intensity"] = g
            params["blue_intensity"] = b
            params["white_intensity"] = w
        if ATTR_EFFECT in kwargs and kwargs[ATTR_EFFECT] in RGBW_MODES:
            params["rgbw_mode"] = kwargs[ATTR_EFFECT]

        await self.coordinator.client.async_set_rgbw(self._device_id, **params)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_rgbw(
            self._device_id, rgbw_state="off"
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayVayuLedLight(VibeGatewayEntity, LightEntity):
    """LED ring light integrated into a VAYU Wi-Fi BLDC fan."""

    _attr_name = "LED"
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, coordinator: VibeGatewayCoordinator, wifi_device_id: str) -> None:
        super().__init__(coordinator)
        self._wifi_device_id = wifi_device_id
        self._attr_unique_id = f"{self._gateway_id}_wifi_devices_{wifi_device_id}_led"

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
        try:
            return int(self._attrs.get("intensity", 0)) > 0
        except (TypeError, ValueError):
            return False

    @property
    def brightness(self) -> int:
        max_idx = len(VAYU_LED_LEVELS) - 1
        try:
            idx = max(0, min(max_idx, int(self._attrs.get("intensity", 0))))
        except (TypeError, ValueError):
            idx = 0
        return round(idx * 255 / max_idx)

    async def async_turn_on(self, **kwargs: Any) -> None:
        max_idx = len(VAYU_LED_LEVELS) - 1
        if ATTR_BRIGHTNESS in kwargs:
            idx = max(1, min(max_idx, round(kwargs[ATTR_BRIGHTNESS] * max_idx / 255)))
        else:
            idx = max_idx
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on", intensity=idx
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on", intensity=0
        )
        await self.coordinator.async_request_refresh()
