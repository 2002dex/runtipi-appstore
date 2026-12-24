"""Config flow and interactive management Options Flow for VibeGateway."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import (
    VibeGatewayApiClient,
    VibeGatewayAuthError,
    VibeGatewayConnectionError,
    VibeGatewayError,
)
from .const import (
    ADMIN_BYPASS_USER_ID,
    CONF_BASE_URL,
    CONF_CLI_USER_ID,
    CONF_GATEWAY_ID,
    CONF_GATEWAY_VERSION,
    CONF_GATEWAY_WIFI_ID,
    CONF_MQTT_ENABLED,
    CONF_MQTT_HOST,
    CONF_MQTT_PASSWORD,
    CONF_MQTT_PORT,
    CONF_MQTT_USERNAME,
    CONF_SCAN_INTERVAL,
    CONF_USE_ADMIN_BYPASS,
    CONF_USER_ID,
    CONF_USER_ROLE,
    CONF_USER_TOKEN,
    CONF_VERIFY_SSL,
    DAYS_OF_WEEK,
    DEFAULT_BASE_URL,
    DEFAULT_MQTT_ENABLED,
    DEFAULT_MQTT_HOST,
    DEFAULT_MQTT_PASSWORD,
    DEFAULT_MQTT_PORT,
    DEFAULT_MQTT_USERNAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    INTENSITY_MAX,
    INTENSITY_UNCHANGED,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    REMOTE_DEVICE_NONE,
    REMOTE_TYPES,
    RGBW_DEVICE_TYPES,
    SCENE_SELECTOR_BUTTONS,
    SCENE_SELECTOR_TYPES,
    VALID_DEVICE_STATES,
    WIFI_DEVICE_TYPES,
    build_default_channel_names,
    default_ha_user_uuid,
    expand_device_channels,
    is_home_room_id,
    is_valid_user_uuid,
)
from .coordinator import pick_cli_user_uuid
from .discovery import DiscoveredGateway, async_scan_gateways, normalize_base_url
from .mqtt_client import async_detect_mqtt_broker, async_probe_tcp

_LOGGER = logging.getLogger(__name__)


def _select_options(items: list[tuple[str, str]]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[SelectOptionDict(value=v, label=lbl) for v, lbl in items],
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


def _checkbox_options(items: list[tuple[str, str]]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[SelectOptionDict(value=v, label=lbl) for v, lbl in items],
            multiple=True,
            mode=SelectSelectorMode.LIST,
        )
    )


def _parse_wifi_attrs(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    return {}


def _is_device_on(state: Any) -> bool:
    return str(state or "off").strip().lower() in ("on", "open")


class VibeGatewayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config flow for VibeGateway."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered: dict[str, DiscoveredGateway] = {}
        self._selected_url: str = DEFAULT_BASE_URL
        self._selected_gateway: dict[str, Any] = {}
        self._pending_entry_data: dict[str, Any] = {}
        self._verify_ssl: bool = False
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the OptionsFlow handler."""
        return VibeGatewayOptionsFlow(config_entry)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose between network auto-scan and manual URL entry."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["scan", "manual"],
        )

    async def async_step_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Scan Docker DNS & local subnet(s) for VibeGateway hubs."""
        errors: dict[str, str] = {}
        if user_input is not None:
            extra_raw = user_input.get("extra_hosts", "").strip()
            subnet_raw = user_input.get("subnets", "").strip()
            include_local = bool(user_input.get("include_local_subnet", True))
            extra_hosts = [extra_raw] if extra_raw else None
            subnets = (
                [s.strip() for s in subnet_raw.split(",") if s.strip()]
                if subnet_raw
                else None
            )

            session = async_get_clientsession(self.hass)
            found = await async_scan_gateways(
                session,
                extra_hosts=extra_hosts,
                subnets=subnets,
                include_local_subnet=include_local,
            )
            if not found:
                errors["base"] = "no_gateways_found"
            else:
                self._discovered = {gw.gateway_id: gw for gw in found}
                return await self.async_step_select_gateway()

        return self.async_show_form(
            step_id="scan",
            data_schema=vol.Schema(
                {
                    vol.Optional("include_local_subnet", default=True): bool,
                    vol.Optional("extra_hosts", default=""): str,
                    vol.Optional("subnets", default=""): str,
                }
            ),
            errors=errors,
        )

    async def async_step_select_gateway(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select a discovered VibeGateway hub."""
        if user_input is not None:
            gw_id = user_input["gateway_id"]
            gw = self._discovered[gw_id]
            self._selected_url = gw.base_url
            self._verify_ssl = False
            self._selected_gateway = {
                "gateway_id": gw.gateway_id,
                "gateway_wifi_id": gw.gateway_wifi_id,
                "gateway_version": gw.gateway_version,
            }
            await self.async_set_unique_id(gw.gateway_id)
            self._abort_if_unique_id_configured(
                updates={CONF_BASE_URL: gw.base_url}
            )
            return await self.async_step_auth()

        options = [
            (
                gw.gateway_id,
                f"{gw.gateway_id} (v{gw.gateway_version or '?'}) — {gw.base_url}",
            )
            for gw in self._discovered.values()
        ]
        return self.async_show_form(
            step_id="select_gateway",
            data_schema=vol.Schema(
                {vol.Required("gateway_id"): _select_options(options)}
            ),
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter a VibeGateway URL manually."""
        errors: dict[str, str] = {}
        if user_input is not None:
            base_url = normalize_base_url(user_input[CONF_BASE_URL])
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, False))
            session = async_get_clientsession(self.hass)
            client = VibeGatewayApiClient(
                base_url=base_url,
                session=session,
                verify_ssl=verify_ssl,
            )
            try:
                info = await client.async_get_server()
            except VibeGatewayConnectionError:
                errors["base"] = "cannot_connect"
            except VibeGatewayError:
                errors["base"] = "unknown"
            else:
                gw_id = str(info.get("gateway_id", "")).strip()
                if not gw_id:
                    errors["base"] = "invalid_response"
                else:
                    self._selected_url = base_url
                    self._verify_ssl = verify_ssl
                    self._selected_gateway = info
                    await self.async_set_unique_id(gw_id)
                    self._abort_if_unique_id_configured(
                        updates={CONF_BASE_URL: base_url}
                    )
                    return await self.async_step_auth()

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): str,
                    vol.Optional(CONF_VERIFY_SSL, default=False): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate with the selected gateway using a 36-char UUID user_id."""
        errors: dict[str, str] = {}
        gw_id = str(self._selected_gateway.get("gateway_id", ""))
        default_uid = default_ha_user_uuid(gw_id)

        if user_input is not None:
            use_bypass = bool(user_input.get(CONF_USE_ADMIN_BYPASS, False))
            raw_uid = str(user_input.get(CONF_USER_ID, default_uid)).strip() or default_uid
            user_id = ADMIN_BYPASS_USER_ID if use_bypass else raw_uid
            password = str(user_input.get("master_password", "")).strip()
            scan_interval = int(user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))

            if not use_bypass and not is_valid_user_uuid(user_id):
                errors["base"] = "invalid_user_id"
            else:
                session = async_get_clientsession(self.hass)
                client = VibeGatewayApiClient(
                    base_url=self._selected_url,
                    session=session,
                    user_id=user_id,
                    gateway_id=gw_id,
                    verify_ssl=self._verify_ssl,
                )

                user_role = "admin" if use_bypass else ""
                user_token = ""
                try:
                    if password:
                        login_resp = await client.async_login(user_id, password)
                        user_role = str(login_resp.get("user_role", "admin"))
                        user_token = str(login_resp.get("token", ""))
                    # Verify poll works with this user_id and discover any existing 36-char UUID
                    poll_resp = await client.async_poll_all()
                    users = (
                        poll_resp.get("server_data", {}).get("users")
                        if isinstance(poll_resp.get("server_data"), dict)
                        else []
                    )
                    cli_user_id = (
                        user_id
                        if is_valid_user_uuid(user_id)
                        else pick_cli_user_uuid(users)
                    )
                except VibeGatewayAuthError:
                    errors["base"] = "invalid_auth"
                except VibeGatewayConnectionError:
                    errors["base"] = "cannot_connect"
                except VibeGatewayError:
                    errors["base"] = "unknown"
                else:
                    self._pending_entry_data = {
                        CONF_BASE_URL: self._selected_url,
                        CONF_GATEWAY_ID: gw_id,
                        CONF_GATEWAY_WIFI_ID: self._selected_gateway.get(
                            "gateway_wifi_id"
                        ),
                        CONF_GATEWAY_VERSION: self._selected_gateway.get(
                            "gateway_version"
                        ),
                        CONF_USER_ID: user_id,
                        CONF_CLI_USER_ID: cli_user_id,
                        CONF_USER_ROLE: user_role,
                        CONF_USER_TOKEN: user_token,
                        CONF_USE_ADMIN_BYPASS: use_bypass,
                        CONF_VERIFY_SSL: self._verify_ssl,
                        CONF_SCAN_INTERVAL: scan_interval,
                    }
                    return await self.async_step_mqtt()

        return self.async_show_form(
            step_id="auth",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USER_ID, default=default_uid): str,
                    vol.Optional("master_password", default=""): str,
                    vol.Optional(CONF_USE_ADMIN_BYPASS, default=False): bool,
                    vol.Optional(
                        CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                }
            ),
            description_placeholders={"gateway_id": gw_id, "url": self._selected_url},
            errors=errors,
        )

    async def async_step_mqtt(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure local Mosquitto MQTT broker for real-time control and push state."""
        errors: dict[str, str] = {}
        gw_id = str(self._pending_entry_data.get(CONF_GATEWAY_ID, ""))

        if user_input is not None:
            mqtt_enabled = bool(user_input.get(CONF_MQTT_ENABLED, DEFAULT_MQTT_ENABLED))
            mqtt_host = str(user_input.get(CONF_MQTT_HOST, "")).strip()
            mqtt_port = int(user_input.get(CONF_MQTT_PORT, DEFAULT_MQTT_PORT))
            mqtt_username = str(user_input.get(CONF_MQTT_USERNAME, "")).strip()
            mqtt_password = str(user_input.get(CONF_MQTT_PASSWORD, ""))

            if mqtt_enabled:
                if not mqtt_host:
                    errors["base"] = "mqtt_host_required"
                elif not await async_probe_tcp(mqtt_host, mqtt_port, timeout_s=2.0):
                    errors["base"] = "mqtt_cannot_connect"

            if not errors:
                data = {
                    **self._pending_entry_data,
                    CONF_MQTT_ENABLED: mqtt_enabled,
                    CONF_MQTT_HOST: mqtt_host,
                    CONF_MQTT_PORT: mqtt_port,
                    CONF_MQTT_USERNAME: mqtt_username,
                    CONF_MQTT_PASSWORD: mqtt_password,
                }
                return self.async_create_entry(
                    title=f"VibeGateway ({gw_id[-6:]})",
                    data=data,
                )

        detected_host = await async_detect_mqtt_broker(
            base_url=self._selected_url, port=DEFAULT_MQTT_PORT
        )
        default_host = detected_host or DEFAULT_MQTT_HOST
        default_enabled = detected_host is not None

        return self.async_show_form(
            step_id="mqtt",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_MQTT_ENABLED, default=default_enabled): bool,
                    vol.Optional(CONF_MQTT_HOST, default=default_host): str,
                    vol.Optional(CONF_MQTT_PORT, default=DEFAULT_MQTT_PORT): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                    vol.Optional(
                        CONF_MQTT_USERNAME, default=DEFAULT_MQTT_USERNAME
                    ): str,
                    vol.Optional(
                        CONF_MQTT_PASSWORD, default=DEFAULT_MQTT_PASSWORD
                    ): str,
                }
            ),
            description_placeholders={
                "detected": detected_host or "none detected (enter host IP)"
            },
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when credentials/permissions fail."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt user for fresh master password / user_id."""
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None
        entry = self._reauth_entry

        if user_input is not None:
            use_bypass = bool(user_input.get(CONF_USE_ADMIN_BYPASS, False))
            gw_id = entry.data.get(CONF_GATEWAY_ID, "")
            default_uid = (
                entry.data.get(CONF_USER_ID)
                if is_valid_user_uuid(entry.data.get(CONF_USER_ID))
                else default_ha_user_uuid(gw_id)
            )
            raw_uid = str(user_input.get(CONF_USER_ID, default_uid)).strip() or default_uid
            user_id = ADMIN_BYPASS_USER_ID if use_bypass else raw_uid
            password = str(user_input.get("master_password", "")).strip()
            if not use_bypass and not is_valid_user_uuid(user_id):
                errors["base"] = "invalid_user_id"
            else:
                client = VibeGatewayApiClient(
                    base_url=entry.data[CONF_BASE_URL],
                    session=async_get_clientsession(self.hass),
                    user_id=user_id,
                    gateway_id=gw_id,
                    verify_ssl=entry.data.get(CONF_VERIFY_SSL, False),
                )
                try:
                    user_role = "admin" if use_bypass else ""
                    user_token = ""
                    if password:
                        resp = await client.async_login(user_id, password)
                        user_role = str(resp.get("user_role", "admin"))
                        user_token = str(resp.get("token", ""))
                    poll_resp = await client.async_poll_all()
                    users = (
                        poll_resp.get("server_data", {}).get("users")
                        if isinstance(poll_resp.get("server_data"), dict)
                        else []
                    )
                    cli_user_id = (
                        user_id
                        if is_valid_user_uuid(user_id)
                        else pick_cli_user_uuid(users)
                    )
                except VibeGatewayAuthError:
                    errors["base"] = "invalid_auth"
                except VibeGatewayConnectionError:
                    errors["base"] = "cannot_connect"
                except VibeGatewayError:
                    errors["base"] = "unknown"
                else:
                    new_data = {
                        **entry.data,
                        CONF_USER_ID: user_id,
                        CONF_CLI_USER_ID: cli_user_id,
                        CONF_USER_ROLE: user_role,
                        CONF_USER_TOKEN: user_token,
                        CONF_USE_ADMIN_BYPASS: use_bypass,
                    }
                    self.hass.config_entries.async_update_entry(entry, data=new_data)
                    await self.hass.config_entries.async_reload(entry.entry_id)
                    return self.async_abort(reason="reauth_successful")

        gw_id = entry.data.get(CONF_GATEWAY_ID, "")
        suggested_uid = (
            entry.data.get(CONF_USER_ID)
            if is_valid_user_uuid(entry.data.get(CONF_USER_ID))
            else default_ha_user_uuid(gw_id)
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USER_ID, default=suggested_uid): str,
                    vol.Optional("master_password", default=""): str,
                    vol.Optional(
                        CONF_USE_ADMIN_BYPASS,
                        default=entry.data.get(CONF_USE_ADMIN_BYPASS, False),
                    ): bool,
                }
            ),
            errors=errors,
        )


