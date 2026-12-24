"""Domain service actions covering the entire VibeGateway REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import VibeGatewayError
from .mqtt_client import VibeGatewayMqttError
from .const import (
    ALL_SERVICES,
    DAYS_OF_WEEK,
    DOMAIN,
    INTENSITY_MAX,
    INTENSITY_UNCHANGED,
    MOTION_SENSITIVITIES,
    RGBW_MODES,
    SERVICE_ACTIVATE_SCENE,
    SERVICE_ADD_DEVICE,
    SERVICE_ADD_REMOTE_KEY,
    SERVICE_ADD_WIFI_DEVICE,
    SERVICE_BLINK_LED,
    SERVICE_CANCEL_DEVICE_SCAN,
    SERVICE_CHANGE_MASTER_PASSWORD,
    SERVICE_CONFIGURE_MOTION_SENSOR,
    SERVICE_CONTROL_DEVICE,
    SERVICE_CONTROL_WIFI_DEVICE,
    SERVICE_CREATE_ROOM,
    SERVICE_CREATE_SCENE,
    SERVICE_DELETE_CAMERA,
    SERVICE_DELETE_DEVICE,
    SERVICE_DELETE_IR_EMITTER,
    SERVICE_DELETE_REMINDER,
    SERVICE_DELETE_REMOTE,
    SERVICE_DELETE_RESTRICTED_ACCESS,
    SERVICE_DELETE_ROOM,
    SERVICE_DELETE_ROOM_TEMPERATURE_PROFILE,
    SERVICE_DELETE_SCANNED_DEVICE,
    SERVICE_DELETE_SCENE,
    SERVICE_DELETE_SCHEDULE,
    SERVICE_DELETE_TEMPERATURE_PROFILE,
    SERVICE_DELETE_WIFI_DEVICE,
    SERVICE_FREEZE_DEVICE,
    SERVICE_FREEZE_WIFI_DEVICE,
    SERVICE_GET_IR_CATALOG,
    SERVICE_GET_RSSI,
    SERVICE_GET_TIME,
    SERVICE_LIST_OTA,
    SERVICE_POLL_SCANNED_DEVICES,
    SERVICE_RENAME_ENTITY,
    SERVICE_SAVE_CAMERA,
    SERVICE_SAVE_IR_ACTION,
    SERVICE_SAVE_IR_EMITTER,
    SERVICE_SAVE_REMINDER,
    SERVICE_SAVE_RESTRICTED_ACCESS,
    SERVICE_SAVE_ROOM_TEMPERATURE_PROFILE,
    SERVICE_SAVE_SCHEDULE,
    SERVICE_SAVE_TEMPERATURE_PROFILE,
    SERVICE_SCAN_DEVICES,
    SERVICE_SCAN_WIFI_DEVICE,
    SERVICE_SEND_OTA,
    SERVICE_SET_BELL,
    SERVICE_SET_REMINDER,
    SERVICE_SET_REMOTE_KEY,
    SERVICE_SET_RGBW,
    SERVICE_SET_ROOM_NIGHT_MODE,
    SERVICE_SET_ROOM_STATE,
    SERVICE_SET_ROOM_TEMPERATURE,
    SERVICE_SET_SCHEDULE,
    SERVICE_SET_TIME,
    SERVICE_SWITCH_OFF_VALVE,
    SERVICE_SYNC,
    SERVICE_SYNC_CAMERA_BELL,
    SERVICE_TRANSFER_DEVICES,
    SERVICE_UNLINK_CAMERA,
    SERVICE_UPDATE_DEVICE,
    SERVICE_UPDATE_ROOM,
    SERVICE_UPDATE_SCENE,
    VALID_DEVICE_STATES,
    WIFI_DEVICE_TYPES,
    expand_device_channels,
)

ENTRY_FIELD = {vol.Optional("entry_id"): cv.string}


def _get_entry(hass: HomeAssistant, entry_id: str | None = None):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("No loaded VibeGateway integration entry found")
    if entry_id:
        for entry in entries:
            if entry.entry_id == entry_id or entry.data.get("gateway_id") == entry_id:
                return entry
        raise ServiceValidationError(f"Unknown VibeGateway entry_id: {entry_id}")
    return entries[0]


async def _run_api(coro) -> dict[str, Any]:
    try:
        return await coro
    except (VibeGatewayError, VibeGatewayMqttError) as err:
        raise HomeAssistantError(str(err)) from err


def _register(
    hass: HomeAssistant,
    service: str,
    handler,
    schema_dict: dict[Any, Any],
) -> None:
    hass.services.async_register(
        DOMAIN,
        service,
        handler,
        schema=vol.Schema({**ENTRY_FIELD, **schema_dict}),
        supports_response=SupportsResponse.OPTIONAL,
    )


async def async_setup_services(hass: HomeAssistant) -> None:
    """Register all VibeGateway domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SYNC):
        return

    # ------------------------------------------------------------------
    # Gateway
    # ------------------------------------------------------------------

    async def handle_sync(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        await entry.runtime_data.async_refresh()
        return {"status": True, "gateway_id": entry.runtime_data.gateway_id}

    async def handle_blink_led(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.async_blink_led(
                call.data["blink_status"], call.data["blink_time"]
            )
        )

    async def handle_get_time(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(entry.runtime_data.client.async_get_gateway_time())

    async def handle_set_time(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        dt_str = call.data.get("datetime") or datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        res = await _run_api(
            entry.runtime_data.client.async_update_gateway_time(dt_str)
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_rename_entity(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_rename_entity(
                call.data["entity_type"], call.data["type_id"], call.data["name"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_change_master_password(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_change_master_password(
                call.data["master_password"],
                master_id=call.data.get("master_id"),
                gateway_name=call.data.get("gateway_name"),
            )
        )

    async def handle_list_ota(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(entry.runtime_data.client.async_list_ota())

    async def handle_send_ota(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_send_ota(
                call.data["wifi_ssid"],
                call.data["wifi_password"],
                device_id=call.data.get("device_id"),
                gateway_id=call.data.get("gateway_id"),
            )
        )

    async def handle_get_rssi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        rows = await _run_api(entry.runtime_data.client.async_get_rssi())
        await entry.runtime_data.async_request_refresh()
        return {"status": True, "rssi_data": rows}

    # ------------------------------------------------------------------
    # Rooms
    # ------------------------------------------------------------------

    async def handle_create_room(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_room(call.data["room_name"], "-1")
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_update_room(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_room(
                call.data["room_name"], call.data["room_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_room(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_room(call.data["room_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_room_state(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.async_set_room_state(
                call.data["room_id"], call.data["room_state"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_room_night_mode(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.async_set_room_night_mode(
                call.data["room_id"], call.data["room_night_mode"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # ------------------------------------------------------------------
    # Devices (RF/serial/ESP-NOW/RGBW)
    # ------------------------------------------------------------------

    async def handle_scan_devices(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        room_id = call.data["room_id"]
        res = await _run_api(
            entry.runtime_data.async_search_devices(
                room_id, is_progress=call.data.get("is_progress", False)
            )
        )
        entry.runtime_data.set_scan_state(True, room_id)
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_poll_scanned(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        room_id = call.data.get("room_id")
        if not room_id:
            rooms = entry.runtime_data.data.get("rooms", {})
            room_id = ",".join(rooms.keys())
        devices = await _run_api(
            entry.runtime_data.client.async_poll_scanned_devices(room_id)
        )
        return {"status": True, "device_data": devices}

    async def handle_cancel_scan(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(entry.runtime_data.async_cancel_device_scan())
        entry.runtime_data.set_scan_state(False)
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_add_device(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        coordinator = entry.runtime_data
        device_id = call.data["device_id"]
        device_name = call.data.get("device_name", "")
        action_type = call.data.get("action_type", 1)
        action_id = call.data.get("action_id")
        expand_channels = call.data.get("expand_channels", True)
        channel_names = call.data.get("channel_names")

        if expand_channels and int(action_type) == 1 and not action_id:
            device_type = (
                call.data.get("device_type")
                or coordinator.get_scanned_device_type(device_id)
            )
            channels = expand_device_channels(device_id, device_type)
            if len(channels) > 1 or channel_names:
                results = await _run_api(
                    coordinator.async_add_device_channels(
                        scanned_device_id=device_id,
                        device_type=device_type,
                        channel_names=channel_names,
                        base_name=device_name,
                    )
                )
                coordinator.set_scan_state(False)
                await coordinator.async_request_refresh()
                return {
                    "status": True,
                    "device_ids": channels,
                    "results": results,
                }

        res = await _run_api(
            coordinator.async_add_device(
                device_id=device_id,
                device_name=device_name,
                action_type=action_type,
                action_id=action_id,
            )
        )
        coordinator.set_scan_state(False)
        await coordinator.async_request_refresh()
        return res

    async def handle_delete_scanned(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.async_delete_scanned_device(
                call.data["device_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_control_device(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.async_control_device(
                call.data["device_id"],
                call.data["device_state"],
                call.data.get("device_intensity", INTENSITY_UNCHANGED),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_update_device(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_update_device(
                device_id=call.data["device_id"],
                room_id=call.data["room_id"],
                device_state=call.data["device_state"],
                device_name=call.data.get("device_name", ""),
                device_type=call.data.get("device_type", ""),
                device_intensity=call.data.get("device_intensity", INTENSITY_UNCHANGED),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_freeze_device(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_device_frozen(
                call.data["device_id"], call.data["frozen"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_transfer_devices(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_transfer_devices(
                call.data["room_id"], call.data["device_ids"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_device(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_device(call.data["device_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_rgbw(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_rgbw(
                call.data["device_id"],
                rgbw_state=call.data.get("rgbw_state"),
                rgbw_mode=call.data.get("rgbw_mode"),
                red_intensity=call.data.get("red_intensity"),
                green_intensity=call.data.get("green_intensity"),
                blue_intensity=call.data.get("blue_intensity"),
                white_intensity=call.data.get("white_intensity"),
                rgbw_speed=call.data.get("rgbw_speed"),
                brightness=call.data.get("brightness"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_room_temperature(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_set_room_temperature(
                call.data["room_id"],
                call.data["device_id"],
                call.data["assoc_device_id"],
                call.data["room_intensity"],
            )
        )

    # ------------------------------------------------------------------
    # Wi-Fi Devices
    # ------------------------------------------------------------------

    async def handle_scan_wifi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_scan_wifi_device(call.data["device_key"])
        )

    async def handle_add_wifi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_add_wifi_device(
                call.data["wifi_device_id"],
                call.data["wifi_device_name"],
                call.data["wifi_device_type"],
                call.data["room_id"],
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_control_wifi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_change_wifi_device(
                call.data["wifi_device_id"],
                state=call.data.get("state", "on"),
                speed=call.data.get("speed"),
                direction=call.data.get("direction"),
                intensity=call.data.get("intensity"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_freeze_wifi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_wifi_device_frozen(
                call.data["wifi_device_id"], call.data["frozen"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_wifi(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_wifi_device(
                call.data["wifi_device_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # ------------------------------------------------------------------
    # Scenes
    # ------------------------------------------------------------------

    async def handle_create_scene(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_scene(
                call.data["room_id"], call.data["scene_name"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_activate_scene(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_scene(call.data["scene_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_update_scene(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_update_scene(
                scene_id=call.data["scene_id"],
                room_id=call.data["room_id"],
                devices=call.data.get("devices", []),
                scene_name=call.data.get("scene_name"),
                wifi_devices=call.data.get("wifi_devices", []),
                rgbw_devices=call.data.get("rgbw_devices", []),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_scene(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_scene(call.data["scene_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # ------------------------------------------------------------------
    # Schedules
    # ------------------------------------------------------------------

    async def handle_save_schedule(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        payload = {k: v for k, v in call.data.items() if k != "entry_id"}
        payload["schedule_set"] = 1 if payload.get("schedule_set", True) else 0
        for day in DAYS_OF_WEEK:
            if day in payload:
                payload[day] = 1 if payload[day] else 0
        res = await _run_api(entry.runtime_data.client.async_save_schedule(payload))
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_schedule(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_schedule(
                call.data["schedule_id"], call.data["enabled"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_schedule(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_schedule(call.data["schedule_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    async def handle_save_reminder(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_reminder(
                device_id=call.data["device_id"],
                reminder_duration=call.data["reminder_duration"],
                reminder_id=call.data.get("reminder_id", "-1"),
                reminder_notify=call.data.get("reminder_notify", True),
                reminder_set=call.data.get("reminder_set", True),
                trigger_once=call.data.get("trigger_once", False),
                device_state=call.data.get("device_state", "off"),
                device_intensity=call.data.get("device_intensity", 0),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_reminder(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_reminder(
                call.data["reminder_id"], call.data["enabled"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_reminder(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_reminder(call.data["reminder_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # ------------------------------------------------------------------
    # Sensors, Remotes, IR Emitters, Temperature, Cameras, Access
    # ------------------------------------------------------------------

    async def handle_switch_off_valve(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_switch_off_valve(call.data["device_id"])
        )

    async def handle_configure_motion_sensor(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_motion_sensor(
                call.data["device_id"],
                duration=call.data.get("duration"),
                retrigger=call.data.get("retrigger"),
                sensitivity=call.data.get("sensitivity"),
                armed=call.data.get("armed"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_bell(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_bell(
                call.data["bell_id"],
                call.data["is_notification_enabled"],
                call.data.get("muted_until", "0000-00-00 00:00:00"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_set_remote_key(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_set_remote_key(
                call.data["remote_id"], call.data["device_id"], call.data["remote_key"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_add_remote_key(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_add_remote_key(
                call.data["remote_id"],
                call.data["remote_key"],
                device_id=call.data.get("device_id"),
                scene_id=call.data.get("scene_id"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_remote(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_remote(call.data["device_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_get_ir_catalog(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        dtype = call.data.get("device_type")
        brand = call.data.get("brand")
        if dtype and brand:
            return await _run_api(
                entry.runtime_data.client.async_get_ir_models(dtype, brand)
            )
        if dtype:
            return await _run_api(entry.runtime_data.client.async_get_ir_brands(dtype))
        return await _run_api(entry.runtime_data.client.async_get_ir_types())

    async def handle_save_ir_emitter(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_ir_emitter(
                device_id=call.data["device_id"],
                device_type=call.data["device_type"],
                brand=call.data["brand"],
                model=call.data["model"],
                associated_device_id=call.data.get("associated_device_id"),
                add_virtual_device=call.data.get("add_virtual_device", False),
                virtual_device_name=call.data.get("virtual_device_name"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_save_ir_action(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        return await _run_api(
            entry.runtime_data.client.async_save_ir_action(
                call.data["ir_device_id"],
                call.data["ir_asso_device_id"],
                call.data["ir_action"],
            )
        )

    async def handle_delete_ir_emitter(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_ir_emitter(
                call.data["device_id"], call.data["associated_device_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_save_temp_profile(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        payload = {k: v for k, v in call.data.items() if k != "entry_id"}
        res = await _run_api(
            entry.runtime_data.client.async_save_temperature_profile(payload)
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_temp_profile(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_temperature_profile(
                call.data["temperature_profile_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_save_room_temp_profile(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_room_temp(
                call.data["room_id"], call.data["temperature_profile_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_room_temp_profile(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_room_temp(
                call.data["temperature_profile_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_save_camera(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_camera(
                call.data["camera_name"],
                call.data["camera_username"],
                call.data.get("camera_id", ""),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_camera(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_camera(call.data["camera_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_sync_camera_bell(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_sync_camera_bell(
                call.data["bell_id"],
                camera_id=call.data.get("camera_id"),
                is_notification_enabled=call.data.get("is_notification_enabled"),
                muted_until=call.data.get("muted_until"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_unlink_camera(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_unlink_camera(call.data["bell_id"])
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_save_restricted_access(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_save_restricted_access(
                call.data["room_id"],
                call.data["room_password"],
                call.data.get("password_id", "-1"),
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    async def handle_delete_restricted_access(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call.data.get("entry_id"))
        res = await _run_api(
            entry.runtime_data.client.async_delete_restricted_access(
                call.data["password_id"]
            )
        )
        await entry.runtime_data.async_request_refresh()
        return res

    # Register all services
    _register(hass, SERVICE_SYNC, handle_sync, {})
    _register(
        hass,
        SERVICE_BLINK_LED,
        handle_blink_led,
        {
            vol.Optional("blink_status", default="on"): vol.In(["on", "off"]),
            vol.Optional("blink_time", default=5): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=60)
            ),
        },
    )
    _register(hass, SERVICE_GET_TIME, handle_get_time, {})
    _register(
        hass, SERVICE_SET_TIME, handle_set_time, {vol.Optional("datetime"): cv.string}
    )
    _register(
        hass,
        SERVICE_RENAME_ENTITY,
        handle_rename_entity,
        {
            vol.Required("entity_type"): vol.In(
                ["room", "device", "wifi_device", "scene", "sensor", "remote"]
            ),
            vol.Required("type_id"): cv.string,
            vol.Required("name"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_CHANGE_MASTER_PASSWORD,
        handle_change_master_password,
        {
            vol.Required("master_password"): cv.string,
            vol.Optional("master_id"): cv.string,
            vol.Optional("gateway_name"): cv.string,
        },
    )
    _register(hass, SERVICE_LIST_OTA, handle_list_ota, {})
    _register(
        hass,
        SERVICE_SEND_OTA,
        handle_send_ota,
        {
            vol.Required("wifi_ssid"): cv.string,
            vol.Required("wifi_password"): cv.string,
            vol.Optional("device_id"): cv.string,
            vol.Optional("gateway_id"): cv.string,
        },
    )
    _register(hass, SERVICE_GET_RSSI, handle_get_rssi, {})

    # Rooms
    _register(
        hass, SERVICE_CREATE_ROOM, handle_create_room, {vol.Required("room_name"): cv.string}
    )
    _register(
        hass,
        SERVICE_UPDATE_ROOM,
        handle_update_room,
        {vol.Required("room_id"): cv.string, vol.Required("room_name"): cv.string},
    )
    _register(
        hass, SERVICE_DELETE_ROOM, handle_delete_room, {vol.Required("room_id"): cv.string}
    )
    _register(
        hass,
        SERVICE_SET_ROOM_STATE,
        handle_set_room_state,
        {
            vol.Required("room_id"): cv.string,
            vol.Required("room_state"): vol.In(["on", "off"]),
        },
    )
    _register(
        hass,
        SERVICE_SET_ROOM_NIGHT_MODE,
        handle_set_room_night_mode,
        {
            vol.Required("room_id"): cv.string,
            vol.Required("room_night_mode"): vol.In(["on", "off"]),
        },
    )

    # Devices
    _register(
        hass,
        SERVICE_SCAN_DEVICES,
        handle_scan_devices,
        {
            vol.Required("room_id"): cv.string,
            vol.Optional("is_progress", default=False): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_POLL_SCANNED_DEVICES,
        handle_poll_scanned,
        {vol.Optional("room_id"): cv.string},
    )
    _register(hass, SERVICE_CANCEL_DEVICE_SCAN, handle_cancel_scan, {})
    _register(
        hass,
        SERVICE_ADD_DEVICE,
        handle_add_device,
        {
            vol.Required("device_id"): cv.string,
            vol.Optional("device_name", default=""): cv.string,
            vol.Optional("device_type"): cv.string,
            vol.Optional("channel_names"): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional("expand_channels", default=True): cv.boolean,
            vol.Optional("action_type", default=1): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=4)
            ),
            vol.Optional("action_id"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_SCANNED_DEVICE,
        handle_delete_scanned,
        {vol.Required("device_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_CONTROL_DEVICE,
        handle_control_device,
        {
            vol.Required("device_id"): cv.string,
            vol.Required("device_state"): vol.In(VALID_DEVICE_STATES),
            vol.Optional("device_intensity", default=INTENSITY_UNCHANGED): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
        },
    )
    _register(
        hass,
        SERVICE_UPDATE_DEVICE,
        handle_update_device,
        {
            vol.Required("device_id"): cv.string,
            vol.Required("room_id"): cv.string,
            vol.Required("device_state"): vol.In(VALID_DEVICE_STATES),
            vol.Optional("device_name", default=""): cv.string,
            vol.Optional("device_type", default=""): cv.string,
            vol.Optional("device_intensity", default=INTENSITY_UNCHANGED): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
        },
    )
    _register(
        hass,
        SERVICE_FREEZE_DEVICE,
        handle_freeze_device,
        {
            vol.Required("device_id"): cv.string,
            vol.Required("frozen"): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_TRANSFER_DEVICES,
        handle_transfer_devices,
        {
            vol.Required("room_id"): cv.string,
            vol.Required("device_ids"): vol.All(cv.ensure_list, [cv.string]),
        },
    )
    _register(
        hass,
        SERVICE_DELETE_DEVICE,
        handle_delete_device,
        {vol.Required("device_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_SET_RGBW,
        handle_set_rgbw,
        {
            vol.Required("device_id"): cv.string,
            vol.Optional("rgbw_state"): vol.In(["on", "off"]),
            vol.Optional("rgbw_mode"): vol.In(RGBW_MODES),
            vol.Optional("red_intensity"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("green_intensity"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("blue_intensity"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("white_intensity"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("rgbw_speed"): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=5)
            ),
            vol.Optional("brightness"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=INTENSITY_MAX)
            ),
        },
    )
    _register(
        hass,
        SERVICE_SET_ROOM_TEMPERATURE,
        handle_set_room_temperature,
        {
            vol.Required("room_id"): cv.string,
            vol.Required("device_id"): cv.string,
            vol.Required("assoc_device_id"): cv.string,
            vol.Required("room_intensity"): vol.Coerce(int),
        },
    )

    # Wi-Fi Devices
    _register(
        hass,
        SERVICE_SCAN_WIFI_DEVICE,
        handle_scan_wifi,
        {vol.Required("device_key"): cv.string},
    )
    _register(
        hass,
        SERVICE_ADD_WIFI_DEVICE,
        handle_add_wifi,
        {
            vol.Required("wifi_device_id"): cv.string,
            vol.Required("wifi_device_name"): cv.string,
            vol.Required("wifi_device_type"): vol.In(WIFI_DEVICE_TYPES),
            vol.Required("room_id"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_CONTROL_WIFI_DEVICE,
        handle_control_wifi,
        {
            vol.Required("wifi_device_id"): cv.string,
            vol.Optional("state", default="on"): vol.In(["on", "off"]),
            vol.Optional("speed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=15)),
            vol.Optional("direction"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1)),
            vol.Optional("intensity"): vol.All(vol.Coerce(int), vol.Range(min=0, max=3)),
        },
    )
    _register(
        hass,
        SERVICE_FREEZE_WIFI_DEVICE,
        handle_freeze_wifi,
        {
            vol.Required("wifi_device_id"): cv.string,
            vol.Required("frozen"): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_WIFI_DEVICE,
        handle_delete_wifi,
        {vol.Required("wifi_device_id"): cv.string},
    )

    # Scenes
    _register(
        hass,
        SERVICE_CREATE_SCENE,
        handle_create_scene,
        {vol.Required("room_id"): cv.string, vol.Required("scene_name"): cv.string},
    )
    _register(
        hass,
        SERVICE_ACTIVATE_SCENE,
        handle_activate_scene,
        {vol.Required("scene_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_UPDATE_SCENE,
        handle_update_scene,
        {
            vol.Required("scene_id"): cv.string,
            vol.Required("room_id"): cv.string,
            vol.Optional("scene_name"): cv.string,
            vol.Optional("devices", default=[]): list,
            vol.Optional("wifi_devices", default=[]): list,
            vol.Optional("rgbw_devices", default=[]): list,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_SCENE,
        handle_delete_scene,
        {vol.Required("scene_id"): cv.string},
    )

    # Schedules
    schedule_schema: dict[Any, Any] = {
        vol.Optional("schedule_id", default="-1"): cv.string,
        vol.Optional("device_id"): cv.string,
        vol.Optional("scene_id"): cv.string,
        vol.Optional("wifi_device_id"): cv.string,
        vol.Optional("wifi_device_attributes"): dict,
        vol.Optional("rgbw_device_id"): cv.string,
        vol.Optional("rgbw_mode"): vol.In(RGBW_MODES),
        vol.Optional("rgbw_speed"): vol.Coerce(int),
        vol.Optional("red_intensity"): vol.Coerce(int),
        vol.Optional("green_intensity"): vol.Coerce(int),
        vol.Optional("blue_intensity"): vol.Coerce(int),
        vol.Optional("white_intensity"): vol.Coerce(int),
        vol.Optional("motion_sensor_id"): cv.string,
        vol.Optional("motion_sensor_armed"): vol.Coerce(int),
        vol.Optional("schedule_motion_disabled"): vol.Coerce(int),
        vol.Optional("temperature_profile_id"): cv.string,
        vol.Optional("room_id"): cv.string,
        vol.Required("start_time"): cv.string,
        vol.Optional("duration", default="00:00:00"): cv.string,
        vol.Optional("schedule_set", default=True): cv.boolean,
        vol.Optional("device_state"): vol.In(VALID_DEVICE_STATES),
        vol.Optional("device_intensity", default=INTENSITY_UNCHANGED): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=255)
        ),
    }
    for day in DAYS_OF_WEEK:
        schedule_schema[vol.Optional(day, default=False)] = cv.boolean
    _register(hass, SERVICE_SAVE_SCHEDULE, handle_save_schedule, schedule_schema)
    _register(
        hass,
        SERVICE_SET_SCHEDULE,
        handle_set_schedule,
        {
            vol.Required("schedule_id"): cv.string,
            vol.Required("enabled"): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_SCHEDULE,
        handle_delete_schedule,
        {vol.Required("schedule_id"): cv.string},
    )

    # Reminders
    _register(
        hass,
        SERVICE_SAVE_REMINDER,
        handle_save_reminder,
        {
            vol.Optional("reminder_id", default="-1"): cv.string,
            vol.Required("device_id"): cv.string,
            vol.Required("reminder_duration"): cv.string,
            vol.Optional("reminder_notify", default=True): cv.boolean,
            vol.Optional("reminder_set", default=True): cv.boolean,
            vol.Optional("trigger_once", default=False): cv.boolean,
            vol.Optional("device_state", default="off"): vol.In(VALID_DEVICE_STATES),
            vol.Optional("device_intensity", default=0): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
        },
    )
    _register(
        hass,
        SERVICE_SET_REMINDER,
        handle_set_reminder,
        {
            vol.Required("reminder_id"): cv.string,
            vol.Required("enabled"): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_REMINDER,
        handle_delete_reminder,
        {vol.Required("reminder_id"): cv.string},
    )

    # Sensors / Remotes / IR / Temperature / Cameras / Restricted
    _register(
        hass,
        SERVICE_SWITCH_OFF_VALVE,
        handle_switch_off_valve,
        {vol.Required("device_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_CONFIGURE_MOTION_SENSOR,
        handle_configure_motion_sensor,
        {
            vol.Required("device_id"): cv.string,
            vol.Optional("duration"): cv.string,
            vol.Optional("retrigger"): cv.boolean,
            vol.Optional("sensitivity"): vol.In(MOTION_SENSITIVITIES),
            vol.Optional("armed"): cv.boolean,
        },
    )
    _register(
        hass,
        SERVICE_SET_BELL,
        handle_set_bell,
        {
            vol.Required("bell_id"): cv.string,
            vol.Required("is_notification_enabled"): cv.boolean,
            vol.Optional("muted_until", default="0000-00-00 00:00:00"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_SET_REMOTE_KEY,
        handle_set_remote_key,
        {
            vol.Required("remote_id"): cv.string,
            vol.Required("device_id"): cv.string,
            vol.Required("remote_key"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_ADD_REMOTE_KEY,
        handle_add_remote_key,
        {
            vol.Required("remote_id"): cv.string,
            vol.Required("remote_key"): cv.string,
            vol.Optional("device_id"): cv.string,
            vol.Optional("scene_id"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_REMOTE,
        handle_delete_remote,
        {vol.Required("device_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_GET_IR_CATALOG,
        handle_get_ir_catalog,
        {
            vol.Optional("device_type"): cv.string,
            vol.Optional("brand"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_SAVE_IR_EMITTER,
        handle_save_ir_emitter,
        {
            vol.Required("device_id"): cv.string,
            vol.Required("device_type"): cv.string,
            vol.Required("brand"): cv.string,
            vol.Required("model"): cv.string,
            vol.Optional("associated_device_id"): cv.string,
            vol.Optional("add_virtual_device", default=False): cv.boolean,
            vol.Optional("virtual_device_name"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_SAVE_IR_ACTION,
        handle_save_ir_action,
        {
            vol.Required("ir_device_id"): cv.string,
            vol.Required("ir_asso_device_id"): cv.string,
            vol.Required("ir_action"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_IR_EMITTER,
        handle_delete_ir_emitter,
        {
            vol.Required("device_id"): cv.string,
            vol.Required("associated_device_id"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_SAVE_TEMPERATURE_PROFILE,
        handle_save_temp_profile,
        {
            vol.Optional("temperature_profile_id", default="-1"): cv.string,
            vol.Required("temperature_profile_name"): cv.string,
            vol.Required("profile_temperature"): vol.Coerce(float),
            vol.Optional("temperature_profile_fan_speed", default=0): vol.Coerce(int),
        },
    )
    _register(
        hass,
        SERVICE_DELETE_TEMPERATURE_PROFILE,
        handle_delete_temp_profile,
        {vol.Required("temperature_profile_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_SAVE_ROOM_TEMPERATURE_PROFILE,
        handle_save_room_temp_profile,
        {
            vol.Required("room_id"): cv.string,
            vol.Required("temperature_profile_id"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_ROOM_TEMPERATURE_PROFILE,
        handle_delete_room_temp_profile,
        {vol.Required("temperature_profile_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_SAVE_CAMERA,
        handle_save_camera,
        {
            vol.Optional("camera_id", default=""): cv.string,
            vol.Required("camera_name"): cv.string,
            vol.Required("camera_username"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_CAMERA,
        handle_delete_camera,
        {vol.Required("camera_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_SYNC_CAMERA_BELL,
        handle_sync_camera_bell,
        {
            vol.Required("bell_id"): cv.string,
            vol.Optional("camera_id"): cv.string,
            vol.Optional("is_notification_enabled"): cv.boolean,
            vol.Optional("muted_until"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_UNLINK_CAMERA,
        handle_unlink_camera,
        {vol.Required("bell_id"): cv.string},
    )
    _register(
        hass,
        SERVICE_SAVE_RESTRICTED_ACCESS,
        handle_save_restricted_access,
        {
            vol.Optional("password_id", default="-1"): cv.string,
            vol.Required("room_id"): cv.string,
            vol.Required("room_password"): cv.string,
        },
    )
    _register(
        hass,
        SERVICE_DELETE_RESTRICTED_ACCESS,
        handle_delete_restricted_access,
        {vol.Required("password_id"): cv.string},
    )


async def async_unload_services(hass: HomeAssistant) -> None:
    """Remove all VibeGateway services when the last config entry unloads."""
    for srv in ALL_SERVICES:
        if hass.services.has_service(DOMAIN, srv):
            hass.services.async_remove(DOMAIN, srv)
