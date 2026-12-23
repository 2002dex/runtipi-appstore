"""Scene platform for VibeGateway."""

from __future__ import annotations

from typing import Any

from homeassistant.components.scene import Scene
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .coordinator import VibeGatewayCoordinator
from .entity import VibeGatewayEntity, hub_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway scenes dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[Scene] = []
        current: set[str] = set()
        for scene_id in (coordinator.data or {}).get("scenes", {}):
            current.add(scene_id)
            if scene_id not in added:
                added.add(scene_id)
                new_entities.append(VibeGatewayScene(coordinator, scene_id))
        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayScene(VibeGatewayEntity, Scene):
    """Represents a VibeGateway scene."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:palette-outline"

    def __init__(self, coordinator: VibeGatewayCoordinator, scene_id: str) -> None:
        super().__init__(coordinator)
        self._scene_id = scene_id
        self._attr_unique_id = f"{self._gateway_id}_scenes_{scene_id}"

    @property
    def _scene(self) -> dict[str, Any]:
        return self._data.get("scenes", {}).get(self._scene_id, {})

    @property
    def name(self) -> str:
        return str(self._scene.get("scene_name") or f"Scene {self._scene_id[-6:]}")

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def available(self) -> bool:
        return super().available and self._scene_id in self._data.get("scenes", {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        room_id = self._scene.get("room_id")
        return {
            "scene_id": self._scene_id,
            "room_id": room_id,
            "room_name": self.coordinator.get_room_name(room_id),
            "devices": self._data.get("scene_devices", {}).get(self._scene_id, []),
            "wifi_devices": self._data.get("scene_wifi", {}).get(self._scene_id, []),
            "rgbw_devices": self._data.get("scene_rgbw", {}).get(self._scene_id, []),
        }

    async def async_activate(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_scene(self._scene_id)
        await self.coordinator.async_request_refresh()