class VibeGatewayOptionsFlow(OptionsFlow):
    """Interactive UI management flow for rooms, devices, scenes, schedules, reminders."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._entry = config_entry
        self._scan_room_id: str | None = None
        self._wifi_scan_result: dict[str, Any] = {}
        self._pending_scan_device: dict[str, Any] = {}
        self._pending_scan_base_name: str = ""
        self._pending_scan_channels: list[str] = []
        # Scene create/edit wizard state
        self._scene_edit_id: str | None = None
        self._scene_room_id: str = ""
        self._scene_name: str = ""
        self._scene_selected_targets: list[str] = []
        self._scene_room_sections: dict[str, list[str]] = {}
        self._scene_state_fields: dict[str, str] = {}
        # Scene selector onboarding/config return target
        self._pending_scene_selector_id: str | None = None

    @property
    def _coordinator(self):
        return self._entry.runtime_data

    @property
    def _client(self) -> VibeGatewayApiClient:
        return self._coordinator.client

    def _room_choices(self, *, exclude_home: bool = False) -> list[tuple[str, str]]:
        rooms = self._coordinator.data.get("rooms", {}) if self._coordinator.data else {}
        choices: list[tuple[str, str]] = []
        gw_id = self._coordinator.gateway_id
        for room_id, room in rooms.items():
            if exclude_home and room_id == f"{gw_id}-000000000000000":
                continue
            name = room.get("room_name") or room_id
            choices.append((room_id, str(name)))
        return choices

    def _device_choices(
        self,
        *,
        include_wifi: bool = False,
        include_sensors: bool = False,
        include_remotes_only: bool = False,
    ) -> list[tuple[str, str]]:
        data = self._coordinator.data or {}
        choices: list[tuple[str, str]] = []
        if not include_remotes_only:
            for dev_id, dev in data.get("devices", {}).items():
                name = dev.get("device_name") or dev_id
                room = self._coordinator.get_room_name(dev.get("room_id"))
                dtype = dev.get("device_type", "device")
                label = f"{name} [{dtype}]" + (f" ({room})" if room else "")
                choices.append(
                    (f"dev:{dev_id}" if (include_wifi or include_sensors) else dev_id, label)
                )
            if include_wifi:
                for wid, dev in data.get("wifi_devices", {}).items():
                    name = dev.get("wifi_device_name") or wid
                    room = self._coordinator.get_room_name(dev.get("room_id"))
                    dtype = dev.get("wifi_device_type", "wifi")
                    label = f"{name} [wifi:{dtype}]" + (f" ({room})" if room else "")
                    choices.append((f"wifi:{wid}", label))
        if include_sensors or include_remotes_only:
            for sid, sdev in data.get("sensors", {}).items():
                dtype = str(sdev.get("device_type", "sensor")).strip()
                if include_remotes_only and dtype not in REMOTE_TYPES:
                    continue
                name = sdev.get("device_name") or sid
                room = self._coordinator.get_room_name(sdev.get("room_id"))
                label = f"{name} [{dtype}]" + (f" ({room})" if room else "")
                prefix = "remote:" if dtype in REMOTE_TYPES else "sensor:"
                choices.append((f"{prefix}{sid}", label))
        return choices

    def _scene_selector_choices(self) -> list[tuple[str, str]]:
        data = self._coordinator.data or {}
        choices: list[tuple[str, str]] = []
        for sid, sdev in data.get("sensors", {}).items():
            if str(sdev.get("device_type", "")).strip() in SCENE_SELECTOR_TYPES:
                name = sdev.get("device_name") or f"Scene Selector {sid[-4:]}"
                room = self._coordinator.get_room_name(sdev.get("room_id"))
                label = f"{name}" + (f" ({room})" if room else "")
                choices.append((sid, label))
        return choices

    def _reset_scene_editor(self) -> None:
        self._scene_edit_id = None
        self._scene_room_id = ""
        self._scene_name = ""
        self._scene_selected_targets = []
        self._scene_room_sections = {}
        self._scene_state_fields = {}

    def _get_scene_saved_maps(
        self, scene_id: str | None
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        data = self._coordinator.data or {}
        if not scene_id:
            return {}, {}, {}
        saved_dev = {
            str(r["device_id"]): r
            for r in data.get("scene_devices", {}).get(scene_id, [])
            if isinstance(r, dict) and r.get("device_id")
        }
        saved_wifi = {
            str(r["wifi_device_id"]): r
            for r in data.get("scene_wifi", {}).get(scene_id, [])
            if isinstance(r, dict) and r.get("wifi_device_id")
        }
        saved_rgbw = {
            str(r["device_id"]): r
            for r in data.get("scene_rgbw", {}).get(scene_id, [])
            if isinstance(r, dict) and r.get("device_id")
        }
        return saved_dev, saved_wifi, saved_rgbw

    def _scene_choices(self) -> list[tuple[str, str]]:
        data = self._coordinator.data or {}
        return [
            (
                sid,
                f"{sc.get('scene_name') or sid}"
                + (
                    f" ({self._coordinator.get_room_name(sc.get('room_id'))})"
                    if sc.get("room_id")
                    else ""
                ),
            )
            for sid, sc in data.get("scenes", {}).items()
        ]

    def _schedule_choices(self) -> list[tuple[str, str]]:
        data = self._coordinator.data or {}
        choices: list[tuple[str, str]] = []
        for sid, sch in data.get("schedules", {}).items():
            state_lbl = "ON" if str(sch.get("is_enabled", "0")) == "1" else "OFF"
            choices.append(
                (
                    sid,
                    f"{sch.get('type', 'schedule')} @ {sch.get('start_time', '?')} [{state_lbl}] ({sid[-6:]})",
                )
            )
        return choices

    def _reminder_choices(self) -> list[tuple[str, str]]:
        data = self._coordinator.data or {}
        choices: list[tuple[str, str]] = []
        for rid, rem in data.get("reminders", {}).items():
            state_lbl = "ON" if str(rem.get("enable", "0")) == "1" else "OFF"
            choices.append(
                (rid, f"{rem.get('duration', '?')} [{state_lbl}] ({rid[-6:]})")
            )
        return choices

    async def _finish_and_reload(self) -> ConfigFlowResult:
        await self._coordinator.async_refresh()
        self.hass.async_create_task(
            self.hass.config_entries.async_reload(self._entry.entry_id)
        )
        return self.async_create_entry(title="", data=dict(self._entry.options))

    # ------------------------------------------------------------------
    # Root menu
    # ------------------------------------------------------------------

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show top-level management menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "rooms",
                "rf_scan_start",
                "wifi_menu",
                "devices_menu",
                "scenes_menu",
                "schedules_menu",
                "reminders_menu",
                "gateway_menu",
            ],
        )

    # ------------------------------------------------------------------
    # Rooms
    # ------------------------------------------------------------------

    async def async_step_rooms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="rooms",
            menu_options=[
                "room_create",
                "room_rename",
                "room_state",
                "room_night_mode",
                "room_delete",
            ],
        )

    async def async_step_room_create(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_save_room(user_input["room_name"].strip())
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Create room failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="room_create",
            data_schema=vol.Schema({vol.Required("room_name"): str}),
            errors=errors,
        )

    async def async_step_room_rename(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices(exclude_home=True)
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_save_room(
                    user_input["room_name"].strip(),
                    room_id=user_input["room_id"],
                )
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Rename room failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="room_rename",
            data_schema=vol.Schema(
                {
                    vol.Required("room_id"): _select_options(choices),
                    vol.Required("room_name"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_room_state(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices()
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._coordinator.async_set_room_state(
                    user_input["room_id"], user_input["room_state"]
                )
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Room state failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="room_state",
            data_schema=vol.Schema(
                {
                    vol.Required("room_id"): _select_options(choices),
                    vol.Required("room_state", default="on"): _select_options(
                        [("on", "On"), ("off", "Off")]
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_room_night_mode(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices()
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._coordinator.async_set_room_night_mode(
                    user_input["room_id"], user_input["room_night_mode"]
                )
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Room night mode failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="room_night_mode",
            data_schema=vol.Schema(
                {
                    vol.Required("room_id"): _select_options(choices),
                    vol.Required("room_night_mode", default="on"): _select_options(
                        [("on", "On"), ("off", "Off")]
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_room_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices(exclude_home=True)
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_delete_room(user_input["room_id"])
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Delete room failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="room_delete",
            data_schema=vol.Schema(
                {vol.Required("room_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # RF / Serial / ESP-NOW device scan & add
    # ------------------------------------------------------------------

    async def async_step_rf_scan_start(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices()
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            self._scan_room_id = user_input["room_id"]
            wait_s = int(user_input.get("wait_seconds", 10))
            try:
                await self._coordinator.async_search_devices(self._scan_room_id)
                self._coordinator.set_scan_state(True, self._scan_room_id)
                if wait_s > 0:
                    await asyncio.sleep(wait_s)
                return await self.async_step_rf_scan_select()
            except VibeGatewayError as err:
                _LOGGER.error("Start device scan failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="rf_scan_start",
            data_schema=vol.Schema(
                {
                    vol.Required("room_id"): _select_options(choices),
                    vol.Optional("wait_seconds", default=10): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=60)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_rf_scan_select(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        room_id = self._scan_room_id or ""
        scanned = await self._client.async_poll_scanned_devices(room_id)
        scanned_by_id = {
            str(d["device_id"]): d for d in scanned if d.get("device_id")
        }
        if user_input is not None:
            action = user_input.get("action", "add")
            try:
                if action == "cancel":
                    await self._coordinator.async_cancel_device_scan()
                    self._coordinator.set_scan_state(False)
                    await self._coordinator.async_request_refresh()
                    return self.async_abort(reason="scan_cancelled")
                if action == "rescan":
                    await self._coordinator.async_search_devices(
                        room_id, is_progress=True
                    )
                    await asyncio.sleep(5)
                    return await self.async_step_rf_scan_select()
                dev_id = user_input.get("device_id", "")
                if not dev_id:
                    errors["base"] = "no_scanned_devices"
                elif action == "delete_scanned":
                    await self._coordinator.async_delete_scanned_device(dev_id)
                    return await self.async_step_rf_scan_select()
                else:
                    selected = scanned_by_id.get(dev_id, {"device_id": dev_id})
                    dtype = str(selected.get("device_type", "")).strip()
                    self._pending_scan_device = dict(selected)
                    self._pending_scan_base_name = user_input.get(
                        "device_name", ""
                    ).strip()
                    self._pending_scan_channels = expand_device_channels(dev_id, dtype)
                    return await self.async_step_rf_scan_name()
            except VibeGatewayError as err:
                _LOGGER.error("RF scan action failed: %s", err)
                errors["base"] = "api_error"

        if not scanned:
            return self.async_show_form(
                step_id="rf_scan_select",
                data_schema=vol.Schema(
                    {
                        vol.Required("action", default="rescan"): _select_options(
                            [
                                ("rescan", "Poll / Scan again"),
                                ("cancel", "Cancel scan"),
                            ]
                        )
                    }
                ),
                description_placeholders={"count": "0"},
                errors=errors,
            )

        dev_options: list[tuple[str, str]] = []
        for dev_id, d in scanned_by_id.items():
            dtype = str(d.get("device_type", "device")).strip() or "device"
            ch_count = len(expand_device_channels(dev_id, dtype))
            suffix = f" ({ch_count} switches)" if ch_count > 1 else ""
            dev_options.append((dev_id, f"{dtype}{suffix} — {dev_id}"))

        return self.async_show_form(
            step_id="rf_scan_select",
            data_schema=vol.Schema(
                {
                    vol.Required("action", default="add"): _select_options(
                        [
                            ("add", "Add selected device"),
                            ("delete_scanned", "Delete selected scanned entry"),
                            ("rescan", "Poll / Scan again"),
                            ("cancel", "Cancel scan"),
                        ]
                    ),
                    vol.Optional("device_id", default=dev_options[0][0]): _select_options(
                        dev_options
                    ),
                    vol.Optional("device_name", default=""): str,
                }
            ),
            description_placeholders={"count": str(len(dev_options))},
            errors=errors,
        )

    async def async_step_rf_scan_name(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt user to name each channel (4/2/1) for the selected scanned device."""
        if not self._pending_scan_device:
            return await self.async_step_rf_scan_select()

        scanned_id = str(self._pending_scan_device.get("device_id", "")).strip()
        dtype = str(self._pending_scan_device.get("device_type", "")).strip()
        is_scene_selector = dtype in SCENE_SELECTOR_TYPES
        channels = (
            [scanned_id]
            if is_scene_selector
            else (self._pending_scan_channels or expand_device_channels(scanned_id, dtype))
        )
        defaults = build_default_channel_names(
            dtype, len(channels), self._pending_scan_base_name
        )
        errors: dict[str, str] = {}

        if user_input is not None:
            names_by_id = {
                ch_id: (
                    str(user_input.get(f"device_name_{idx + 1}", "")).strip()
                    or defaults[idx]
                )
                for idx, ch_id in enumerate(channels)
            }
            try:
                if is_scene_selector:
                    await self._coordinator.async_add_device(
                        device_id=scanned_id,
                        device_name=names_by_id[scanned_id],
                        action_type=1,
                    )
                    self._pending_scan_device = {}
                    self._pending_scan_base_name = ""
                    self._pending_scan_channels = []
                    self._coordinator.set_scan_state(False)
                    await self._coordinator.async_refresh()
                    self._pending_scene_selector_id = scanned_id
                    return await self.async_step_scene_selector_assign()

                await self._coordinator.async_add_device_channels(
                    scanned_device_id=scanned_id,
                    device_type=dtype,
                    channel_names=names_by_id,
                    base_name=self._pending_scan_base_name,
                )
                self._pending_scan_device = {}
                self._pending_scan_base_name = ""
                self._pending_scan_channels = []
                self._coordinator.set_scan_state(False)
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Add scanned device channels failed: %s", err)
                errors["base"] = "api_error"

        schema: dict[Any, Any] = {}
        for idx in range(len(channels)):
            field_key = f"device_name_{idx + 1}"
            default_val = (
                user_input.get(field_key, defaults[idx])
                if user_input is not None
                else defaults[idx]
            )
            schema[vol.Optional(field_key, default=default_val)] = str

        channel_list = (
            "• Single device (4 colored buttons: 🔴 A Red, 🔵 B Blue, 🟢 C Green, 🟡 D Yellow — "
            f"configured in the next step): {scanned_id}"
            if is_scene_selector
            else "\n".join(
                f"• Switch {idx + 1}: {ch_id}" for idx, ch_id in enumerate(channels)
            )
        )
        return self.async_show_form(
            step_id="rf_scan_name",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "device_type": dtype or "unknown",
                "count": str(len(channels)),
                "scanned_id": scanned_id,
                "channel_list": channel_list,
            },
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Wi-Fi device scan & add
    # ------------------------------------------------------------------

    async def async_step_wifi_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="wifi_menu",
            menu_options=["wifi_scan", "wifi_add"],
        )

    async def async_step_wifi_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._wifi_scan_result = await self._client.async_scan_wifi_device(
                    user_input["device_key"].strip()
                )
                return await self.async_step_wifi_add()
            except VibeGatewayError as err:
                _LOGGER.error("Wi-Fi device scan failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="wifi_scan",
            data_schema=vol.Schema({vol.Required("device_key"): str}),
            errors=errors,
        )

    async def async_step_wifi_add(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices()
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        default_id = str(
            self._wifi_scan_result.get("wifi_device_id")
            or self._wifi_scan_result.get("device_id")
            or self._wifi_scan_result.get("mac")
            or ""
        )
        if user_input is not None:
            try:
                await self._client.async_add_wifi_device(
                    wifi_device_id=user_input["wifi_device_id"].strip(),
                    wifi_device_name=user_input["wifi_device_name"].strip(),
                    wifi_device_type=user_input["wifi_device_type"],
                    room_id=user_input["room_id"],
                )
                self._wifi_scan_result = {}
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Add Wi-Fi device failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="wifi_add",
            data_schema=vol.Schema(
                {
                    vol.Required("wifi_device_id", default=default_id): str,
                    vol.Required("wifi_device_name"): str,
                    vol.Required("wifi_device_type", default="vayu"): _select_options(
                        [(t, t.upper()) for t in WIFI_DEVICE_TYPES]
                    ),
                    vol.Required("room_id"): _select_options(choices),
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Device management (rename, freeze, transfer, delete)
    # ------------------------------------------------------------------

    async def async_step_devices_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="devices_menu",
            menu_options=[
                "device_rename",
                "device_freeze",
                "device_transfer",
                "scene_selector_configure",
                "device_delete",
            ],
        )

    async def async_step_device_rename(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._device_choices(include_wifi=True, include_sensors=True)
        if not choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_id = user_input["target"]
            if raw_id.startswith("wifi:"):
                entity_type, entity_id = "wifi_device", raw_id[5:]
            elif raw_id.startswith("remote:"):
                entity_type, entity_id = "remote", raw_id[7:]
            elif raw_id.startswith("sensor:"):
                entity_type, entity_id = "sensor", raw_id[7:]
            else:
                entity_type, entity_id = "device", raw_id[4:]
            try:
                await self._client.async_rename_entity(
                    entity_type, entity_id, user_input["name"].strip()
                )
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Rename device failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="device_rename",
            data_schema=vol.Schema(
                {
                    vol.Required("target"): _select_options(choices),
                    vol.Required("name"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_device_freeze(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._device_choices(include_wifi=True)
        if not choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_id = user_input["target"]
            frozen = bool(user_input.get("frozen", True))
            try:
                if raw_id.startswith("wifi:"):
                    await self._client.async_set_wifi_device_frozen(raw_id[5:], frozen)
                else:
                    await self._client.async_set_device_frozen(raw_id[4:], frozen)
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Freeze device failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="device_freeze",
            data_schema=vol.Schema(
                {
                    vol.Required("target"): _select_options(choices),
                    vol.Required("frozen", default=True): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_device_transfer(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        dev_choices = self._device_choices(include_wifi=False)
        room_choices = self._room_choices()
        if not dev_choices or not room_choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_transfer_devices(
                    user_input["room_id"], [user_input["device_id"]]
                )
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Transfer device failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="device_transfer",
            data_schema=vol.Schema(
                {
                    vol.Required("device_id"): _select_options(dev_choices),
                    vol.Required("room_id"): _select_options(room_choices),
                }
            ),
            errors=errors,
        )

    async def async_step_scene_selector_configure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_selector_choices()
        if not choices:
            return self.async_abort(reason="no_scene_selectors")
        if user_input is not None:
            self._pending_scene_selector_id = user_input["remote_id"]
            return await self.async_step_scene_selector_assign()
        return self.async_show_form(
            step_id="scene_selector_configure",
            data_schema=vol.Schema(
                {vol.Required("remote_id"): _select_options(choices)}
            ),
        )

    async def async_step_scene_selector_empty(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="scene_selector_empty",
            menu_options=[
                "scene_selector_create_scene",
                "scene_selector_finish",
            ],
        )

    async def async_step_scene_selector_create_scene(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_scene_create()

    async def async_step_scene_selector_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._pending_scene_selector_id = None
        return await self._finish_and_reload()

    async def async_step_scene_selector_assign(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        remote_id = self._pending_scene_selector_id
        if not remote_id:
            return await self.async_step_scene_selector_configure()

        scene_choices = self._scene_choices()
        if not scene_choices:
            return await self.async_step_scene_selector_empty()

        dropdown_choices = [(REMOTE_DEVICE_NONE, "None (unassigned)"), *scene_choices]
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("create_scene_first"):
                return await self.async_step_scene_create()
            try:
                for btn in SCENE_SELECTOR_BUTTONS:
                    key = btn["key"]
                    chosen = str(user_input.get(key, REMOTE_DEVICE_NONE)).strip()
                    await self._coordinator.async_set_scene_selector_key(
                        remote_id,
                        key,
                        None if chosen == REMOTE_DEVICE_NONE else chosen,
                    )
                self._pending_scene_selector_id = None
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Configure scene_selector failed: %s", err)
                errors["base"] = "api_error"

        schema: dict[Any, Any] = {}
        for btn in SCENE_SELECTOR_BUTTONS:
            key = btn["key"]
            current = (
                self._coordinator.get_remote_scene_id(remote_id, key)
                or REMOTE_DEVICE_NONE
            )
            schema[vol.Required(key, default=current)] = _select_options(
                dropdown_choices
            )
        schema[vol.Optional("create_scene_first", default=False)] = bool

        sensor = (self._coordinator.data or {}).get("sensors", {}).get(remote_id, {})
        selector_name = str(sensor.get("device_name") or remote_id[-6:])
        return self.async_show_form(
            step_id="scene_selector_assign",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "device_name": selector_name,
                "device_id": remote_id,
            },
            errors=errors,
        )

    async def async_step_device_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._device_choices(include_wifi=True, include_sensors=True)
        # Filter out non-remote sensors since /remote/delete handles remotes/scene_selectors
        # and /device/delete handles devices table rows.
        choices = [c for c in choices if not c[0].startswith("sensor:")]
        if not choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_id = user_input["target"]
            try:
                if raw_id.startswith("wifi:"):
                    await self._client.async_delete_wifi_device(raw_id[5:])
                elif raw_id.startswith("remote:"):
                    await self._client.async_delete_remote(raw_id[7:])
                else:
                    await self._client.async_delete_device(raw_id[4:])
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Delete device failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="device_delete",
            data_schema=vol.Schema(
                {vol.Required("target"): _select_options(choices)}
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Scenes
    # ------------------------------------------------------------------

    async def async_step_scenes_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="scenes_menu",
            menu_options=[
                "scene_create",
                "scene_edit",
                "scene_activate",
                "scene_rename",
                "scene_delete",
            ],
        )

    async def async_step_scene_create(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._room_choices()
        if not choices:
            return self.async_abort(reason="no_rooms")
        errors: dict[str, str] = {}
        if user_input is not None:
            room_id = user_input["room_id"]
            scene_name = user_input["scene_name"].strip()
            devs, wifi_devs = self._coordinator.get_room_devices(room_id)
            if not scene_name:
                errors["base"] = "scene_name_required"
            elif not devs and not wifi_devs:
                errors["base"] = "no_devices_in_room"
            else:
                self._reset_scene_editor()
                self._scene_edit_id = None
                self._scene_room_id = room_id
                self._scene_name = scene_name
                return await self.async_step_scene_devices()
        return self.async_show_form(
            step_id="scene_create",
            data_schema=vol.Schema(
                {
                    vol.Required("room_id"): _select_options(choices),
                    vol.Required("scene_name"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_scene_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_choices()
        if not choices:
            return self.async_abort(reason="no_scenes")
        errors: dict[str, str] = {}
        if user_input is not None:
            scene_id = user_input["scene_id"]
            scene = (self._coordinator.data or {}).get("scenes", {}).get(scene_id, {})
            room_id = str(scene.get("room_id", ""))
            devs, wifi_devs = self._coordinator.get_room_devices(room_id)
            if not devs and not wifi_devs:
                errors["base"] = "no_devices_in_room"
            else:
                self._reset_scene_editor()
                self._scene_edit_id = scene_id
                self._scene_room_id = room_id
                self._scene_name = str(scene.get("scene_name", "")).strip()
                return await self.async_step_scene_devices()
        return self.async_show_form(
            step_id="scene_edit",
            data_schema=vol.Schema(
                {vol.Required("scene_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    async def async_step_scene_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not self._scene_room_id:
            return await self.async_step_scenes_menu()

        room_id = self._scene_room_id
        is_home = is_home_room_id(room_id, self._coordinator.gateway_id)
        devices, wifi_devices = self._coordinator.get_room_devices(room_id)
        saved_dev, saved_wifi, _ = self._get_scene_saved_maps(self._scene_edit_id)
        errors: dict[str, str] = {}

        # Group items by room_id
        grouped: dict[str, list[tuple[str, str, bool]]] = {}
        room_order: list[str] = []

        def _append(item_room_id: str, target_key: str, label: str, default_checked: bool) -> None:
            if item_room_id not in grouped:
                grouped[item_room_id] = []
                room_order.append(item_room_id)
            grouped[item_room_id].append((target_key, label, default_checked))

        for dev in devices:
            did = str(dev["device_id"])
            rid = str(dev.get("room_id", ""))
            name = str(dev.get("device_name") or did[-6:])
            dtype = str(dev.get("device_type") or "device")
            live_on = _is_device_on(dev.get("device_state"))
            live_txt = "ON" if live_on else "OFF"
            if self._scene_edit_id and did in saved_dev:
                saved_on = _is_device_on(saved_dev[did].get("device_state"))
                saved_txt = "ON" if saved_on else "OFF"
                state_lbl = (
                    f"saved {saved_txt}"
                    if saved_on == live_on
                    else f"saved {saved_txt} (now {live_txt})"
                )
                checked = True
            else:
                state_lbl = f"currently {live_txt}"
                checked = self._scene_edit_id is None
            _append(rid, f"dev:{did}", f"{name} [{dtype}] — {state_lbl}", checked)

        for wdev in wifi_devices:
            wid = str(wdev["wifi_device_id"])
            rid = str(wdev.get("room_id", ""))
            name = str(wdev.get("wifi_device_name") or wid[-6:])
            wtype = str(wdev.get("wifi_device_type") or "wifi")
            live_attrs = _parse_wifi_attrs(wdev.get("wifi_device_attributes"))
            live_on = _is_device_on(live_attrs.get("state"))
            live_txt = "ON" if live_on else "OFF"
            if self._scene_edit_id and wid in saved_wifi:
                saved_attrs = _parse_wifi_attrs(
                    saved_wifi[wid].get("wifi_device_attributes")
                )
                saved_on = _is_device_on(saved_attrs.get("state"))
                saved_txt = "ON" if saved_on else "OFF"
                state_lbl = (
                    f"saved {saved_txt}"
                    if saved_on == live_on
                    else f"saved {saved_txt} (now {live_txt})"
                )
                checked = True
            else:
                state_lbl = f"currently {live_txt}"
                checked = self._scene_edit_id is None
            _append(rid, f"wifi:{wid}", f"{name} [wifi:{wtype}] — {state_lbl}", checked)

        section_helper = getattr(data_entry_flow, "section", None)
        use_sections = is_home and section_helper is not None and len(room_order) > 1

        if user_input is not None:
            new_name = str(user_input.get("scene_name", "")).strip()
            selected: list[str] = []
            if use_sections:
                for sec_key in self._scene_room_sections:
                    sec_data = user_input.get(sec_key)
                    if isinstance(sec_data, dict):
                        selected.extend(sec_data.get("selected_devices") or [])
            else:
                selected = list(user_input.get("selected_devices") or [])

            if not new_name:
                errors["base"] = "scene_name_required"
            elif not selected:
                errors["base"] = "no_devices_selected"
            else:
                self._scene_name = new_name
                self._scene_selected_targets = selected
                return await self.async_step_scene_states()

        schema: dict[Any, Any] = {
            vol.Required("scene_name", default=self._scene_name): str,
        }
        self._scene_room_sections = {}

        if use_sections and section_helper is not None:
            room_name_counts: dict[str, int] = {}
            for rid in room_order:
                rname = self._coordinator.get_room_name(rid) or f"Room {rid[-6:]}"
                room_name_counts[rname] = room_name_counts.get(rname, 0) + 1
            for rid in room_order:
                rname = self._coordinator.get_room_name(rid) or f"Room {rid[-6:]}"
                sec_key = (
                    f"{rname} [{rid[-4:]}]"
                    if room_name_counts[rname] > 1
                    else rname
                )
                items = grouped[rid]
                opts = [(k, lbl) for k, lbl, _ in items]
                defaults = [k for k, _, ch in items if ch]
                self._scene_room_sections[sec_key] = [k for k, _, _ in items]
                schema[vol.Required(sec_key)] = section_helper(
                    vol.Schema(
                        {
                            vol.Optional(
                                "selected_devices", default=defaults
                            ): _checkbox_options(opts)
                        }
                    ),
                    {"collapsed": False},
                )
        else:
            flat_opts: list[tuple[str, str]] = []
            flat_defaults: list[str] = []
            for rid in room_order:
                rname = self._coordinator.get_room_name(rid) or f"Room {rid[-6:]}"
                prefix = f"{rname} · " if is_home else ""
                for k, lbl, ch in grouped[rid]:
                    flat_opts.append((k, f"{prefix}{lbl}"))
                    if ch:
                        flat_defaults.append(k)
            schema[vol.Optional("selected_devices", default=flat_defaults)] = (
                _checkbox_options(flat_opts)
            )

        room_label = (
            "Home (all rooms)"
            if is_home
            else (self._coordinator.get_room_name(room_id) or room_id)
        )
        return self.async_show_form(
            step_id="scene_devices",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "room_name": room_label,
                "mode": "Edit" if self._scene_edit_id else "Create",
            },
            errors=errors,
        )

    async def async_step_scene_states(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not self._scene_room_id or not self._scene_selected_targets:
            return await self.async_step_scenes_menu()

        data = self._coordinator.data or {}
        is_home = is_home_room_id(self._scene_room_id, self._coordinator.gateway_id)
        saved_dev, saved_wifi, saved_rgbw = self._get_scene_saved_maps(
            self._scene_edit_id
        )
        live_rgbw = data.get("rgbw", {})
        errors: dict[str, str] = {}

        # Build human-readable unique field labels mapped to target keys (dev:/wifi:)
        selected_set = set(self._scene_selected_targets)
        devices, wifi_devices = self._coordinator.get_room_devices(self._scene_room_id)
        ordered_items: list[tuple[str, str, str, bool]] = []
        raw_base_counts: dict[str, int] = {}

        for dev in devices:
            did = str(dev["device_id"])
            tkey = f"dev:{did}"
            if tkey not in selected_set:
                continue
            rname = self._coordinator.get_room_name(dev.get("room_id"))
            name = str(dev.get("device_name") or did[-6:])
            prefix = f"{rname} · " if (is_home and rname) else ""
            if self._scene_edit_id and did in saved_dev:
                default_on = _is_device_on(saved_dev[did].get("device_state"))
            else:
                default_on = _is_device_on(dev.get("device_state"))
            base = f"{prefix}{name}"
            raw_base_counts[base] = raw_base_counts.get(base, 0) + 1
            ordered_items.append((tkey, did, base, default_on))

        for wdev in wifi_devices:
            wid = str(wdev["wifi_device_id"])
            tkey = f"wifi:{wid}"
            if tkey not in selected_set:
                continue
            rname = self._coordinator.get_room_name(wdev.get("room_id"))
            name = str(wdev.get("wifi_device_name") or wid[-6:])
            prefix = f"{rname} · " if (is_home and rname) else ""
            if self._scene_edit_id and wid in saved_wifi:
                attrs = _parse_wifi_attrs(saved_wifi[wid].get("wifi_device_attributes"))
                default_on = _is_device_on(attrs.get("state"))
            else:
                attrs = _parse_wifi_attrs(wdev.get("wifi_device_attributes"))
                default_on = _is_device_on(attrs.get("state"))
            base = f"{prefix}{name}"
            raw_base_counts[base] = raw_base_counts.get(base, 0) + 1
            ordered_items.append((tkey, wid, base, default_on))

        field_to_target: dict[str, str] = {}
        schema: dict[Any, Any] = {}
        for tkey, raw_id, base, default_on in ordered_items:
            field_label = (
                f"{base} [{raw_id[-4:]}]" if raw_base_counts[base] > 1 else base
            )
            field_to_target[field_label] = tkey
            schema[vol.Required(field_label, default=default_on)] = bool

        if user_input is not None:
            dev_payload: list[dict[str, Any]] = []
            wifi_payload: list[dict[str, Any]] = []
            rgbw_payload: list[dict[str, Any]] = []

            all_devs = data.get("devices", {})
            all_wifi = data.get("wifi_devices", {})

            for field_label, tkey in field_to_target.items():
                desired_on = bool(user_input.get(field_label, False))
                state_str = "on" if desired_on else "off"

                if tkey.startswith("dev:"):
                    did = tkey[4:]
                    live = all_devs.get(did, {})
                    saved = saved_dev.get(did, {})
                    if desired_on:
                        raw_int = saved.get("device_intensity")
                        if raw_int in (None, "", 0, "0"):
                            raw_int = live.get("device_intensity")
                        try:
                            intensity = int(raw_int) if raw_int not in (None, "") else INTENSITY_UNCHANGED
                        except (TypeError, ValueError):
                            intensity = INTENSITY_UNCHANGED
                        if intensity <= 0:
                            intensity = INTENSITY_UNCHANGED
                    else:
                        intensity = 0

                    dev_payload.append(
                        {
                            "device_id": did,
                            "device_state": state_str,
                            "device_intensity": intensity,
                        }
                    )

                    dtype = str(live.get("device_type", "")).strip()
                    if dtype in RGBW_DEVICE_TYPES or did in live_rgbw or did in saved_rgbw:
                        s_rgbw = saved_rgbw.get(did) or {}
                        l_rgbw = live_rgbw.get(did) or {}
                        rgbw_payload.append(
                            {
                                "device_id": did,
                                "rgbw_mode": s_rgbw.get("rgbw_mode")
                                or l_rgbw.get("rgbw_mode")
                                or "static",
                                "rgbw_speed": s_rgbw.get("rgbw_speed")
                                or l_rgbw.get("rgbw_speed")
                                or 1,
                                "rgbw_red_intensity": s_rgbw.get(
                                    "rgbw_red_intensity",
                                    l_rgbw.get("red_intensity", 0),
                                ),
                                "rgbw_green_intensity": s_rgbw.get(
                                    "rgbw_green_intensity",
                                    l_rgbw.get("green_intensity", 0),
                                ),
                                "rgbw_blue_intensity": s_rgbw.get(
                                    "rgbw_blue_intensity",
                                    l_rgbw.get("blue_intensity", 0),
                                ),
                                "rgbw_white_intensity": s_rgbw.get(
                                    "rgbw_white_intensity",
                                    l_rgbw.get("white_intensity", 0),
                                ),
                            }
                        )
                elif tkey.startswith("wifi:"):
                    wid = tkey[5:]
                    base_attrs = _parse_wifi_attrs(
                        saved_wifi[wid].get("wifi_device_attributes")
                        if wid in saved_wifi
                        else all_wifi.get(wid, {}).get("wifi_device_attributes")
                    )
                    base_attrs["state"] = state_str
                    wifi_payload.append(
                        {
                            "wifi_device_id": wid,
                            # Scene_model::update_scene expects a JSON string here
                            "wifi_device_attributes": json.dumps(base_attrs),
                        }
                    )

            try:
                if self._scene_edit_id:
                    await self._client.async_update_scene(
                        scene_id=self._scene_edit_id,
                        room_id=self._scene_room_id,
                        devices=dev_payload,
                        scene_name=self._scene_name,
                        wifi_devices=wifi_payload,
                        rgbw_devices=rgbw_payload,
                    )
                else:
                    await self._coordinator.async_create_scene_with_devices(
                        room_id=self._scene_room_id,
                        scene_name=self._scene_name,
                        devices=dev_payload,
                        wifi_devices=wifi_payload,
                        rgbw_devices=rgbw_payload,
                    )
                self._reset_scene_editor()
                if self._pending_scene_selector_id:
                    await self._coordinator.async_refresh()
                    return await self.async_step_scene_selector_assign()
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Save scene failed: %s", err)
                errors["base"] = "api_error"

        return self.async_show_form(
            step_id="scene_states",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "scene_name": self._scene_name,
                "count": str(len(ordered_items)),
            },
            errors=errors,
        )

    async def async_step_scene_activate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_choices()
        if not choices:
            return self.async_abort(reason="no_scenes")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_set_scene(user_input["scene_id"])
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Activate scene failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="scene_activate",
            data_schema=vol.Schema(
                {vol.Required("scene_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    async def async_step_scene_rename(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_choices()
        if not choices:
            return self.async_abort(reason="no_scenes")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_rename_entity(
                    "scene", user_input["scene_id"], user_input["scene_name"].strip()
                )
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Rename scene failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="scene_rename",
            data_schema=vol.Schema(
                {
                    vol.Required("scene_id"): _select_options(choices),
                    vol.Required("scene_name"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_scene_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_choices()
        if not choices:
            return self.async_abort(reason="no_scenes")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_delete_scene(user_input["scene_id"])
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Delete scene failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="scene_delete",
            data_schema=vol.Schema(
                {vol.Required("scene_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Schedules
    # ------------------------------------------------------------------

    async def async_step_schedules_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="schedules_menu",
            menu_options=[
                "schedule_create_device",
                "schedule_create_scene",
                "schedule_toggle",
                "schedule_delete",
            ],
        )

    async def async_step_schedule_create_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._device_choices(include_wifi=False)
        if not choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            payload: dict[str, Any] = {
                "schedule_id": "-1",
                "device_id": user_input["device_id"],
                "start_time": user_input["start_time"].strip(),
                "duration": user_input["duration"].strip(),
                "schedule_set": 1 if user_input.get("enabled", True) else 0,
                "device_state": user_input["device_state"],
                "device_intensity": int(
                    user_input.get("device_intensity", INTENSITY_UNCHANGED)
                ),
            }
            for day in DAYS_OF_WEEK:
                payload[day] = 1 if user_input.get(day, False) else 0
            try:
                await self._client.async_save_schedule(payload)
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Create device schedule failed: %s", err)
                errors["base"] = "api_error"
        schema: dict[Any, Any] = {
            vol.Required("device_id"): _select_options(choices),
            vol.Required("start_time", default="18:30:00"): str,
            vol.Required("duration", default="01:00:00"): str,
            vol.Required("device_state", default="on"): _select_options(
                [(s, s) for s in VALID_DEVICE_STATES]
            ),
            vol.Optional("device_intensity", default=INTENSITY_UNCHANGED): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("enabled", default=True): bool,
        }
        for day in DAYS_OF_WEEK:
            schema[vol.Optional(day, default=True)] = bool
        return self.async_show_form(
            step_id="schedule_create_device",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_schedule_create_scene(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._scene_choices()
        if not choices:
            return self.async_abort(reason="no_scenes")
        errors: dict[str, str] = {}
        if user_input is not None:
            payload: dict[str, Any] = {
                "schedule_id": "-1",
                "scene_id": user_input["scene_id"],
                "start_time": user_input["start_time"].strip(),
                "duration": "00:00:00",
                "schedule_set": 1 if user_input.get("enabled", True) else 0,
            }
            for day in DAYS_OF_WEEK:
                payload[day] = 1 if user_input.get(day, False) else 0
            try:
                await self._client.async_save_schedule(payload)
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Create scene schedule failed: %s", err)
                errors["base"] = "api_error"
        schema: dict[Any, Any] = {
            vol.Required("scene_id"): _select_options(choices),
            vol.Required("start_time", default="20:00:00"): str,
            vol.Optional("enabled", default=True): bool,
        }
        for day in DAYS_OF_WEEK:
            schema[vol.Optional(day, default=True)] = bool
        return self.async_show_form(
            step_id="schedule_create_scene",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_schedule_toggle(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._schedule_choices()
        if not choices:
            return self.async_abort(reason="no_schedules")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_set_schedule(
                    user_input["schedule_id"], bool(user_input.get("enabled", True))
                )
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Toggle schedule failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="schedule_toggle",
            data_schema=vol.Schema(
                {
                    vol.Required("schedule_id"): _select_options(choices),
                    vol.Required("enabled", default=True): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_schedule_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._schedule_choices()
        if not choices:
            return self.async_abort(reason="no_schedules")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_delete_schedule(user_input["schedule_id"])
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Delete schedule failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="schedule_delete",
            data_schema=vol.Schema(
                {vol.Required("schedule_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    async def async_step_reminders_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="reminders_menu",
            menu_options=[
                "reminder_create",
                "reminder_toggle",
                "reminder_delete",
            ],
        )

    async def async_step_reminder_create(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._device_choices(include_wifi=False)
        if not choices:
            return self.async_abort(reason="no_devices")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_save_reminder(
                    device_id=user_input["device_id"],
                    reminder_duration=user_input["reminder_duration"].strip(),
                    reminder_notify=bool(user_input.get("notify", True)),
                    reminder_set=bool(user_input.get("enabled", True)),
                    trigger_once=bool(user_input.get("trigger_once", False)),
                    device_state=user_input["device_state"],
                    device_intensity=int(user_input.get("device_intensity", 0)),
                )
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Create reminder failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="reminder_create",
            data_schema=vol.Schema(
                {
                    vol.Required("device_id"): _select_options(choices),
                    vol.Required("reminder_duration", default="00:30:00"): str,
                    vol.Required("device_state", default="off"): _select_options(
                        [(s, s) for s in VALID_DEVICE_STATES]
                    ),
                    vol.Optional("device_intensity", default=0): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    vol.Optional("notify", default=True): bool,
                    vol.Optional("enabled", default=True): bool,
                    vol.Optional("trigger_once", default=False): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_reminder_toggle(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._reminder_choices()
        if not choices:
            return self.async_abort(reason="no_reminders")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_set_reminder(
                    user_input["reminder_id"], bool(user_input.get("enabled", True))
                )
                await self._coordinator.async_request_refresh()
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Toggle reminder failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="reminder_toggle",
            data_schema=vol.Schema(
                {
                    vol.Required("reminder_id"): _select_options(choices),
                    vol.Required("enabled", default=True): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_reminder_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        choices = self._reminder_choices()
        if not choices:
            return self.async_abort(reason="no_reminders")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.async_delete_reminder(user_input["reminder_id"])
                return await self._finish_and_reload()
            except VibeGatewayError as err:
                _LOGGER.error("Delete reminder failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="reminder_delete",
            data_schema=vol.Schema(
                {vol.Required("reminder_id"): _select_options(choices)}
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Gateway settings & utilities
    # ------------------------------------------------------------------

    async def async_step_gateway_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="gateway_menu",
            menu_options=[
                "settings",
                "mqtt_settings",
                "blink_led",
                "sync_time",
                "refresh_now",
            ],
        )

    async def async_step_mqtt_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            mqtt_enabled = bool(user_input.get(CONF_MQTT_ENABLED, DEFAULT_MQTT_ENABLED))
            mqtt_host = str(user_input.get(CONF_MQTT_HOST, "")).strip()
            mqtt_port = int(user_input.get(CONF_MQTT_PORT, DEFAULT_MQTT_PORT))
            mqtt_username = str(user_input.get(CONF_MQTT_USERNAME, "")).strip()
            mqtt_password = str(user_input.get(CONF_MQTT_PASSWORD, ""))

            if mqtt_enabled:
                if not mqtt_host:
                    errors["base"] = "mqtt_host_required"
                elif not await async_probe_tcp(mqtt_host, mqtt_port, timeout_s=2.0):
                    errors["base"] = "mqtt_cannot_connect"

            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        **self._entry.options,
                        CONF_MQTT_ENABLED: mqtt_enabled,
                        CONF_MQTT_HOST: mqtt_host,
                        CONF_MQTT_PORT: mqtt_port,
                        CONF_MQTT_USERNAME: mqtt_username,
                        CONF_MQTT_PASSWORD: mqtt_password,
                    },
                )

        cur_enabled = bool(
            self._entry.options.get(
                CONF_MQTT_ENABLED,
                self._entry.data.get(CONF_MQTT_ENABLED, DEFAULT_MQTT_ENABLED),
            )
        )
        cur_host = str(
            self._entry.options.get(
                CONF_MQTT_HOST,
                self._entry.data.get(CONF_MQTT_HOST, DEFAULT_MQTT_HOST),
            )
        )
        cur_port = int(
            self._entry.options.get(
                CONF_MQTT_PORT,
                self._entry.data.get(CONF_MQTT_PORT, DEFAULT_MQTT_PORT),
            )
        )
        cur_user = str(
            self._entry.options.get(
                CONF_MQTT_USERNAME,
                self._entry.data.get(CONF_MQTT_USERNAME, DEFAULT_MQTT_USERNAME),
            )
        )
        cur_pass = str(
            self._entry.options.get(
                CONF_MQTT_PASSWORD,
                self._entry.data.get(CONF_MQTT_PASSWORD, DEFAULT_MQTT_PASSWORD),
            )
        )
        return self.async_show_form(
            step_id="mqtt_settings",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_MQTT_ENABLED, default=cur_enabled): bool,
                    vol.Optional(CONF_MQTT_HOST, default=cur_host): str,
                    vol.Optional(CONF_MQTT_PORT, default=cur_port): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                    vol.Optional(CONF_MQTT_USERNAME, default=cur_user): str,
                    vol.Optional(CONF_MQTT_PASSWORD, default=cur_pass): str,
                }
            ),
            errors=errors,
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self._entry.options,
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                },
            )
        current = int(
            self._entry.options.get(
                CONF_SCAN_INTERVAL,
                self._entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            )
        )
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )

    async def async_step_blink_led(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._coordinator.async_blink_led(
                    blink_status=user_input["blink_status"],
                    blink_time=int(user_input.get("blink_time", 5)),
                )
                return self.async_create_entry(title="", data=dict(self._entry.options))
            except VibeGatewayError as err:
                _LOGGER.error("Blink LED failed: %s", err)
                errors["base"] = "api_error"
        return self.async_show_form(
            step_id="blink_led",
            data_schema=vol.Schema(
                {
                    vol.Required("blink_status", default="on"): _select_options(
                        [("on", "On"), ("off", "Off")]
                    ),
                    vol.Optional("blink_time", default=5): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=60)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_sync_time(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            await self._client.async_update_gateway_time(now_str)
            await self._coordinator.async_request_refresh()
        except VibeGatewayError as err:
            _LOGGER.error("Sync time failed: %s", err)
            return self.async_abort(reason="api_error")
        return self.async_abort(reason="time_synced")

    async def async_step_refresh_now(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        await self._coordinator.async_request_refresh()
        return self.async_abort(reason="refreshed")
