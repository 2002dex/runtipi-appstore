"""Shared entity helpers and device metadata for VibeGateway."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, HUB_MODEL, MANUFACTURER
from .coordinator import VibeGatewayCoordinator


def hub_device_info(coordinator: VibeGatewayCoordinator) -> DeviceInfo:
    """Return DeviceInfo for the VibeGateway hub."""
    gw = coordinator.data.get("gateway", {}) if coordinator.data else {}
    gw_id = coordinator.gateway_id
    return DeviceInfo(
        identifiers={(DOMAIN, gw_id)},
        name=f"VibeGateway ({gw_id[-6:]})",
        manufacturer=MANUFACTURER,
        model=HUB_MODEL,
        sw_version=gw.get("gateway_version") or None,
        hw_version=gw.get("gateway_wifi_version") or None,
        configuration_url=coordinator.client.base_url.removesuffix(
            "/vibegateway/web/index.php/api"
        ),
    )


def room_device_info(
    coordinator: VibeGatewayCoordinator, room_id: str, room_name: str
) -> DeviceInfo:
    """Return DeviceInfo for a VibeGateway room."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"room_{room_id}")},
        via_device=(DOMAIN, coordinator.gateway_id),
        name=room_name or f"Room {room_id[-6:]}",
        manufacturer=MANUFACTURER,
        model="Room",
    )


def device_device_info(
    coordinator: VibeGatewayCoordinator,
    device_id: str,
    device_data: dict[str, Any],
    fallback_model: str = "Device",
) -> DeviceInfo:
    """Return DeviceInfo for an RF/serial/ESP-NOW device or sensor."""
    room_id = device_data.get("room_id")
    room_name = coordinator.get_room_name(room_id)
    dev_type = device_data.get("device_type") or fallback_model
    version_raw = device_data.get("device_version")
    sw_version: str | None = None
    if version_raw not in (None, "", 0):
        try:
            ver_int = int(version_raw)
            sw_version = f"{ver_int >> 8}.{ver_int & 0xFF}"
        except (TypeError, ValueError):
            sw_version = str(version_raw)

    return DeviceInfo(
        identifiers={(DOMAIN, f"dev_{device_id}")},
        via_device=(DOMAIN, coordinator.gateway_id),
        name=device_data.get("device_name") or f"Vibe {dev_type} {device_id[-4:]}",
        manufacturer=MANUFACTURER,
        model=f"Vibe {dev_type}",
        sw_version=sw_version,
        suggested_area=room_name or None,
    )


def wifi_device_info(
    coordinator: VibeGatewayCoordinator,
    wifi_device_id: str,
    device_data: dict[str, Any],
) -> DeviceInfo:
    """Return DeviceInfo for a Wi-Fi device (vayu/switch)."""
    room_id = device_data.get("room_id")
    room_name = coordinator.get_room_name(room_id)
    wifi_type = device_data.get("wifi_device_type") or "wifi"
    attrs = device_data.get("wifi_device_attributes")
    sw_version: str | None = None
    if isinstance(attrs, dict) and isinstance(attrs.get("version"), dict):
        ota_v = attrs["version"].get("ota_version")
        if ota_v:
            sw_version = str(ota_v)

    return DeviceInfo(
        identifiers={(DOMAIN, f"wifi_{wifi_device_id}")},
        via_device=(DOMAIN, coordinator.gateway_id),
        name=device_data.get("wifi_device_name")
        or f"Vibe Wi-Fi {wifi_type} {wifi_device_id[-4:]}",
        manufacturer=MANUFACTURER,
        model=f"Vibe Wi-Fi ({wifi_type})",
        sw_version=sw_version,
        suggested_area=room_name or None,
    )


class VibeGatewayEntity(CoordinatorEntity[VibeGatewayCoordinator]):
    """Base entity linked to a VibeGatewayCoordinator."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._gateway_id = coordinator.gateway_id

    @property
    def _data(self) -> dict[str, Any]:
        return self.coordinator.data or {}
