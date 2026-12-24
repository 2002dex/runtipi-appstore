"""Async HTTP REST client for the real VibeGateway PHP/CodeIgniter API."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, FormData

from .const import (
    INTENSITY_UNCHANGED,
    POLL_TABLES,
    REQUEST_TIMEOUT_S,
    is_valid_user_uuid,
)
from .discovery import normalize_base_url


class VibeGatewayError(Exception):
    """Base error for VibeGateway API calls."""


class VibeGatewayConnectionError(VibeGatewayError):
    """Raised when the VibeGateway backend is unreachable or times out."""


class VibeGatewayAuthError(VibeGatewayError):
    """Raised when authentication or permissions fail."""


class VibeGatewayApiError(VibeGatewayError):
    """Raised when VibeGateway returns status=false in a response payload."""


def parse_status(value: Any) -> bool:
    """Normalize VibeGateway's mixed boolean / string status values."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "ok")
    return False


class VibeGatewayApiClient:
    """Async REST client wrapping all VibeGateway CodeIgniter controllers."""

    def __init__(
        self,
        base_url: str,
        session: ClientSession,
        user_id: str = "All",
        gateway_id: str = "",
        verify_ssl: bool = False,
        cli_user_id: str = "",
    ) -> None:
        self._base_url = normalize_base_url(base_url)
        self._session = session
        self._user_id = user_id
        self._cli_user_id = cli_user_id or (
            user_id if is_valid_user_uuid(user_id) else ""
        )
        self._gateway_id = gateway_id
        self._verify_ssl = verify_ssl

    @property
    def base_url(self) -> str:
        """Return normalized API base URL."""
        return self._base_url

    @property
    def user_id(self) -> str:
        """Return configured user_id."""
        return self._user_id

    @user_id.setter
    def user_id(self, value: str) -> None:
        self._user_id = value
        if is_valid_user_uuid(value) and not self._cli_user_id:
            self._cli_user_id = value

    @property
    def cli_user_id(self) -> str:
        """Return the 36-char UUID used for seriald/db_access CLI binaries."""
        return self._cli_user_id

    @cli_user_id.setter
    def cli_user_id(self, value: str) -> None:
        self._cli_user_id = value

    @property
    def effective_cli_user_id(self) -> str:
        """Return a valid 36-char UUID if available, else fall back to user_id."""
        if is_valid_user_uuid(self._cli_user_id):
            return self._cli_user_id
        if is_valid_user_uuid(self._user_id):
            return self._user_id
        return self._user_id

    @property
    def gateway_id(self) -> str:
        """Return configured gateway_id."""
        return self._gateway_id

    @gateway_id.setter
    def gateway_id(self, value: str) -> None:
        self._gateway_id = value

    def _u(self) -> str:
        return quote(str(self._user_id), safe="")

    def _cli_u(self) -> str:
        return quote(str(self.effective_cli_user_id), safe="")

    def _g(self, gateway_id: str | None = None) -> str:
        gid = gateway_id if gateway_id is not None else self._gateway_id
        return quote(str(gid or "local"), safe="")

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        form_body: list[tuple[str, str]] | dict[str, Any] | FormData | None = None,
        timeout_s: int = REQUEST_TIMEOUT_S,
        check_status: bool = True,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers: dict[str, str] = {"Accept": "application/json"}
        kwargs: dict[str, Any] = {"headers": headers, "ssl": self._verify_ssl}

        if form_body is not None:
            kwargs["data"] = form_body
        elif json_body is not None:
            kwargs["json"] = json_body

        try:
            async with asyncio.timeout(timeout_s):
                async with self._session.request(method, url, **kwargs) as resp:
                    if resp.status in (401, 403):
                        raise VibeGatewayAuthError(
                            f"Authentication rejected (HTTP {resp.status}) at {url}"
                        )
                    if resp.status >= 400:
                        text = await resp.text()
                        raise VibeGatewayConnectionError(
                            f"HTTP {resp.status} calling {url}: {text[:300]}"
                        )
                    if resp.content_length == 0:
                        return {}
                    data = await resp.json(content_type=None)
        except (TimeoutError, ClientError, OSError) as err:
            raise VibeGatewayConnectionError(f"Failed calling {url}: {err}") from err
        except ValueError as err:
            raise VibeGatewayApiError(f"Invalid JSON returned from {url}: {err}") from err

        if not isinstance(data, dict):
            return {"status": True, "data": data}

        if check_status and "status" in data and not parse_status(data.get("status")):
            msg = str(data.get("message") or data.get("error") or "Request failed")
            if "permission denied" in msg.lower() or "password incorrect" in msg.lower():
                raise VibeGatewayAuthError(msg)
            raise VibeGatewayApiError(msg)

        return data

    # ------------------------------------------------------------------
    # Server / Gateway endpoints
    # ------------------------------------------------------------------

    async def async_get_server(self, gateway_id: str | None = None) -> dict[str, Any]:
        """GET /server or GET /server/{gateway_id}."""
        path = f"/server/{quote(gateway_id, safe='')}" if gateway_id else "/server"
        data = await self._request("GET", path)
        if not self._gateway_id and data.get("gateway_id"):
            self._gateway_id = str(data["gateway_id"])
        return data

    async def async_login(
        self,
        user_id: str,
        master_password: str,
        *,
        master_id: str | None = None,
        master_name: str | None = None,
        gateway_ids: str | None = None,
    ) -> dict[str, Any]:
        """POST /server/login/{user_id} — creates/validates admin user on gateway."""
        payload: dict[str, Any] = {"master_password": master_password}
        if master_id:
            payload["master_id"] = master_id
        if master_name:
            payload["master_name"] = master_name
        if gateway_ids:
            payload["gateway_ids"] = gateway_ids
        return await self._request(
            "POST",
            f"/server/login/{quote(user_id, safe='')}",
            json_body=payload,
        )

    async def async_poll_all(
        self, versions: dict[str, int] | None = None
    ) -> dict[str, Any]:
        """POST /server/poll/{user_id}/{gateway_id} — returns server_data snapshot."""
        payload = versions if versions is not None else {t: -1 for t in POLL_TABLES}
        return await self._request(
            "POST",
            f"/server/poll/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_blink_led(
        self, blink_status: str = "on", blink_time: str | int = "5"
    ) -> dict[str, Any]:
        """POST /server/blinkgatewayled/{gateway_id}."""
        return await self._request(
            "POST",
            f"/server/blinkgatewayled/{self._g()}",
            json_body={
                "blink_status": blink_status,
                "blink_time": str(blink_time),
            },
        )

    async def async_get_gateway_time(self) -> dict[str, Any]:
        """GET /server/getgatewaytime/{user_id}/{gateway_id}."""
        return await self._request(
            "GET",
            f"/server/getgatewaytime/{self._u()}/{self._g()}",
        )

    async def async_update_gateway_time(self, dt_str: str) -> dict[str, Any]:
        """POST /server/updategatewaytime/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/server/updategatewaytime/{self._u()}/{self._g()}",
            json_body={"datetime": dt_str},
        )

    async def async_change_master_password(
        self,
        master_password: str,
        master_id: str | None = None,
        gateway_name: str | None = None,
    ) -> dict[str, Any]:
        """POST /server/changemasterpassword/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {"master_password": master_password}
        if master_id:
            payload["master_id"] = master_id
        if gateway_name:
            payload["gateway_name"] = gateway_name
        return await self._request(
            "POST",
            f"/server/changemasterpassword/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_rename_entity(
        self, entity_type: str, type_id: str, name: str
    ) -> dict[str, Any]:
        """POST /server/renameEntity/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/server/renameEntity/{self._u()}/{self._g()}",
            json_body={"type": entity_type, "type_id": type_id, "name": name},
        )

    # ------------------------------------------------------------------
    # Room endpoints
    # ------------------------------------------------------------------

    async def async_save_room(
        self, room_name: str, room_id: str = "-1"
    ) -> dict[str, Any]:
        """POST /room/save/{user_id}/{gateway_id} — create (-1) or update room."""
        return await self._request(
            "POST",
            f"/room/save/{self._u()}/{self._g()}",
            json_body={"room_id": room_id, "room_name": room_name},
        )

    async def async_delete_room(self, room_id: str) -> dict[str, Any]:
        """POST /room/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/room/delete/{self._u()}/{self._g()}",
            json_body={"room_id": room_id},
        )

    async def async_set_room_state(
        self, room_id: str, room_state: str
    ) -> dict[str, Any]:
        """POST /room/state/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/room/state/{self._cli_u()}/{self._g()}",
            json_body={"room_id": room_id, "room_state": room_state},
        )

    async def async_set_room_night_mode(
        self, room_id: str, room_night_mode: str
    ) -> dict[str, Any]:
        """POST /room/setnightmode/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/room/setnightmode/{self._u()}/{self._g()}",
            json_body={"room_id": room_id, "room_night_mode": room_night_mode},
        )

    # ------------------------------------------------------------------
    # Device endpoints (RF / serial / ESP-NOW / RGBW / OTA)
    # ------------------------------------------------------------------

    async def async_search_devices(
        self, room_id: str, is_progress: bool = False
    ) -> dict[str, Any]:
        """POST /device/search/{user_id} — start/continue hardware device scan."""
        payload: dict[str, Any] = {"room_id": room_id}
        if is_progress:
            payload["is_progress"] = True
        return await self._request(
            "POST",
            f"/device/search/{self._cli_u()}",
            json_body=payload,
        )

    async def async_poll_scanned_devices(self, room_ids: str) -> list[dict[str, Any]]:
        """POST /device/poll — returns scanned_devices rows for room(s)."""
        data = await self._request(
            "POST",
            "/device/poll",
            json_body={"room_id": room_ids},
            check_status=False,
        )
        if not parse_status(data.get("status")):
            return []
        devices = data.get("device_data")
        return list(devices) if isinstance(devices, list) else []

    async def async_add_device(
        self,
        device_id: str,
        device_name: str = "",
        action_type: int = 1,
        action_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /device/add/{user_id} — commit a scanned device into the gateway."""
        payload: dict[str, Any] = {
            "device_id": device_id,
            "device_name": device_name,
            "action_type": int(action_type),
        }
        if action_id:
            payload["action_id"] = action_id
        return await self._request(
            "POST",
            f"/device/add/{self._u()}",
            json_body=payload,
        )

    async def async_cancel_device_scan(self) -> dict[str, Any]:
        """POST /device/cancel/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/cancel/{self._u()}/{self._g()}",
            json_body={},
        )

    async def async_delete_scanned_device(self, device_id: str) -> dict[str, Any]:
        """POST /device/deletescanneddevice/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/deletescanneddevice/{self._u()}/{self._g()}",
            json_body={"device_id": device_id},
        )

    async def async_change_device(
        self,
        device_id: str,
        device_state: str,
        device_intensity: int = INTENSITY_UNCHANGED,
    ) -> dict[str, Any]:
        """POST /device/change/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/change/{self._cli_u()}/{self._g()}",
            json_body={
                "device_id": device_id,
                "device_state": device_state,
                "device_intensity": int(device_intensity),
            },
        )

    async def async_update_device(
        self,
        device_id: str,
        room_id: str,
        device_state: str,
        device_name: str = "",
        device_type: str = "",
        device_intensity: int = INTENSITY_UNCHANGED,
    ) -> dict[str, Any]:
        """POST /device/update/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/update/{self._u()}/{self._g()}",
            json_body={
                "device_id": device_id,
                "room_id": room_id,
                "device_name": device_name,
                "device_type": device_type,
                "device_state": device_state,
                "device_intensity": int(device_intensity),
            },
        )

    async def async_set_device_frozen(
        self, device_id: str, frozen: bool | int
    ) -> dict[str, Any]:
        """POST /device/frozen/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/frozen/{self._u()}/{self._g()}",
            json_body={"device_id": device_id, "device_frozen": 1 if frozen else 0},
        )

    async def async_delete_device(self, device_id: str) -> dict[str, Any]:
        """POST /device/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/delete/{self._u()}/{self._g()}",
            json_body={"device_id": device_id},
        )

    async def async_transfer_devices(
        self, room_id: str, device_ids: list[str]
    ) -> dict[str, Any]:
        """POST /device/transfer/{user_id}/{gateway_id} (form-encoded device_ids[])."""
        pairs: list[tuple[str, str]] = [("room_id", room_id)]
        for dev_id in device_ids:
            pairs.append(("device_ids[]", dev_id))
        return await self._request(
            "POST",
            f"/device/transfer/{self._u()}/{self._g()}",
            form_body=pairs,
        )

    async def async_get_rssi(self) -> list[dict[str, Any]]:
        """POST /device/getrssi/{user_id}/{gateway_id}."""
        data = await self._request(
            "POST",
            f"/device/getrssi/{self._u()}/{self._g()}",
            json_body={},
            check_status=False,
        )
        if not parse_status(data.get("status")):
            return []
        rows = data.get("rssi_data")
        return list(rows) if isinstance(rows, list) else []

    async def async_set_rgbw(
        self,
        device_id: str,
        *,
        rgbw_state: str | None = None,
        rgbw_mode: str | None = None,
        red_intensity: int | None = None,
        green_intensity: int | None = None,
        blue_intensity: int | None = None,
        white_intensity: int | None = None,
        rgbw_speed: int | None = None,
        brightness: int | None = None,
    ) -> dict[str, Any]:
        """POST /rgbw/set/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {"device_id": device_id}
        if rgbw_state is not None:
            payload["rgbw_state"] = rgbw_state
        if rgbw_mode is not None:
            payload["rgbw_mode"] = rgbw_mode
        if red_intensity is not None:
            payload["red_intensity"] = int(red_intensity)
        if green_intensity is not None:
            payload["green_intensity"] = int(green_intensity)
        if blue_intensity is not None:
            payload["blue_intensity"] = int(blue_intensity)
        if white_intensity is not None:
            payload["white_intensity"] = int(white_intensity)
        if rgbw_speed is not None:
            payload["rgbw_speed"] = int(rgbw_speed)
        if brightness is not None:
            payload["brightness"] = int(brightness)
        return await self._request(
            "POST",
            f"/rgbw/set/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_set_room_temperature(
        self,
        room_id: str,
        device_id: str,
        assoc_device_id: str,
        room_intensity: int,
    ) -> dict[str, Any]:
        """POST /device/settemperature/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/device/settemperature/{self._u()}/{self._g()}",
            json_body={
                "room_id": room_id,
                "device_id": device_id,
                "assoc_device_id": assoc_device_id,
                "room_intensity": int(room_intensity),
            },
        )

    async def async_list_ota(self) -> dict[str, Any]:
        """GET /device/listOTA/{user_id}/{gateway_id}."""
        return await self._request(
            "GET",
            f"/device/listOTA/{self._u()}/{self._g()}",
            timeout_s=30,
        )

    async def async_send_ota(
        self,
        wifi_ssid: str,
        wifi_password: str,
        *,
        device_id: str | None = None,
        gateway_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /device/sendOTA/{user_id}/{gateway_id}."""
        form: dict[str, Any] = {
            "wifi_ssid": wifi_ssid,
            "wifi_password": wifi_password,
        }
        if gateway_id:
            form["gateway_id"] = gateway_id
        elif device_id:
            form["device_id"] = device_id
        return await self._request(
            "POST",
            f"/device/sendOTA/{self._u()}/{self._g()}",
            form_body=form,
            timeout_s=30,
        )

    # ------------------------------------------------------------------
    # Wi-Fi device endpoints (vayu / switch)
    # ------------------------------------------------------------------

    async def async_scan_wifi_device(self, device_key: str) -> dict[str, Any]:
        """POST /wifi-device/scan/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/wifi-device/scan/{self._u()}/{self._g()}",
            json_body={"device_key": device_key},
        )

    async def async_add_wifi_device(
        self,
        wifi_device_id: str,
        wifi_device_name: str,
        wifi_device_type: str,
        room_id: str,
    ) -> dict[str, Any]:
        """POST /wifi-device/add/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/wifi-device/add/{self._u()}/{self._g()}",
            json_body={
                "wifi_device_id": wifi_device_id,
                "wifi_device_name": wifi_device_name,
                "wifi_device_type": wifi_device_type,
                "room_id": room_id,
            },
        )

    async def async_change_wifi_device(
        self,
        wifi_device_id: str,
        *,
        state: str = "on",
        speed: int | None = None,
        direction: int | None = None,
        intensity: int | None = None,
    ) -> dict[str, Any]:
        """POST /wifi-device/change/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {
            "wifi_device_id": wifi_device_id,
            "state": state,
        }
        if speed is not None:
            payload["speed"] = int(speed)
        if direction is not None:
            payload["direction"] = int(direction)
        if intensity is not None:
            payload["intensity"] = int(intensity)
        return await self._request(
            "POST",
            f"/wifi-device/change/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_set_wifi_device_frozen(
        self, wifi_device_id: str, frozen: bool | int
    ) -> dict[str, Any]:
        """POST /wifi-device/frozen/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/wifi-device/frozen/{self._u()}/{self._g()}",
            json_body={
                "wifi_device_id": wifi_device_id,
                "wifi_device_frozen": 1 if frozen else 0,
            },
        )

    async def async_delete_wifi_device(self, wifi_device_id: str) -> dict[str, Any]:
        """POST /wifi-device/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/wifi-device/delete/{self._u()}/{self._g()}",
            json_body={"wifi_device_id": wifi_device_id},
        )

    # ------------------------------------------------------------------
    # Scene endpoints
    # ------------------------------------------------------------------

    async def async_set_scene(self, scene_id: str) -> dict[str, Any]:
        """POST /scene/set/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/scene/set/{self._cli_u()}/{self._g()}",
            json_body={"scene_id": scene_id},
        )

    async def async_save_scene(
        self, room_id: str, scene_name: str, scene_id: str = "-1"
    ) -> dict[str, Any]:
        """POST /scene/save/{user_id}/{gateway_id} — snapshot current room state."""
        return await self._request(
            "POST",
            f"/scene/save/{self._u()}/{self._g()}",
            json_body={
                "scene_id": scene_id,
                "room_id": room_id,
                "scene_name": scene_name,
            },
        )

    async def async_update_scene(
        self,
        scene_id: str,
        room_id: str,
        devices: list[dict[str, Any]],
        *,
        scene_name: str | None = None,
        wifi_devices: list[dict[str, Any]] | None = None,
        rgbw_devices: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """POST /scene/update/{user_id}/{gateway_id}."""
        scene_obj: dict[str, Any] = {"scene_id": scene_id, "room_id": room_id}
        if scene_name:
            scene_obj["scene_name"] = scene_name
        return await self._request(
            "POST",
            f"/scene/update/{self._u()}/{self._g()}",
            json_body={
                "scene": scene_obj,
                "device": devices,
                "wifi_device": wifi_devices or [],
                "rgbw_device": rgbw_devices or [],
            },
        )

    async def async_delete_scene(self, scene_id: str) -> dict[str, Any]:
        """POST /scene/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/scene/delete/{self._u()}/{self._g()}",
            json_body={"scene_id": scene_id},
        )

    # ------------------------------------------------------------------
    # Schedule endpoints
    # ------------------------------------------------------------------

    async def async_save_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST /scheduler/save/{user_id}/{gateway_id}."""
        body = dict(payload)
        body.setdefault("schedule_id", "-1")
        body.setdefault("schedule_set", 1)
        body.setdefault("duration", "00:00:00")
        return await self._request(
            "POST",
            f"/scheduler/save/{self._u()}/{self._g()}",
            json_body=body,
        )

    async def async_set_schedule(
        self, schedule_id: str, enabled: bool | int
    ) -> dict[str, Any]:
        """POST /scheduler/set/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/scheduler/set/{self._u()}/{self._g()}",
            json_body={
                "schedule_id": schedule_id,
                "schedule_set": 1 if enabled else 0,
            },
        )

    async def async_delete_schedule(self, schedule_id: str) -> dict[str, Any]:
        """POST /scheduler/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/scheduler/delete/{self._u()}/{self._g()}",
            json_body={"schedule_id": schedule_id},
        )

    # ------------------------------------------------------------------
    # Reminder endpoints
    # ------------------------------------------------------------------

    async def async_save_reminder(
        self,
        device_id: str,
        reminder_duration: str,
        *,
        reminder_id: str = "-1",
        reminder_notify: bool | int = 1,
        reminder_set: bool | int = 1,
        trigger_once: bool | int = 0,
        device_state: str = "off",
        device_intensity: int = 0,
    ) -> dict[str, Any]:
        """POST /reminder/save/{user_id}/{gateway_id}.

        Uses VibeGateway's exact misspelled key ``reminder_notifiy``.
        """
        return await self._request(
            "POST",
            f"/reminder/save/{self._u()}/{self._g()}",
            json_body={
                "reminder_id": reminder_id,
                "device_id": device_id,
                "reminder_duration": reminder_duration,
                "reminder_notifiy": 1 if reminder_notify else 0,
                "reminder_set": 1 if reminder_set else 0,
                "trigger_once": 1 if trigger_once else 0,
                "device_state": device_state,
                "device_intensity": int(device_intensity),
            },
        )

    async def async_set_reminder(
        self, reminder_id: str, enabled: bool | int
    ) -> dict[str, Any]:
        """POST /reminder/set/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/reminder/set/{self._u()}/{self._g()}",
            json_body={
                "reminder_id": reminder_id,
                "reminder_set": 1 if enabled else 0,
            },
        )

    async def async_delete_reminder(self, reminder_id: str) -> dict[str, Any]:
        """POST /reminder/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/reminder/delete/{self._u()}/{self._g()}",
            json_body={"reminder_id": reminder_id},
        )

    # ------------------------------------------------------------------
    # Sensor endpoints (gas, motion, bell)
    # ------------------------------------------------------------------

    async def async_switch_off_valve(self, device_id: str) -> dict[str, Any]:
        """POST /sensor/switchoffvalve/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/sensor/switchoffvalve/{self._u()}/{self._g()}",
            json_body={"device_id": device_id},
        )

    async def async_set_motion_sensor(
        self,
        device_id: str,
        *,
        duration: str | int | None = None,
        retrigger: int | bool | None = None,
        sensitivity: str | None = None,
        armed: int | bool | None = None,
        scheduled: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """POST /sensor/setmotionsensor/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {"device_id": device_id}
        if duration is not None:
            payload["duration"] = duration
        if retrigger is not None:
            payload["retrigger"] = 1 if retrigger else 0
        if sensitivity is not None:
            payload["sensitivity"] = sensitivity
        if armed is not None:
            payload["armed"] = 1 if armed else 0
        if scheduled is not None:
            payload["scheduled"] = scheduled
        return await self._request(
            "POST",
            f"/sensor/setmotionsensor/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_set_motion_action(
        self,
        device_id: str,
        trigger_type: str,
        *,
        trigger_device_id: str | None = None,
        trigger_scene_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /sensor/setactionmotionsensor/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {
            "device_id": device_id,
            "trigger_type": trigger_type,
        }
        if trigger_device_id:
            payload["trigger_device_id"] = trigger_device_id
        if trigger_scene_id:
            payload["trigger_scene_id"] = trigger_scene_id
        return await self._request(
            "POST",
            f"/sensor/setactionmotionsensor/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_delete_motion_trigger(
        self, device_id: str, trigger_type: str | None = None
    ) -> dict[str, Any]:
        """POST /sensor/deletemotiontrigger/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {"device_id": device_id}
        if trigger_type:
            payload["trigger_type"] = trigger_type
        return await self._request(
            "POST",
            f"/sensor/deletemotiontrigger/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_set_armed_motion_sensors(
        self, armed_status: int | bool
    ) -> dict[str, Any]:
        """POST /sensor/setarmedmotionsensor/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/sensor/setarmedmotionsensor/{self._u()}/{self._g()}",
            json_body={"armed_status": 1 if armed_status else 0},
        )

    async def async_set_bell(
        self,
        bell_id: str,
        is_notification_enabled: bool | int,
        muted_until: str = "0000-00-00 00:00:00",
    ) -> dict[str, Any]:
        """POST /sensor/setbell/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/sensor/setbell/{self._u()}/{self._g()}",
            json_body={
                "bell_id": bell_id,
                "is_notification_enabled": 1 if is_notification_enabled else 0,
                "muted_until": muted_until,
            },
        )

    # ------------------------------------------------------------------
    # Remote endpoints
    # ------------------------------------------------------------------

    async def async_set_remote_key(
        self, remote_id: str, device_id: str, remote_key: str
    ) -> dict[str, Any]:
        """POST /remote/set/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/remote/set/{self._u()}/{self._g()}",
            json_body={
                "remote_id": remote_id,
                "device_id": device_id,
                "remote_key": remote_key,
            },
        )

    async def async_add_remote_key(
        self,
        remote_id: str,
        remote_key: str,
        *,
        device_id: str | None = None,
        scene_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /remote/add_key/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {
            "remote_id": remote_id,
            "remote_key": remote_key,
        }
        if device_id:
            payload["device_id"] = device_id
        if scene_id:
            payload["scene_id"] = scene_id
        return await self._request(
            "POST",
            f"/remote/add_key/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_delete_remote(self, device_id: str) -> dict[str, Any]:
        """POST /remote/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/remote/delete/{self._u()}/{self._g()}",
            json_body={"device_id": device_id},
        )

    # ------------------------------------------------------------------
    # IR emitter endpoints
    # ------------------------------------------------------------------

    async def async_get_ir_types(self) -> dict[str, Any]:
        """POST /iremitter/type/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/iremitter/type/{self._u()}/{self._g()}",
            json_body={},
        )

    async def async_get_ir_brands(self, device_type: str) -> dict[str, Any]:
        """POST /iremitter/brand/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/iremitter/brand/{self._u()}/{self._g()}",
            json_body={"device_type": device_type},
        )

    async def async_get_ir_models(
        self, device_type: str, brand: str
    ) -> dict[str, Any]:
        """POST /iremitter/model/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/iremitter/model/{self._u()}/{self._g()}",
            json_body={"device_type": device_type, "brand": brand},
        )

    async def async_save_ir_emitter(
        self,
        device_id: str,
        device_type: str,
        brand: str,
        model: str,
        *,
        associated_device_id: str | None = None,
        add_virtual_device: bool = False,
        virtual_device_name: str | None = None,
    ) -> dict[str, Any]:
        """POST /iremitter/save/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {
            "device_id": device_id,
            "device_type": device_type,
            "brand": brand,
            "model": model,
        }
        if associated_device_id:
            payload["associated_device_id"] = associated_device_id
        if add_virtual_device:
            payload["add_virtual_device"] = True
            if virtual_device_name:
                payload["virtual_device_name"] = virtual_device_name
        return await self._request(
            "POST",
            f"/iremitter/save/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_save_ir_action(
        self, ir_device_id: str, ir_asso_device_id: str, ir_action: str
    ) -> dict[str, Any]:
        """POST /iremitter/saveiraction/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/iremitter/saveiraction/{self._u()}/{self._g()}",
            json_body={
                "ir_device_id": ir_device_id,
                "ir_asso_device_id": ir_asso_device_id,
                "ir_action": ir_action,
            },
        )

    async def async_delete_ir_emitter(
        self, device_id: str, associated_device_id: str
    ) -> dict[str, Any]:
        """POST /iremitter/deleteiremitterdevice/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/iremitter/deleteiremitterdevice/{self._u()}/{self._g()}",
            json_body={
                "device_id": device_id,
                "associated_device_id": associated_device_id,
            },
        )

    # ------------------------------------------------------------------
    # Temperature profile endpoints
    # ------------------------------------------------------------------

    async def async_save_temperature_profile(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """POST /temperature/save/{user_id}/{gateway_id}."""
        body = dict(payload)
        body.setdefault("temperature_profile_id", "-1")
        return await self._request(
            "POST",
            f"/temperature/save/{self._u()}/{self._g()}",
            json_body=body,
        )

    async def async_delete_temperature_profile(
        self, temperature_profile_id: str
    ) -> dict[str, Any]:
        """POST /temperature/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/temperature/delete/{self._u()}/{self._g()}",
            json_body={"temperature_profile_id": temperature_profile_id},
        )

    async def async_save_room_temp(
        self, room_id: str, temperature_profile_id: str
    ) -> dict[str, Any]:
        """POST /temperature/saveroomtemp/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/temperature/saveroomtemp/{self._u()}/{self._g()}",
            json_body={
                "room_id": room_id,
                "temperature_profile_id": temperature_profile_id,
            },
        )

    async def async_delete_room_temp(
        self, temperature_profile_id: str
    ) -> dict[str, Any]:
        """POST /temperature/deleteroomtemp/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/temperature/deleteroomtemp/{self._u()}/{self._g()}",
            json_body={"temperature_profile_id": temperature_profile_id},
        )

    # ------------------------------------------------------------------
    # Camera endpoints
    # ------------------------------------------------------------------

    async def async_save_camera(
        self,
        camera_name: str,
        camera_username: str,
        camera_id: str = "",
    ) -> dict[str, Any]:
        """POST /camera/save/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/camera/save/{self._u()}/{self._g()}",
            json_body={
                "camera_id": camera_id,
                "camera_name": camera_name,
                "camera_username": camera_username,
            },
        )

    async def async_delete_camera(self, camera_id: str) -> dict[str, Any]:
        """POST /camera/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/camera/delete/{self._u()}/{self._g()}",
            json_body={"camera_id": camera_id},
        )

    async def async_sync_camera_bell(
        self,
        bell_id: str,
        camera_id: str | None = None,
        is_notification_enabled: bool | int | None = None,
        muted_until: str | None = None,
    ) -> dict[str, Any]:
        """POST /camera/syncbell/{user_id}/{gateway_id}."""
        payload: dict[str, Any] = {"bell_id": bell_id}
        if camera_id:
            payload["camera_id"] = camera_id
        if is_notification_enabled is not None:
            payload["is_notification_enabled"] = 1 if is_notification_enabled else 0
        if muted_until is not None:
            payload["muted_until"] = muted_until
        return await self._request(
            "POST",
            f"/camera/syncbell/{self._u()}/{self._g()}",
            json_body=payload,
        )

    async def async_unlink_camera(self, bell_id: str) -> dict[str, Any]:
        """POST /camera/unlink/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/camera/unlink/{self._u()}/{self._g()}",
            json_body={"bell_id": bell_id},
        )

    # ------------------------------------------------------------------
    # Restricted access endpoints
    # ------------------------------------------------------------------

    async def async_save_restricted_access(
        self,
        room_ids: str | list[str],
        room_password: str,
        password_id: str = "-1",
    ) -> dict[str, Any]:
        """POST /restricted/access/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/restricted/access/{self._u()}/{self._g()}",
            json_body={
                "password_id": password_id,
                "room_id": room_ids,
                "room_password": room_password,
            },
        )

    async def async_delete_restricted_access(self, password_id: str) -> dict[str, Any]:
        """POST /restricted/delete/{user_id}/{gateway_id}."""
        return await self._request(
            "POST",
            f"/restricted/delete/{self._u()}/{self._g()}",
            json_body={"password_id": password_id},
        )
