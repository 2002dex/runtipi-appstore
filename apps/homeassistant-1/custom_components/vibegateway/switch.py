"""Switch platform for VibeGateway."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VibeGatewayConfigEntry
from .const import (
    DAYS_OF_WEEK,
    INTENSITY_UNCHANGED,
    SWITCH_DEVICE_TYPES,
)
from .coordinator import VibeGatewayCoordinator
from .entity import (
    VibeGatewayEntity,
    device_device_info,
    room_device_info,
    wifi_device_info,
)


def _is_on_flag(value: Any) -> bool:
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
    """Set up VibeGateway switches dynamically."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        new_entities: list[SwitchEntity] = []
        current: set[str] = set()
        data = coordinator.data or {}

        for dev_id, dev in data.get("devices", {}).items():
            dtype = str(dev.get("device_type", "")).strip()
            if dtype in SWITCH_DEVICE_TYPES:
                uid = f"sw_{dev_id}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayRelaySwitch(coordinator, dev_id))
            fuid = f"freeze_dev_{dev_id}"
            current.add(fuid)
            if fuid not in added:
                added.add(fuid)
                new_entities.append(
                    VibeGatewayFreezeSwitch(coordinator, dev_id, is_wifi=False)
                )

        for wid, wdev in data.get("wifi_devices", {}).items():
            wtype = str(wdev.get("wifi_device_type", "")).strip().lower()
            if wtype == "switch":
                uid = f"wsw_{wid}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(VibeGatewayWifiSwitch(coordinator, wid))
            fuid = f"freeze_wifi_{wid}"
            current.add(fuid)
            if fuid not in added:
                added.add(fuid)
                new_entities.append(
                    VibeGatewayFreezeSwitch(coordinator, wid, is_wifi=True)
                )

        for room_id in data.get("rooms", {}):
            for suffix, cls in (
                ("power", VibeGatewayRoomPowerSwitch),
                ("night", VibeGatewayRoomNightModeSwitch),
            ):
                uid = f"room_{room_id}_{suffix}"
                current.add(uid)
                if uid not in added:
                    added.add(uid)
                    new_entities.append(cls(coordinator, room_id))

        for sch_id in data.get("schedules", {}):
            uid = f"sch_{sch_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(VibeGatewayScheduleSwitch(coordinator, sch_id))

        for rem_id in data.get("reminders", {}):
            uid = f"rem_{rem_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(VibeGatewayReminderSwitch(coordinator, rem_id))

        for dev_id in data.get("motion_sensors", {}):
            uid = f"ms_armed_{dev_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(
                    VibeGatewayMotionArmedSwitch(coordinator, dev_id)
                )

        for bell_id in data.get("bells", {}):
            uid = f"bell_{bell_id}"
            current.add(uid)
            if uid not in added:
                added.add(uid)
                new_entities.append(VibeGatewayBellSwitch(coordinator, bell_id))

        added.intersection_update(current)
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VibeGatewayRelaySwitch(VibeGatewayEntity, SwitchEntity):
    """Controls a VibeGateway switch / 20Aswitch / 30Aswitch device."""

    _attr_name = None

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
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "device_id": self._device_id,
            "device_type": self._dev.get("device_type"),
            "room_id": self._dev.get("room_id"),
            "room_name": self.coordinator.get_room_name(self._dev.get("room_id")),
            "frozen": _is_on_flag(self._dev.get("device_frozen")),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(
            self._device_id, "on", INTENSITY_UNCHANGED
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_control_device(
            self._device_id, "off", 0
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayWifiSwitch(VibeGatewayEntity, SwitchEntity):
    """Controls a VibeGateway Wi-Fi switch device."""

    _attr_name = None

    def __init__(self, coordinator: VibeGatewayCoordinator, wifi_device_id: str) -> None:
        super().__init__(coordinator)
        self._wifi_device_id = wifi_device_id
        self._attr_unique_id = f"{self._gateway_id}_wifi_devices_{wifi_device_id}"

    @property
    def _dev(self) -> dict[str, Any]:
        return self._data.get("wifi_devices", {}).get(self._wifi_device_id, {})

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
        attrs = self._dev.get("wifi_device_attributes") or {}
        if isinstance(attrs, dict):
            return str(attrs.get("state", "off")).lower() == "on"
        return False

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="on"
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_change_wifi_device(
            self._wifi_device_id, state="off"
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayFreezeSwitch(VibeGatewayEntity, SwitchEntity):
    """Locks/unlocks a device against control commands."""

    _attr_name = "Frozen (Lock)"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:lock-outline"

    def __init__(
        self, coordinator: VibeGatewayCoordinator, device_id: str, *, is_wifi: bool
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._is_wifi = is_wifi
        kind = "wifi_devices" if is_wifi else "devices"
        self._attr_unique_id = f"{self._gateway_id}_{kind}_{device_id}_frozen"

    @property
    def _dev(self) -> dict[str, Any]:
        kind = "wifi_devices" if self._is_wifi else "devices"
        return self._data.get(kind, {}).get(self._device_id, {})

    @property
    def device_info(self):
        if self._is_wifi:
            return wifi_device_info(self.coordinator, self._device_id, self._dev)
        return device_device_info(self.coordinator, self._device_id, self._dev)

    @property
    def is_on(self) -> bool:
        key = "wifi_device_frozen" if self._is_wifi else "device_frozen"
        return _is_on_flag(self._dev.get(key))

    async def async_turn_on(self, **kwargs: Any) -> None:
        if self._is_wifi:
            await self.coordinator.client.async_set_wifi_device_frozen(
                self._device_id, True
            )
        else:
            await self.coordinator.client.async_set_device_frozen(
                self._device_id, True
            )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._is_wifi:
            await self.coordinator.client.async_set_wifi_device_frozen(
                self._device_id, False
            )
        else:
            await self.coordinator.client.async_set_device_frozen(
                self._device_id, False
            )
        await self.coordinator.async_request_refresh()


class VibeGatewayRoomPowerSwitch(VibeGatewayEntity, SwitchEntity):
    """Master power switch for all devices in a room."""

    _attr_name = "All Devices"
    _attr_icon = "mdi:home-lightning-bolt"

    def __init__(self, coordinator: VibeGatewayCoordinator, room_id: str) -> None:
        super().__init__(coordinator)
        self._room_id = room_id
        self._attr_unique_id = f"{self._gateway_id}_rooms_{room_id}_power"

    @property
    def _room(self) -> dict[str, Any]:
        return self._data.get("rooms", {}).get(self._room_id, {})

    @property
    def device_info(self):
        return room_device_info(
            self.coordinator, self._room_id, str(self._room.get("room_name", ""))
        )

    @property
    def available(self) -> bool:
        return super().available and self._room_id in self._data.get("rooms", {})

    @property
    def is_on(self) -> bool:
        # Derive active state if any device in the room is currently on
        for dev in self._data.get("devices", {}).values():
            if (
                str(dev.get("room_id")) == self._room_id
                and str(dev.get("device_state", "")).lower() == "on"
            ):
                return True
        return str(self._room.get("room_state", "off")).lower() == "on"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"room_id": self._room_id, "room_name": self._room.get("room_name")}

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_state(self._room_id, "on")
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_state(self._room_id, "off")
        await self.coordinator.async_request_refresh()


class VibeGatewayRoomNightModeSwitch(VibeGatewayEntity, SwitchEntity):
    """Controls night mode for a VibeGateway room."""

    _attr_name = "Night Mode"
    _attr_icon = "mdi:weather-night"

    def __init__(self, coordinator: VibeGatewayCoordinator, room_id: str) -> None:
        super().__init__(coordinator)
        self._room_id = room_id
        self._attr_unique_id = f"{self._gateway_id}_rooms_{room_id}_night_mode"

    @property
    def _room(self) -> dict[str, Any]:
        return self._data.get("rooms", {}).get(self._room_id, {})

    @property
    def device_info(self):
        return room_device_info(
            self.coordinator, self._room_id, str(self._room.get("room_name", ""))
        )

    @property
    def available(self) -> bool:
        return super().available and self._room_id in self._data.get("rooms", {})

    @property
    def is_on(self) -> bool:
        return str(self._room.get("room_night_mode", "off")).lower() == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_night_mode(self._room_id, "on")
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_night_mode(self._room_id, "off")
        await self.coordinator.async_request_refresh()


class VibeGatewayScheduleSwitch(VibeGatewayEntity, SwitchEntity):
    """Enable/disable switch for a VibeGateway schedule."""

    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: VibeGatewayCoordinator, schedule_id: str) -> None:
        super().__init__(coordinator)
        self._schedule_id = schedule_id
        self._attr_unique_id = f"{self._gateway_id}_schedules_{schedule_id}"

    @property
    def _sch(self) -> dict[str, Any]:
        return self._data.get("schedules", {}).get(self._schedule_id, {})

    @property
    def name(self) -> str:
        stype = self._sch.get("type", "schedule")
        start = self._sch.get("start_time", "")
        return f"Schedule {stype} {start} ({self._schedule_id[-6:]})"

    @property
    def device_info(self):
        from .entity import hub_device_info

        return hub_device_info(self.coordinator)

    @property
    def available(self) -> bool:
        return super().available and self._schedule_id in self._data.get(
            "schedules", {}
        )

    @property
    def is_on(self) -> bool:
        return _is_on_flag(self._sch.get("is_enabled"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        days = {d: _is_on_flag(self._sch.get(d)) for d in DAYS_OF_WEEK}
        attrs: dict[str, Any] = {
            "schedule_id": self._schedule_id,
            "type": self._sch.get("type"),
            "start_time": self._sch.get("start_time"),
            "duration": self._sch.get("duration"),
            "days": days,
        }
        for key in (
            "schedule_devices",
            "schedule_scenes",
            "schedule_wifi",
            "schedule_rgbw",
            "schedule_motion",
            "schedule_temp",
        ):
            mapped = self._data.get(key, {}).get(self._schedule_id)
            if mapped:
                attrs[key.removeprefix("schedule_")] = mapped
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_schedule(self._schedule_id, True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_schedule(self._schedule_id, False)
        await self.coordinator.async_request_refresh()


class VibeGatewayReminderSwitch(VibeGatewayEntity, SwitchEntity):
    """Enable/disable switch for a VibeGateway reminder."""

    _attr_icon = "mdi:bell-ring-outline"

    def __init__(self, coordinator: VibeGatewayCoordinator, reminder_id: str) -> None:
        super().__init__(coordinator)
        self._reminder_id = reminder_id
        self._attr_unique_id = f"{self._gateway_id}_reminders_{reminder_id}"

    @property
    def _rem(self) -> dict[str, Any]:
        return self._data.get("reminders", {}).get(self._reminder_id, {})

    @property
    def name(self) -> str:
        mapped = self._data.get("reminder_devices", {}).get(self._reminder_id) or []
        label = (
            self.coordinator.get_device_label(mapped[0].get("device_id"))
            if mapped
            else self._reminder_id[-6:]
        )
        duration = self._rem.get("duration", "")
        return f"Reminder {label} ({duration})"

    @property
    def device_info(self):
        from .entity import hub_device_info

        return hub_device_info(self.coordinator)

    @property
    def available(self) -> bool:
        return super().available and self._reminder_id in self._data.get(
            "reminders", {}
        )

    @property
    def is_on(self) -> bool:
        return _is_on_flag(self._rem.get("enable"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "reminder_id": self._reminder_id,
            "type": self._rem.get("type"),
            "duration": self._rem.get("duration"),
            "notification": _is_on_flag(self._rem.get("notification")),
            "trigger_once": _is_on_flag(self._rem.get("trigger_once")),
            "last_update_time": self._rem.get("last_update_time"),
            "devices": self._data.get("reminder_devices", {}).get(self._reminder_id, []),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_reminder(self._reminder_id, True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_reminder(self._reminder_id, False)
        await self.coordinator.async_request_refresh()


class VibeGatewayMotionArmedSwitch(VibeGatewayEntity, SwitchEntity):
    """Arm/disarm switch for a motion sensor."""

    _attr_name = "Armed"
    _attr_icon = "mdi:shield-home-outline"

    def __init__(self, coordinator: VibeGatewayCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{device_id}_armed"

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
        return _is_on_flag(self._motion.get("armed"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_motion_sensor(
            self._device_id, armed=True
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_motion_sensor(
            self._device_id, armed=False
        )
        await self.coordinator.async_request_refresh()


class VibeGatewayBellSwitch(VibeGatewayEntity, SwitchEntity):
    """Notification toggle for a VibeGateway bell."""

    _attr_name = "Notifications"
    _attr_icon = "mdi:doorbell"

    def __init__(self, coordinator: VibeGatewayCoordinator, bell_id: str) -> None:
        super().__init__(coordinator)
        self._bell_id = bell_id
        self._attr_unique_id = f"{self._gateway_id}_sensors_{bell_id}_bell"

    @property
    def _sensor(self) -> dict[str, Any]:
        return self._data.get("sensors", {}).get(self._bell_id, {})

    @property
    def _bell(self) -> dict[str, Any]:
        return self._data.get("bells", {}).get(self._bell_id, {})

    @property
    def device_info(self):
        return device_device_info(
            self.coordinator, self._bell_id, self._sensor, fallback_model="bell"
        )

    @property
    def is_on(self) -> bool:
        return _is_on_flag(self._bell.get("is_notification_enabled"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_bell(
            self._bell_id, True, muted_until="0000-00-00 00:00:00"
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_bell(
            self._bell_id, False, muted_until="2099-12-31 23:59:59"
        )
        await self.coordinator.async_request_refresh()
