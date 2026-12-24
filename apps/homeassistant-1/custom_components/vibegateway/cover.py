"""Cover platform for VibeGateway curtains."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import COVER_DEVICE_TYPES, INTENSITY_UNCHANGED
from .coordinator import VibeGatewayCoordinator
from .entity import VibeGatewayEntity, device_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway curtains dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[CoverEntity] = []
        current: set[str] = set()
        for dev_id, dev in (coordinator.data or {}).get("devices", {}).items():
            if str(dev.get("device_type", "")).strip() in COVER_DEVICE_TYPES:
                current.add(dev_id)
                if dev_id not in added:
                    added.add(dev_id)
                    new_entities.append(VibeGatewayCurtain(coordinator, dev_id))
        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayCurtain(VibeGatewayEntity, CoverEntity):
    """Represents a VibeGateway curtain controller."""

    _attr_name = None
    _attr_device_class = CoverDeviceClass.CURTAIN
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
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
    def is_closed(self) -> bool | None:
        state = str(self._dev.get("device_state", "")).lower()
        if state in ("close", "off"):
            return True
        if state in ("open", "on"):
            return False
        return None

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(
            self._device_id, "open", INTENSITY_UNCHANGED
        )
        await self.coordinator.async_request_refresh()

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(
            self._device_id, "close", INTENSITY_UNCHANGED
        )
        await self.coordinator.async_request_refresh()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(
            self._device_id, "stop", INTENSITY_UNCHANGED
        )
        await self.coordinator.async_request_refresh()
