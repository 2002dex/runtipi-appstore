"""Select platform for VibeGateway (motion sensitivity, RGBW mode/speed)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import (
    MOTION_SENSITIVITIES,
    RGBW_DEVICE_TYPES,
    RGBW_MODES,
    RGBW_SPEEDS,
    SCENE_SELECTOR_BUTTONS,
    SCENE_SELECTOR_TYPES,
)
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

        for dev_id, sensor in data.get("sensors", {}).items():
            if str(sensor.get("device_type", "")).strip() in SCENE_SELECTOR_TYPES:
                for btn in SCENE_SELECTOR_BUTTONS:
                    uid = f"sc_sel_{dev_id}_{btn['key']}"
                    current.add(uid)
                    if uid not in added:
                        added.add(uid)
                        new_entities.append(
                            VibeGatewaySceneSelectorSelect(coordinator, dev_id, btn)
                        )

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


def _build_scene_option_maps(
    coordinator: VibeGatewayCoordinator,
) -> tuple[list[str], dict[str, str], dict[str, str]]:
    """Return (options, label_to_scene_id, scene_id_to_label) with unique labels."""
    scenes = (coordinator.data or {}).get("scenes", {})
    raw_labels: list[tuple[str, str]] = []
    counts: dict[str, int] = {}

    for sid, sc in sorted(
        scenes.items(),
        key=lambda item: (
            str(item[1].get("scene_name", "")).lower(),
            str(item[0]),
        ),
    ):
        name = str(sc.get("scene_name") or f"Scene {sid[-6:]}").strip()
        room = coordinator.get_room_name(sc.get("room_id"))
        base = f"{name} ({room})" if room else name
        raw_labels.append((sid, base))
        counts[base] = counts.get(base, 0) + 1

    options: list[str] = ["None"]
    label_to_id: dict[str, str] = {}
    id_to_label: dict[str, str] = {}
    for sid, base in raw_labels:
        label = f"{base} [{sid[-4:]}]" if counts[base] > 1 else base
        options.append(label)
        label_to_id[label] = sid
        id_to_label[sid] = label

    return options, label_to_id, id_to_label


class VibeGatewaySceneSelectorSelect(VibeGatewayEntity, SelectEntity):
    """Assigns a VibeGateway scene to one of the 4 colored scene_selector buttons."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: VibeGatewayCoordinator,
        device_id: str,
        button_meta: dict[str, str],
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._remote_key = button_meta["key"]
        self._button_label = button_meta["label"]
        self._button_color = button_meta["color"]
        self._attr_name = (
            f"{button_meta['emoji']} {button_meta['label']} "
            f"({button_meta['color']}) Scene"
        )
        self._attr_icon = button_meta["icon"]
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_{self._remote_key}"

    @property
    def _sensor(self) -> dict[str, Any]:
        return self._data.get("sensors", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator,
            self._device_id,
            self._sensor,
            fallback_model="scene_selector",
        )

    @property
    def available(self) -> bool:
        return super().available and self._device_id in self._data.get("sensors", {})

    @property
    def options(self) -> list[str]:
        opts, _, _ = _build_scene_option_maps(self.coordinator)
        return opts

    @property
    def current_option(self) -> str:
        sid = self.coordinator.get_remote_scene_id(self._device_id, self._remote_key)
        if not sid:
            return "None"
        _, _, id_to_label = _build_scene_option_maps(self.coordinator)
        return id_to_label.get(sid, "None")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sid = self.coordinator.get_remote_scene_id(self._device_id, self._remote_key)
        return {
            "device_id": self._device_id,
            "remote_key": self._remote_key,
            "button_label": self._button_label,
            "button_color": self._button_color.lower(),
            "scene_id": sid,
            "scene_name": self.coordinator.get_scene_label(sid) if sid else None,
        }

    async def async_select_option(self, option: str) -> None:
        _, label_to_id, _ = _build_scene_option_maps(self.coordinator)
        scene_id = None if option == "None" else label_to_id.get(option)
        await self.coordinator.async_set_scene_selector_key(
            self._device_id, self._remote_key, scene_id
        )
        await self.coordinator.async_request_refresh()
