"""DataUpdateCoordinator for VibeGateway (MQTT-first commands + push + REST poll)."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    VibeGatewayApiClient,
    VibeGatewayAuthError,
    VibeGatewayError,
)
from .const import (
    COVER_DEVICE_TYPES,
    DIMMER_DEVICE_TYPES,
    DOMAIN,
    FAN_DEVICE_TYPES,
    GAS_SENSOR_TYPES,
    INTENSITY_MAX,
    INTENSITY_UNCHANGED,
    REMOTE_DEVICE_NONE,
    RGBW_DEVICE_TYPES,
    SCENE_SELECTOR_BUTTONS,
    SCENE_SELECTOR_TYPES,
    SWITCH_DEVICE_TYPES,
    build_default_channel_names,
    expand_device_channels,
    is_home_room_id,
    is_valid_user_uuid,
)
from .mqtt_client import VibeGatewayMqttClient, VibeGatewayMqttError

_LOGGER = logging.getLogger(__name__)


def scale_vibe_to_ha(value: Any, dst_max: int = 255) -> int:
    """Convert VibeGateway intensity (0-50) to Home Assistant scale."""
    try:
        raw = int(value)
    except (TypeError, ValueError):
        return 0
    if raw <= 0:
        return 0
    if raw >= INTENSITY_MAX:
        return dst_max
    return round(raw * dst_max / INTENSITY_MAX)


def scale_ha_to_vibe(value: int | float, src_max: int = 255) -> int:
    """Convert Home Assistant brightness/percentage to VibeGateway intensity (0-50)."""
    if value <= 0:
        return 0
    if value >= src_max:
        return INTENSITY_MAX
    return max(0, min(INTENSITY_MAX, round(value * INTENSITY_MAX / src_max)))


def pick_cli_user_uuid(users: Any, preferred: str = "") -> str:
    """Pick a valid 36-char UUID from VibeGateway's users list.

    VibeGateway's C++ binaries (moddevice, adddevice, modroom, setscene) throw
    InvalidArgumentException('User ID') unless ``-u`` is exactly 36 characters.
    """
    if is_valid_user_uuid(preferred):
        return preferred
    if not isinstance(users, list):
        return ""
    admin_candidates: list[str] = []
    other_candidates: list[str] = []
    for row in users:
        if not isinstance(row, dict):
            continue
        uid = str(row.get("user_id", "")).strip()
        if not is_valid_user_uuid(uid):
            continue
        if str(row.get("user_role", "")).lower() == "admin":
            admin_candidates.append(uid)
        else:
            other_candidates.append(uid)
    if admin_candidates:
        return admin_candidates[0]
    if other_candidates:
        return other_candidates[0]
    return ""


def _index_by(rows: Any, key: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        return result
    for row in rows:
        if isinstance(row, dict) and row.get(key) not in (None, ""):
            result[str(row[key])] = row
    return result


def _group_by(rows: Any, key: str) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(rows, list):
        return result
    for row in rows:
        if isinstance(row, dict) and row.get(key) not in (None, ""):
            result.setdefault(str(row[key]), []).append(row)
    return result


def normalize_snapshot(
    server_info: dict[str, Any],
    server_data: dict[str, Any],
    *,
    rssi_rows: list[dict[str, Any]] | None = None,
    gateway_time: str | None = None,
    scanned_devices: list[dict[str, Any]] | None = None,
    scan_active: bool = False,
    scan_room_id: str | None = None,
    mqtt_connected: bool = False,
    gateway_mqtt_online: bool | None = None,
) -> dict[str, Any]:
    """Normalize raw VibeGateway poll response into indexed dicts."""
    rooms = _index_by(server_data.get("rooms"), "room_id")
    devices = _index_by(server_data.get("devices"), "device_id")
    rgbw = _index_by(server_data.get("rgbw"), "device_id")
    wifi_devices = _index_by(server_data.get("wifi_devices"), "wifi_device_id")
    sensors = _index_by(server_data.get("sensors"), "device_id")
    motion_sensors = _index_by(server_data.get("motion_sensors"), "device_id")
    motion_triggers = _group_by(server_data.get("motion_sensor_trigger"), "device_id")
    ir_emitters = _index_by(server_data.get("ir_emitters"), "device_id")
    bells = _index_by(server_data.get("bells"), "device_id")
    scenes = _index_by(server_data.get("scenes"), "scene_id")
    schedules = _index_by(server_data.get("schedules"), "schedule_id")
    reminders = _index_by(server_data.get("reminders"), "reminder_id")
    cameras = _index_by(server_data.get("cameras"), "camera_id")
    temp_profiles = _index_by(
        server_data.get("temperature_profiles"), "temperature_profile_id"
    )
    restricted = _index_by(
        server_data.get("restricted_access_passwords"), "password_id"
    )
    rssi = _index_by(rssi_rows or [], "device_addr")

    return {
        "gateway": server_info,
        "gateway_time": gateway_time,
        "rooms": rooms,
        "devices": devices,
        "rgbw": rgbw,
        "wifi_devices": wifi_devices,
        "sensors": sensors,
        "motion_sensors": motion_sensors,
        "motion_triggers": motion_triggers,
        "ir_emitters": ir_emitters,
        "bells": bells,
        "scenes": scenes,
        "scene_devices": _group_by(server_data.get("scene_device_mapping"), "scene_id"),
        "scene_wifi": _group_by(server_data.get("scene_wifi_mapping"), "scene_id"),
        "scene_rgbw": _group_by(server_data.get("scene_rgbw_mapping"), "scene_id"),
        "schedules": schedules,
        "schedule_devices": _group_by(
            server_data.get("schedule_device_mapping"), "schedule_id"
        ),
        "schedule_scenes": _group_by(
            server_data.get("schedule_scene_mapping"), "schedule_id"
        ),
        "schedule_wifi": _group_by(
            server_data.get("schedule_wifi_mapping"), "schedule_id"
        ),
        "schedule_rgbw": _group_by(
            server_data.get("schedule_rgbw_mapping"), "schedule_id"
        ),
        "schedule_motion": _group_by(
            server_data.get("schedule_motion_sensor_mapping"), "schedule_id"
        ),
        "schedule_temp": _group_by(
            server_data.get("schedule_temperature_mapping"), "schedule_id"
        ),
        "reminders": reminders,
        "reminder_devices": _group_by(
            server_data.get("reminder_device_mapping"), "reminder_id"
        ),
        "remote_devices": _group_by(
            server_data.get("remote_device_mapping"), "remote_id"
        ),
        "remote_scenes": _group_by(
            server_data.get("remote_scene_mapping"), "remote_id"
        ),
        "temperature_profiles": temp_profiles,
        "room_temperatures": _index_by(
            server_data.get("room_temperature_mapping"), "room_id"
        ),
        "cameras": cameras,
        "restricted_access": restricted,
        "users": server_data.get("users") or [],
        "rssi": rssi,
        "wifi_version_present": "wifi_devices" in server_data,
        "scanned_devices": list(scanned_devices or []),
        "scan_active": scan_active,
        "scan_room_id": scan_room_id,
        "mqtt_connected": mqtt_connected,
        "gateway_mqtt_online": gateway_mqtt_online,
    }


def merge_mqtt_state(
    current: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    """Merge a retained vibegateway_ha/<gw>/state payload into coordinator data."""
    updated = dict(current)
    if isinstance(payload.get("gateway"), dict):
        updated["gateway"] = {**updated.get("gateway", {}), **payload["gateway"]}
    if isinstance(payload.get("rooms"), list):
        updated["rooms"] = _index_by(payload["rooms"], "room_id")
    if isinstance(payload.get("devices"), list):
        updated["devices"] = _index_by(payload["devices"], "device_id")
    if isinstance(payload.get("scanned_devices"), list):
        updated["scanned_devices"] = list(payload["scanned_devices"])
    if isinstance(payload.get("users"), list):
        updated["users"] = payload["users"]
    return updated


def collect_valid_entity_unique_ids(
    gateway_id: str, data: dict[str, Any]
) -> set[str]:
    """Return the exact set of dynamic entity unique_ids valid for snapshot data."""
    prefix = f"{gateway_id}_"
    valid: set[str] = set()
    rgbw = data.get("rgbw", {})

    for dev_id, dev in data.get("devices", {}).items():
        dtype = str(dev.get("device_type", "")).strip()
        valid.add(f"{prefix}devices_{dev_id}_frozen")
        if dtype in (
            SWITCH_DEVICE_TYPES
            | DIMMER_DEVICE_TYPES
            | FAN_DEVICE_TYPES
            | COVER_DEVICE_TYPES
        ):
            valid.add(f"{prefix}devices_{dev_id}")
        if dtype in RGBW_DEVICE_TYPES or dev_id in rgbw:
            valid.add(f"{prefix}devices_{dev_id}")
            valid.add(f"{prefix}devices_{dev_id}_mode")
            valid.add(f"{prefix}devices_{dev_id}_speed")

    for wid, wdev in data.get("wifi_devices", {}).items():
        wtype = str(wdev.get("wifi_device_type", "")).strip().lower()
        valid.add(f"{prefix}wifi_devices_{wid}_frozen")
        if wtype == "switch":
            valid.add(f"{prefix}wifi_devices_{wid}")
        elif wtype == "vayu":
            valid.add(f"{prefix}wifi_devices_{wid}")
            valid.add(f"{prefix}wifi_devices_{wid}_led")

    for room_id in data.get("rooms", {}):
        valid.add(f"{prefix}rooms_{room_id}_power")
        valid.add(f"{prefix}rooms_{room_id}_night_mode")
        valid.add(f"{prefix}rooms_{room_id}_scan")

    for dev_id, sensor in data.get("sensors", {}).items():
        dtype = str(sensor.get("device_type", "")).strip()
        if dtype in GAS_SENSOR_TYPES:
            valid.add(f"{prefix}sensors_{dev_id}_gas")
            valid.add(f"{prefix}sensors_{dev_id}_valve")
        elif dtype in SCENE_SELECTOR_TYPES:
            for btn in SCENE_SELECTOR_BUTTONS:
                valid.add(f"{prefix}sensors_{dev_id}_{btn['key']}")

    for dev_id in data.get("motion_sensors", {}):
        valid.add(f"{prefix}sensors_{dev_id}_motion")
        valid.add(f"{prefix}sensors_{dev_id}_sensitivity")
        valid.add(f"{prefix}sensors_{dev_id}_armed")

    for dev_id in data.get("ir_emitters", {}):
        valid.add(f"{prefix}sensors_{dev_id}_temperature")
        valid.add(f"{prefix}sensors_{dev_id}_humidity")

    for bell_id in data.get("bells", {}):
        valid.add(f"{prefix}sensors_{bell_id}_bell")

    for scene_id in data.get("scenes", {}):
        valid.add(f"{prefix}scenes_{scene_id}")

    for sch_id in data.get("schedules", {}):
        valid.add(f"{prefix}schedules_{sch_id}")

    for rem_id in data.get("reminders", {}):
        valid.add(f"{prefix}reminders_{rem_id}")

    for addr in data.get("rssi", {}):
        valid.add(f"{prefix}rssi_{addr}_rssi_at_gateway")
        valid.add(f"{prefix}rssi_{addr}_rssi_from_gateway")

    return valid


def collect_valid_device_identifiers(
    gateway_id: str, data: dict[str, Any]
) -> set[tuple[str, str]]:
    """Return the exact set of device registry identifiers valid for snapshot data."""
    valid: set[tuple[str, str]] = {(DOMAIN, gateway_id)}

    for room_id in data.get("rooms", {}):
        valid.add((DOMAIN, f"room_{room_id}"))

    for dev_id in data.get("devices", {}):
        valid.add((DOMAIN, f"dev_{dev_id}"))

    for dev_id in data.get("motion_sensors", {}):
        valid.add((DOMAIN, f"dev_{dev_id}"))

    for dev_id in data.get("ir_emitters", {}):
        valid.add((DOMAIN, f"dev_{dev_id}"))

    for bell_id in data.get("bells", {}):
        valid.add((DOMAIN, f"dev_{bell_id}"))

    for dev_id, sensor in data.get("sensors", {}).items():
        dtype = str(sensor.get("device_type", "")).strip()
        if dtype in GAS_SENSOR_TYPES or dtype in SCENE_SELECTOR_TYPES:
            valid.add((DOMAIN, f"dev_{dev_id}"))

    for wid in data.get("wifi_devices", {}):
        valid.add((DOMAIN, f"wifi_{wid}"))

    for addr in data.get("rssi", {}):
        valid.add((DOMAIN, f"rssi_{addr}"))

    return valid


def _dynamic_unique_id_prefixes(gateway_id: str) -> tuple[str, ...]:
    prefix = f"{gateway_id}_"
    return (
        f"{prefix}devices_",
        f"{prefix}wifi_devices_",
        f"{prefix}rooms_",
        f"{prefix}sensors_",
        f"{prefix}scenes_",
        f"{prefix}schedules_",
        f"{prefix}reminders_",
        f"{prefix}rssi_",
    )


class VibeGatewayCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates REST polling, MQTT real-time updates, and MQTT-first control."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: VibeGatewayApiClient,
        entry_id: str,
        gateway_id: str,
        scan_interval_s: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{gateway_id}",
            update_interval=timedelta(seconds=scan_interval_s),
        )
        self.client = client
        self.entry_id = entry_id
        self.gateway_id = gateway_id
        self.hub_device_id: str | None = None
        self.mqtt_client: VibeGatewayMqttClient | None = None
        self._scan_active = False
        self._scan_room_id: str | None = None
        self._last_scanned: list[dict[str, Any]] = []
        self._rssi_fetch_ok = False
        self._logged_cli_uuid = False
        self._warned_no_cli_uuid = False

    def attach_mqtt(self, mqtt_client: VibeGatewayMqttClient | None) -> None:
        """Attach or detach the MQTT broker client."""
        self.mqtt_client = mqtt_client

    def handle_mqtt_state(self, payload: dict[str, Any]) -> None:
        """Handle real-time retained state pushed from vibegateway_ha/<gw>/state."""
        if not self.data:
            return
        self._ensure_cli_user_id(payload.get("users"))
        merged = merge_mqtt_state(self.data, payload)
        merged["mqtt_connected"] = bool(
            self.mqtt_client and self.mqtt_client.connected
        )
        merged["gateway_mqtt_online"] = (
            self.mqtt_client.gateway_online if self.mqtt_client else None
        )
        if isinstance(payload.get("scanned_devices"), list):
            self._last_scanned = list(payload["scanned_devices"])
        self._prune_deleted_entities(merged, rssi_fetch_ok=self._rssi_fetch_ok)
        self.async_set_updated_data(merged)

    def handle_mqtt_availability(self, online: bool) -> None:
        """Handle gateway/status/<gw> availability updates."""
        if not self.data:
            return
        updated = dict(self.data)
        updated["mqtt_connected"] = bool(
            self.mqtt_client and self.mqtt_client.connected
        )
        updated["gateway_mqtt_online"] = online
        self.async_set_updated_data(updated)

    def get_hub_device_id(self) -> str | None:
        """Return the device registry ID of the VibeGateway hub device."""
        if self.hub_device_id:
            return self.hub_device_id
        get_by_ident = getattr(dr, "async_get_device_id_by_identifier", None)
        if callable(get_by_ident):
            hub_id = get_by_ident(
                self.hass,
                (DOMAIN, self.gateway_id),
                config_entry_id=self.entry_id,
            )
            if hub_id:
                self.hub_device_id = hub_id
            return hub_id
        dev_reg = dr.async_get(self.hass)
        device = dev_reg.async_get_device(identifiers={(DOMAIN, self.gateway_id)})
        if device:
            self.hub_device_id = device.id
            return device.id
        return None

    def _ensure_cli_user_id(self, users: Any) -> None:
        """Ensure client.cli_user_id is a valid 36-char UUID for C++ binaries."""
        resolved = pick_cli_user_uuid(users, preferred=self.client.cli_user_id)
        if resolved:
            if resolved != self.client.cli_user_id:
                self.client.cli_user_id = resolved
                if not is_valid_user_uuid(self.client.user_id) and not self._logged_cli_uuid:
                    self._logged_cli_uuid = True
                    _LOGGER.warning(
                        "Configured user_id '%s' is not a 36-character UUID required by "
                        "VibeGateway's seriald/db_access binaries (moddevice/adddevice/modroom/setscene). "
                        "Automatically using valid UUID '%s' from the gateway users table.",
                        self.client.user_id,
                        resolved,
                    )
        elif (
            isinstance(users, list)
            and users
            and not is_valid_user_uuid(self.client.cli_user_id)
            and not self._warned_no_cli_uuid
        ):
            self._warned_no_cli_uuid = True
            _LOGGER.warning(
                "No 36-character UUID user found on gateway %s. Device control and scanning "
                "require a 36-char UUID user_id — re-authenticate in the integration settings "
                "with your gateway Master Password to register one automatically.",
                self.gateway_id,
            )

    @property
    def _mqtt_ready(self) -> bool:
        return bool(self.mqtt_client and self.mqtt_client.connected)

    async def _mqtt_or_rest(
        self,
        target: str,
        action: str,
        mqtt_data: dict[str, Any],
        rest_coro_factory,
    ) -> dict[str, Any]:
        """Execute command via MQTT broker first; fall back to REST if unavailable."""
        if self._mqtt_ready and self.mqtt_client is not None:
            payload = dict(mqtt_data)
            if is_valid_user_uuid(self.client.cli_user_id):
                payload.setdefault("user_id", self.client.cli_user_id)
            try:
                return await self.mqtt_client.async_send_command(
                    target, action, payload
                )
            except VibeGatewayMqttError as err:
                _LOGGER.warning(
                    "MQTT command %s.%s failed (%s); falling back to REST API",
                    target,
                    action,
                    err,
                )
        return await rest_coro_factory()

    # ------------------------------------------------------------------
    # High-level MQTT-first commands
    # ------------------------------------------------------------------

    async def async_control_device(
        self,
        device_id: str,
        device_state: str,
        device_intensity: int = INTENSITY_UNCHANGED,
    ) -> dict[str, Any]:
        """Control a device via MQTT (vibegateway_ha/<gw>/command) with REST fallback."""
        return await self._mqtt_or_rest(
            "device",
            "control",
            {
                "device_id": device_id,
                "device_state": device_state,
                "device_intensity": int(device_intensity),
            },
            lambda: self.client.async_change_device(
                device_id, device_state, device_intensity
            ),
        )

    async def async_set_room_state(
        self, room_id: str, room_state: str
    ) -> dict[str, Any]:
        """Set room power state via MQTT with REST fallback."""
        return await self._mqtt_or_rest(
            "room",
            "state",
            {"room_id": room_id, "room_state": room_state},
            lambda: self.client.async_set_room_state(room_id, room_state),
        )

    async def async_set_room_night_mode(
        self, room_id: str, room_night_mode: str
    ) -> dict[str, Any]:
        """Set room night mode via MQTT with REST fallback."""
        return await self._mqtt_or_rest(
            "room",
            "night_mode",
            {"room_id": room_id, "room_night_mode": room_night_mode},
            lambda: self.client.async_set_room_night_mode(room_id, room_night_mode),
        )

    async def async_search_devices(
        self, room_id: str, is_progress: bool = False
    ) -> dict[str, Any]:
        """Start hardware device scan via MQTT with REST fallback."""
        if is_progress:
            # MQTT scan handler does not accept is_progress flag
            return await self.client.async_search_devices(room_id, is_progress=True)
        return await self._mqtt_or_rest(
            "device",
            "scan",
            {"room_id": room_id},
            lambda: self.client.async_search_devices(room_id, is_progress=False),
        )

    async def async_cancel_device_scan(self) -> dict[str, Any]:
        """Cancel hardware device scan via MQTT with REST fallback."""
        return await self._mqtt_or_rest(
            "device",
            "cancel_scan",
            {},
            lambda: self.client.async_cancel_device_scan(),
        )

    async def async_add_device(
        self,
        device_id: str,
        device_name: str = "",
        action_type: int = 1,
        action_id: str | None = None,
    ) -> dict[str, Any]:
        """Commit a scanned device via MQTT with REST fallback."""
        mqtt_data: dict[str, Any] = {
            "device_id": device_id,
            "device_name": device_name,
            "action_type": int(action_type),
        }
        if action_id:
            mqtt_data["action_id"] = action_id
        return await self._mqtt_or_rest(
            "device",
            "add",
            mqtt_data,
            lambda: self.client.async_add_device(
                device_id=device_id,
                device_name=device_name,
                action_type=action_type,
                action_id=action_id,
            ),
        )

    def get_scanned_device_type(self, device_id: str) -> str:
        """Look up device_type for a scanned device_id from cached scan results."""
        target = str(device_id).strip()
        sources = (
            self.data.get("scanned_devices", []) if isinstance(self.data, dict) else [],
            self._last_scanned,
        )
        for rows in sources:
            for row in rows:
                if isinstance(row, dict) and str(row.get("device_id", "")).strip() == target:
                    return str(row.get("device_type", "")).strip()
        return ""

    async def async_add_device_channels(
        self,
        scanned_device_id: str,
        device_type: str | None,
        channel_names: dict[str, str] | list[str] | None = None,
        base_name: str = "",
    ) -> list[dict[str, Any]]:
        """Add all 4/2/1 channels for a scanned device without deleting temp row early.

        In VibeGateway's Device_model::add_device:
          - action_type=2 preserves scanned_devices while copying metadata from action_id.
          - action_type=1 inserts the device and deletes rows <= timestamp from scanned_devices.
        """
        scanned_id = str(scanned_device_id).strip()
        channels = expand_device_channels(scanned_id, device_type)
        defaults = build_default_channel_names(device_type, len(channels), base_name)

        names_by_id: dict[str, str] = {}
        for idx, ch_id in enumerate(channels):
            chosen = ""
            if isinstance(channel_names, dict):
                chosen = str(channel_names.get(ch_id, "")).strip()
            elif isinstance(channel_names, list) and idx < len(channel_names):
                chosen = str(channel_names[idx]).strip()
            names_by_id[ch_id] = chosen or defaults[idx]

        # Commit non-scanned siblings first with action_type=2 so scanned_id stays in
        # scanned_devices; commit scanned_id (or the last channel) last with action_type=1.
        ordered = [ch for ch in channels if ch != scanned_id]
        if scanned_id in channels:
            ordered.append(scanned_id)

        results: list[dict[str, Any]] = []
        last_idx = len(ordered) - 1
        for idx, ch_id in enumerate(ordered):
            is_last = idx == last_idx
            action_type = 1 if is_last else 2
            action_id = None if ch_id == scanned_id else scanned_id
            resp = await self.async_add_device(
                device_id=ch_id,
                device_name=names_by_id[ch_id],
                action_type=action_type,
                action_id=action_id,
            )
            results.append(resp)
        return results

    async def async_delete_scanned_device(self, device_id: str) -> dict[str, Any]:
        """Remove a scanned candidate via MQTT with REST fallback."""
        return await self._mqtt_or_rest(
            "device",
            "delete_scanned",
            {"device_id": device_id},
            lambda: self.client.async_delete_scanned_device(device_id),
        )

    async def async_blink_led(
        self, blink_status: str = "on", blink_time: str | int = 5
    ) -> dict[str, Any]:
        """Blink gateway LED via MQTT with REST fallback."""
        return await self._mqtt_or_rest(
            "gateway",
            "blink",
            {"blink_status": blink_status, "blink_time": str(blink_time)},
            lambda: self.client.async_blink_led(blink_status, blink_time),
        )

    # ------------------------------------------------------------------
    # Helpers & registry pruning
    # ------------------------------------------------------------------

    def set_scan_state(self, active: bool, room_id: str | None = None) -> None:
        """Update local scan tracking flag."""
        self._scan_active = active
        self._scan_room_id = room_id if active else None

    def get_room_name(self, room_id: str | None) -> str:
        """Return friendly room name for a room_id."""
        if not room_id or not self.data:
            return ""
        room = self.data.get("rooms", {}).get(str(room_id))
        return str(room.get("room_name", "")) if room else ""

    def get_device_label(self, device_id: str | None) -> str:
        """Return friendly device name for a device_id."""
        if not device_id or not self.data:
            return str(device_id or "")
        dev = self.data.get("devices", {}).get(str(device_id))
        if dev and dev.get("device_name"):
            return str(dev["device_name"])
        sensor = self.data.get("sensors", {}).get(str(device_id))
        if sensor and sensor.get("device_name"):
            return str(sensor["device_name"])
        wifi = self.data.get("wifi_devices", {}).get(str(device_id))
        if wifi and wifi.get("wifi_device_name"):
            return str(wifi["wifi_device_name"])
        return str(device_id)

    def get_scene_label(self, scene_id: str | None) -> str:
        """Return friendly scene name for a scene_id."""
        if not scene_id or not self.data:
            return str(scene_id or "")
        scene = self.data.get("scenes", {}).get(str(scene_id))
        return str(scene.get("scene_name", scene_id)) if scene else str(scene_id)

    def get_remote_scene_id(self, remote_id: str, remote_key: str) -> str | None:
        """Return the scene_id assigned to a scene_selector/remote button key."""
        if not self.data:
            return None
        rows = self.data.get("remote_scenes", {}).get(str(remote_id), [])
        for row in rows:
            if isinstance(row, dict) and str(row.get("remote_key", "")) == remote_key:
                sid = row.get("scene_id")
                if sid and str(sid) != REMOTE_DEVICE_NONE:
                    return str(sid)
        return None

    def get_room_devices(
        self, room_id: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (devices, wifi_devices) belonging to room_id (or all rooms for Home)."""
        if not self.data:
            return [], []
        include_all = is_home_room_id(room_id, self.gateway_id)
        target = str(room_id)

        devices = [
            dev
            for dev in self.data.get("devices", {}).values()
            if include_all or str(dev.get("room_id", "")) == target
        ]
        wifi_devices = [
            wdev
            for wdev in self.data.get("wifi_devices", {}).values()
            if include_all or str(wdev.get("room_id", "")) == target
        ]

        devices.sort(
            key=lambda d: (
                self.get_room_name(d.get("room_id")).lower(),
                str(d.get("device_name", "")).lower(),
                str(d.get("device_id", "")),
            )
        )
        wifi_devices.sort(
            key=lambda w: (
                self.get_room_name(w.get("room_id")).lower(),
                str(w.get("wifi_device_name", "")).lower(),
                str(w.get("wifi_device_id", "")),
            )
        )
        return devices, wifi_devices

    async def async_create_scene_with_devices(
        self,
        room_id: str,
        scene_name: str,
        devices: list[dict[str, Any]],
        *,
        wifi_devices: list[dict[str, Any]] | None = None,
        rgbw_devices: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a scene and immediately apply selected devices and target states.

        POST /scene/save always snapshots every device in the room and does not
        return the generated scene_id, so we refresh, locate the new scene_id, and
        immediately call POST /scene/update to trim/update to the user's selection.
        """
        before_ids = set((self.data or {}).get("scenes", {}).keys())
        await self.client.async_save_scene(room_id, scene_name)
        await self.async_refresh()

        scenes = (self.data or {}).get("scenes", {})
        new_ids = [sid for sid in scenes if sid not in before_ids]
        matched_id: str | None = None
        for sid in new_ids:
            sc = scenes[sid]
            if (
                str(sc.get("scene_name", "")).strip() == scene_name
                and str(sc.get("room_id", "")) == str(room_id)
            ):
                matched_id = sid
                break
        if matched_id is None:
            for sid in new_ids:
                if str(scenes[sid].get("scene_name", "")).strip() == scene_name:
                    matched_id = sid
                    break
        if matched_id is None:
            raise VibeGatewayError(
                f"Created scene '{scene_name}' could not be located after refresh"
            )

        res = await self.client.async_update_scene(
            scene_id=matched_id,
            room_id=room_id,
            devices=devices,
            scene_name=scene_name,
            wifi_devices=wifi_devices or [],
            rgbw_devices=rgbw_devices or [],
        )
        return {"scene_id": matched_id, **res}

    async def async_set_scene_selector_key(
        self, remote_id: str, remote_key: str, scene_id: str | None
    ) -> dict[str, Any]:
        """Assign or clear a scene on a scene_selector button (scene_a..scene_d)."""
        return await self.client.async_add_remote_key(
            remote_id,
            remote_key,
            scene_id=scene_id if scene_id else REMOTE_DEVICE_NONE,
        )

    def _prune_deleted_entities(
        self, data: dict[str, Any], *, rssi_fetch_ok: bool = True
    ) -> None:
        """Reconcile entity and device registries against the current gateway snapshot."""
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        dynamic_prefixes = _dynamic_unique_id_prefixes(self.gateway_id)
        rssi_prefix = f"{self.gateway_id}_rssi_"
        valid_unique_ids = collect_valid_entity_unique_ids(self.gateway_id, data)

        for ent in list(er.async_entries_for_config_entry(ent_reg, self.entry_id)):
            uid = ent.unique_id
            if not uid or not uid.startswith(dynamic_prefixes):
                continue
            if not rssi_fetch_ok and uid.startswith(rssi_prefix):
                continue
            if uid not in valid_unique_ids:
                ent_reg.async_remove(ent.entity_id)

        valid_device_identifiers = collect_valid_device_identifiers(
            self.gateway_id, data
        )
        for device in list(dr.async_entries_for_config_entry(dev_reg, self.entry_id)):
            vg_idents = {
                ident for ident in device.identifiers if ident[0] == DOMAIN
            }
            if not vg_idents or (vg_idents & valid_device_identifiers):
                continue
            if not rssi_fetch_ok and any(
                ident[1].startswith("rssi_") for ident in vg_idents
            ):
                continue
            if er.async_entries_for_device(
                ent_reg, device.id, include_disabled_entities=True
            ):
                continue
            dev_reg.async_update_device(
                device.id, remove_config_entry_id=self.entry_id
            )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch full gateway snapshot."""
        try:
            server_info = await self.client.async_get_server()
            if server_info.get("gateway_id"):
                self.gateway_id = str(server_info["gateway_id"])
                self.client.gateway_id = self.gateway_id

            poll_resp = await self.client.async_poll_all()
            raw_server_data = poll_resp.get("server_data")
            server_data_valid = isinstance(raw_server_data, dict)
            server_data = raw_server_data if server_data_valid else {}
        except VibeGatewayAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except VibeGatewayError as err:
            raise UpdateFailed(str(err)) from err

        self._ensure_cli_user_id(server_data.get("users"))

        # Best-effort secondary reads (do not fail entire poll if empty/unsupported)
        rssi_fetch_ok = True
        rssi_rows: list[dict[str, Any]] = []
        try:
            rssi_rows = await self.client.async_get_rssi()
        except VibeGatewayError as err:
            rssi_fetch_ok = False
            _LOGGER.debug("RSSI fetch skipped: %s", err)
        self._rssi_fetch_ok = rssi_fetch_ok

        gateway_time: str | None = None
        try:
            time_resp = await self.client.async_get_gateway_time()
            if time_resp.get("time"):
                gateway_time = str(time_resp["time"])
        except VibeGatewayError as err:
            _LOGGER.debug("Gateway time fetch skipped: %s", err)

        rooms = server_data.get("rooms") or []
        room_ids = [
            str(r["room_id"]) for r in rooms if isinstance(r, dict) and r.get("room_id")
        ]
        if room_ids and (self._scan_active or not self._last_scanned):
            try:
                target_rooms = (
                    self._scan_room_id
                    if self._scan_active and self._scan_room_id
                    else ",".join(room_ids)
                )
                self._last_scanned = await self.client.async_poll_scanned_devices(
                    target_rooms
                )
            except VibeGatewayError as err:
                _LOGGER.debug("Scanned device poll skipped: %s", err)
        elif not room_ids:
            self._last_scanned = []

        snapshot = normalize_snapshot(
            server_info,
            server_data,
            rssi_rows=rssi_rows,
            gateway_time=gateway_time,
            scanned_devices=self._last_scanned,
            scan_active=self._scan_active,
            scan_room_id=self._scan_room_id,
            mqtt_connected=self._mqtt_ready,
            gateway_mqtt_online=(
                self.mqtt_client.gateway_online if self.mqtt_client else None
            ),
        )
        if not rssi_fetch_ok and self.data:
            snapshot["rssi"] = dict(self.data.get("rssi", {}))
        if server_data_valid:
            self._prune_deleted_entities(snapshot, rssi_fetch_ok=rssi_fetch_ok)
        return snapshot
