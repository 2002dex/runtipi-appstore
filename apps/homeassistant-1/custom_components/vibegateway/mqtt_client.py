"""Async-friendly MQTT client for VibeGateway local Mosquitto broker."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
import json
import logging
from typing import Any
from urllib.parse import urlparse
import uuid

from homeassistant.core import HomeAssistant

from .const import (
    DEFAULT_MQTT_CANDIDATE_HOSTS,
    DEFAULT_MQTT_PORT,
    MQTT_COMMAND_TIMEOUT_S,
    MQTT_SCHEMA_VERSION,
)

_LOGGER = logging.getLogger(__name__)


async def async_probe_tcp(host: str, port: int = DEFAULT_MQTT_PORT, timeout_s: float = 1.5) -> bool:
    """Check whether a TCP MQTT broker endpoint is reachable."""
    if not host:
        return False
    writer = None
    try:
        async with asyncio.timeout(timeout_s):
            _, writer = await asyncio.open_connection(host, int(port))
        return True
    except (TimeoutError, OSError):
        return False
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def async_detect_mqtt_broker(
    base_url: str = "",
    port: int = DEFAULT_MQTT_PORT,
    extra_hosts: Iterable[str] | None = None,
) -> str | None:
    """Find the first reachable MQTT broker host for VibeGateway."""
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(h: str | None) -> None:
        cleaned = (h or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)

    for h in DEFAULT_MQTT_CANDIDATE_HOSTS:
        _add(h)
    if base_url:
        parsed = urlparse(base_url)
        _add(parsed.hostname)
    if extra_hosts:
        for h in extra_hosts:
            _add(h)

    results = await asyncio.gather(
        *(async_probe_tcp(host, port) for host in candidates),
        return_exceptions=False,
    )
    for host, ok in zip(candidates, results):
        if ok:
            return host
    return None


class VibeGatewayMqttError(Exception):
    """Raised when an MQTT command fails or times out."""


class VibeGatewayMqttClient:
    """Manages a persistent MQTT connection to VibeGateway's Mosquitto broker.

    Subscribes to:
      - vibegateway_ha/<gateway_id>/state
      - vibegateway_ha/<gateway_id>/response
      - gateway/status/<gateway_id>

    Publishes commands using schema ``vibegateway.ha.v1`` to:
      - vibegateway_ha/<gateway_id>/command
    """

    def __init__(
        self,
        hass: HomeAssistant,
        gateway_id: str,
        host: str,
        port: int = DEFAULT_MQTT_PORT,
        username: str = "",
        password: str = "",
        *,
        on_state: Callable[[dict[str, Any]], None] | None = None,
        on_availability: Callable[[bool], None] | None = None,
    ) -> None:
        self._hass = hass
        self._gateway_id = gateway_id
        self._host = host
        self._port = int(port)
        self._username = username
        self._password = password
        self._on_state = on_state
        self._on_availability = on_availability

        self._client: Any = None
        self._connected = False
        self._gateway_online: bool | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def gateway_online(self) -> bool | None:
        return self._gateway_online

    @property
    def command_topic(self) -> str:
        return f"vibegateway_ha/{self._gateway_id}/command"

    @property
    def response_topic(self) -> str:
        return f"vibegateway_ha/{self._gateway_id}/response"

    @property
    def state_topic(self) -> str:
        return f"vibegateway_ha/{self._gateway_id}/state"

    @property
    def status_topic(self) -> str:
        return f"gateway/status/{self._gateway_id}"

    def _build_paho_client(self) -> Any:
        import paho.mqtt.client as mqtt

        client_id = f"HA_VG_{self._gateway_id[-6:]}_{uuid.uuid4().hex[:6]}"
        callback_api = getattr(mqtt, "CallbackAPIVersion", None)
        if callback_api is not None:
            client = mqtt.Client(
                callback_api_version=callback_api.VERSION2,
                client_id=client_id,
                protocol=mqtt.MQTTv311,
            )
            client.on_connect = self._handle_connect_v2
            client.on_disconnect = self._handle_disconnect_v2
        else:
            client = mqtt.Client(client_id=client_id, protocol=mqtt.MQTTv311)
            client.on_connect = self._handle_connect_v1
            client.on_disconnect = self._handle_disconnect_v1

        client.on_message = self._handle_message
        if self._username:
            client.username_pw_set(self._username, self._password or None)
        client.reconnect_delay_set(min_delay=1, max_delay=15)
        return client

    def _on_connected(self, client: Any, rc: Any) -> None:
        rc_val = getattr(rc, "value", rc)
        if rc_val != 0:
            _LOGGER.warning(
                "MQTT connection to %s:%s refused (rc=%s)", self._host, self._port, rc
            )
            self._connected = False
            return
        self._connected = True
        _LOGGER.info(
            "Connected to VibeGateway MQTT broker %s:%s (gateway=%s)",
            self._host,
            self._port,
            self._gateway_id,
        )
        client.subscribe(
            [
                (self.state_topic, 1),
                (self.response_topic, 1),
                (self.status_topic, 1),
            ]
        )

    def _handle_connect_v1(self, client: Any, userdata: Any, flags: Any, rc: Any) -> None:
        self._on_connected(client, rc)

    def _handle_connect_v2(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        self._on_connected(client, reason_code)

    def _on_disconnected(self, rc: Any) -> None:
        self._connected = False
        _LOGGER.debug("Disconnected from VibeGateway MQTT broker (rc=%s)", rc)

    def _handle_disconnect_v1(self, client: Any, userdata: Any, rc: Any) -> None:
        self._on_disconnected(rc)

    def _handle_disconnect_v2(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        self._on_disconnected(reason_code)

    def _handle_message(self, client: Any, userdata: Any, msg: Any) -> None:
        topic = msg.topic
        raw = msg.payload.decode("utf-8", errors="ignore")
        self._hass.loop.call_soon_threadsafe(self._dispatch_message, topic, raw)

    def _dispatch_message(self, topic: str, raw: str) -> None:
        if topic == self.status_topic:
            online = raw.strip() == "1"
            self._gateway_online = online
            if self._on_availability:
                self._on_availability(online)
            return

        if not raw.strip():
            return

        try:
            payload = json.loads(raw)
        except ValueError:
            _LOGGER.debug("Ignoring non-JSON MQTT message on %s", topic)
            return

        if not isinstance(payload, dict):
            return

        if topic == self.state_topic:
            if self._on_state:
                self._on_state(payload)
            return

        if topic == self.response_topic:
            req_id = payload.get("request_id")
            if req_id and str(req_id) in self._pending:
                fut = self._pending.pop(str(req_id))
                if not fut.done():
                    fut.set_result(payload)

    async def async_start(self) -> bool:
        """Connect to the MQTT broker and start the background loop."""
        if not self._host:
            return False

        def _connect() -> bool:
            client = self._build_paho_client()
            client.connect_async(self._host, self._port, keepalive=30)
            client.loop_start()
            self._client = client
            return True

        try:
            await self._hass.async_add_executor_job(_connect)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Could not start VibeGateway MQTT client (%s:%s): %s",
                self._host,
                self._port,
                err,
            )
            return False

        # Wait briefly for initial CONNACK so immediate commands can use MQTT
        for _ in range(20):
            if self._connected:
                return True
            await asyncio.sleep(0.1)
        return self._connected

    async def async_stop(self) -> None:
        """Disconnect cleanly and cancel pending command futures."""
        for fut in self._pending.values():
            if not fut.done():
                fut.cancel()
        self._pending.clear()
        self._connected = False

        client = self._client
        self._client = None
        if client is not None:

            def _shutdown() -> None:
                try:
                    client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    client.loop_stop()
                except Exception:  # noqa: BLE001
                    pass

            await self._hass.async_add_executor_job(_shutdown)

    async def async_send_command(
        self,
        target_type: str,
        action: str,
        data: dict[str, Any],
        *,
        timeout_s: float = MQTT_COMMAND_TIMEOUT_S,
    ) -> dict[str, Any]:
        """Publish a vibegateway.ha.v1 command and wait for its correlated response."""
        if not self._client or not self._connected:
            raise VibeGatewayMqttError("MQTT broker is not connected")

        request_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[request_id] = fut

        payload = {
            "schema": MQTT_SCHEMA_VERSION,
            "request_id": request_id,
            "type": target_type,
            "action": action,
            "data": {
                "gateway_id": self._gateway_id,
                **data,
            },
        }
        encoded = json.dumps(payload, separators=(",", ":"))

        try:
            info = self._client.publish(self.command_topic, encoded, qos=1, retain=False)
            if getattr(info, "rc", 0) != 0:
                raise VibeGatewayMqttError(f"MQTT publish failed (rc={info.rc})")
            async with asyncio.timeout(timeout_s):
                response = await fut
        except TimeoutError as err:
            self._pending.pop(request_id, None)
            raise VibeGatewayMqttError(
                f"Timed out waiting for MQTT response ({target_type}.{action})"
            ) from err
        except Exception as err:
            self._pending.pop(request_id, None)
            raise VibeGatewayMqttError(str(err)) from err

        status = response.get("status")
        ok = (
            status
            if isinstance(status, bool)
            else str(status).strip().lower() in ("true", "1", "yes", "ok")
        )
        if not ok:
            raise VibeGatewayMqttError(
                str(response.get("message") or f"MQTT {target_type}.{action} failed")
            )
        return response
