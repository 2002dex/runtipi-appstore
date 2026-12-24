"""Sensor platform for VibeGateway."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import DOMAIN, MANUFACTURER
from .coordinator import VibeGatewayCoordinator
from .entity import (
    VibeGatewayEntity,
    device_device_info,
    hub_device_info,
    hub_via_device_kwargs,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VibeGatewayConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up VibeGateway hub, IR emitter, and RSSI sensors."""
    coordinator = entry.runtime_data

    async_add_entities(
        [
            VibeGatewayStatusSensor(coordinator),
            VibeGatewayTimeSensor(coordinator),
            VibeGatewayCountSensor(coordinator, "rooms", "Rooms", "mdi:floor-plan"),
            VibeGatewayCountSensor(coordinator, "devices", "Devices", "mdi:devices"),
            VibeGatewayCountSensor(
                coordinator, "wifi_devices", "Wi-Fi Devices", "mdi:wifi"
            ),
            VibeGatewayCountSensor(
                coordinator, "scenes", "Scenes", "mdi:palette-outline"
            ),
            VibeGatewayCountSensor(
                coordinator, "schedules", "Schedules", "mdi:calendar-clock"
            ),
            VibeGatewayCountSensor(
                coordinator, "reminders", "Reminders", "mdi:bell-ring-outline"
            ),
            VibeGatewayScannedCountSensor(coordinator),
        ]
    )

    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[SensorEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id in data.get("ir_emitters", {}):
            for key, label, unit, dclass in (
                (
                    "temperature",
                    "Temperature",
                    UnitOfTemperature.CELSIUS,
                    SensorDeviceClass.TEMPERATURE,
                ),
                (
                    "humidity",
                    "Humidity",
                    PERCENTAGE,
                    SensorDeviceClass.HUMIDITY,
                ),
            ):
                uid = f"ir_{dev_id}_{key}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(
                        VibeGatewayIrSensor(
                            coordinator, dev_id, key, label, unit, dclass
                        )
                    )

        for addr in data.get("rssi", {}):
            for key, label in (
                ("rssi_at_gateway", "RSSI at Gateway"),
                ("rssi_from_gateway", "RSSI from Gateway"),
            ):
                uid = f"rssi_{addr}_{key}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(
                        VibeGatewayRssiSensor(coordinator, addr, key, label)
                    )

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayStatusSensor(VibeGatewayEntity, SensorEntity):
    """Primary hub diagnostic sensor with gateway metadata attributes."""

    _attr_name = "Gateway Status"
    _attr_icon = "mdi:hub"

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_status"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def native_value(self) -> str:
        gw = self._data.get("gateway", {})
        return str(gw.get("message") or "Running")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        gw = self._data.get("gateway", {})
        return {
            "gateway_id": gw.get("gateway_id", self._gateway_id),
            "gateway_wifi_id": gw.get("gateway_wifi_id"),
            "gateway_version": gw.get("gateway_version"),
            "found_date": gw.get("found_date"),
            "base_url": self.coordinator.client.base_url,
            "user_id": self.coordinator.client.user_id,
            "cli_user_id": self.coordinator.client.cli_user_id,
            "mqtt_connected": self._data.get("mqtt_connected", False),
            "gateway_mqtt_online": self._data.get("gateway_mqtt_online"),
            "mqtt_broker": (
                f"{self.coordinator.mqtt_client.host}:{self.coordinator.mqtt_client.port}"
                if self.coordinator.mqtt_client
                else None
            ),
            "wifi_version_present": self._data.get("wifi_version_present", False),
            "rooms": [
                {"room_id": rid, "room_name": r.get("room_name")}
                for rid, r in self._data.get("rooms", {}).items()
            ],
        }


class VibeGatewayTimeSensor(VibeGatewayEntity, SensorEntity):
    """Reports the VibeGateway system clock."""

    _attr_name = "Gateway Time"
    _attr_icon = "mdi:clock-outline"

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_time"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def native_value(self) -> str | None:
        return self._data.get("gateway_time")


class VibeGatewayCountSensor(VibeGatewayEntity, SensorEntity):
    """Counts items in a normalized gateway snapshot section."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: VibeGatewayCoordinator,
        data_key: str,
        label: str,
        icon: str,
    ) -> None:
        super().__init__(coordinator)
        self._data_key = data_key
        self._attr_name = label
        self._attr_icon = icon
        self._attr_unique_id = f"{self._gateway_id}_count_{data_key}"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def native_value(self) -> int:
        return len(self._data.get(self._data_key, {}))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._data_key == "rooms":
            return {
                "items": [
                    {"id": k, "name": v.get("room_name")}
                    for k, v in self._data.get("rooms", {}).items()
                ]
            }
        if self._data_key == "cameras":
            return {"items": list(self._data.get("cameras", {}).values())}
        return {}


class VibeGatewayScannedCountSensor(VibeGatewayEntity, SensorEntity):
    """Counts pending scanned devices awaiting confirmation."""

    _attr_name = "Scanned Devices"
    _attr_icon = "mdi:magnify-scan"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: VibeGatewayCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._gateway_id}_scanned_count"

    @property
    def device_info(self):
        return hub_device_info(self.coordinator)

    @property
    def native_value(self) -> int:
        return len(self._data.get("scanned_devices", []))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"devices": self._data.get("scanned_devices", [])}


class VibeGatewayIrSensor(VibeGatewayEntity, SensorEntity):
    """Temperature or humidity sensor reported by an IR emitter."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: VibeGatewayCoordinator,
        device_id: str,
        key: str,
        label: str,
        unit: str,
        device_class: SensorDeviceClass,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._key = key
        self._attr_name = label
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_{key}"

    @property
    def _sensor(self) -> dict[str, Any]:
        return self._data.get("sensors", {}).get(self._device_id, {})

    @property
    def _ir(self) -> dict[str, Any]:
        return self._data.get("ir_emitters", {}).get(self._device_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator,
            self._device_id,
            self._sensor,
            fallback_model="ir_emitter",
        )

    @property
    def native_value(self) -> float | None:
        val = self._ir.get(self._key)
        if val in (None, ""):
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None


class VibeGatewayRssiSensor(VibeGatewayEntity, SensorEntity):
    """RSSI telemetry sensor for a paired hardware node."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT

    def __init__(
        self,
        coordinator: VibeGatewayCoordinator,
        device_addr: str,
        key: str,
        label: str,
    ) -> None:
        super().__init__(coordinator)
        self._addr = device_addr
        self._key = key
        self._attr_name = label
        self._attr_unique_id = f"{self._gateway_id}_rssi_{device_addr}_{key}"

    @property
    def _row(self) -> dict[str, Any]:
        return self._data.get("rssi", {}).get(self._addr, {})

    @property
    def device_info(self) -> DeviceInfo:
        room_id = self._row.get("room_id")
        return DeviceInfo(
            identifiers={(DOMAIN, f"rssi_{self._addr}")},
            name=f"Node RSSI ({self._addr[-6:]})",
            manufacturer=MANUFACTURER,
            model="Mesh Node" + (" (Relay)" if self._row.get("is_relay") else ""),
            suggested_area=self.coordinator.get_room_name(room_id) or None,
            **hub_via_device_kwargs(self.coordinator),
        )

    @property
    def native_value(self) -> int | None:
        val = self._row.get(self._key)
        if val in (None, ""):
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None
