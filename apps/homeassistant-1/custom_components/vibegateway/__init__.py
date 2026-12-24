"""The VibeGateway integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import VibeGatewayApiClient
from .const import (
    ADMIN_BYPASS_USER_ID,
    CONF_BASE_URL,
    CONF_CLI_USER_ID,
    CONF_GATEWAY_ID,
    CONF_MQTT_ENABLED,
    CONF_MQTT_HOST,
    CONF_MQTT_PASSWORD,
    CONF_MQTT_PORT,
    CONF_MQTT_USERNAME,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    CONF_VERIFY_SSL,
    DEFAULT_MQTT_ENABLED,
    DEFAULT_MQTT_PASSWORD,
    DEFAULT_MQTT_PORT,
    DEFAULT_MQTT_USERNAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    HUB_MODEL,
    MANUFACTURER,
    PLATFORMS,
)
from .coordinator import VibeGatewayCoordinator
from .mqtt_client import VibeGatewayMqttClient, async_detect_mqtt_broker
from .services import async_setup_services, async_unload_services

_LOGGER = logging.getLogger(__name__)

VibeGatewayConfigEntry = ConfigEntry[VibeGatewayCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: VibeGatewayConfigEntry) -> bool:
    """Set up VibeGateway from a config entry."""
    gateway_id = entry.data.get(CONF_GATEWAY_ID, "")
    user_id = entry.data.get(CONF_USER_ID, ADMIN_BYPASS_USER_ID)
    cli_user_id = entry.data.get(CONF_CLI_USER_ID, "")
    base_url = entry.data[CONF_BASE_URL]

    client = VibeGatewayApiClient(
        base_url=base_url,
        session=async_get_clientsession(hass),
        user_id=user_id,
        cli_user_id=cli_user_id,
        gateway_id=gateway_id,
        verify_ssl=entry.data.get(CONF_VERIFY_SSL, False),
    )

    scan_interval = entry.options.get(
        CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    )
    coordinator = VibeGatewayCoordinator(
        hass,
        client,
        entry_id=entry.entry_id,
        gateway_id=gateway_id,
        scan_interval_s=int(scan_interval),
    )
    await coordinator.async_config_entry_first_refresh()

    # Connect to local Mosquitto broker for MQTT-first device control and push updates
    mqtt_enabled = entry.options.get(
        CONF_MQTT_ENABLED, entry.data.get(CONF_MQTT_ENABLED, DEFAULT_MQTT_ENABLED)
    )
    mqtt_host = str(
        entry.options.get(CONF_MQTT_HOST, entry.data.get(CONF_MQTT_HOST, ""))
    ).strip()
    mqtt_port = int(
        entry.options.get(
            CONF_MQTT_PORT, entry.data.get(CONF_MQTT_PORT, DEFAULT_MQTT_PORT)
        )
    )
    mqtt_username = str(
        entry.options.get(
            CONF_MQTT_USERNAME, entry.data.get(CONF_MQTT_USERNAME, DEFAULT_MQTT_USERNAME)
        )
    )
    mqtt_password = str(
        entry.options.get(
            CONF_MQTT_PASSWORD, entry.data.get(CONF_MQTT_PASSWORD, DEFAULT_MQTT_PASSWORD)
        )
    )

    if mqtt_enabled:
        if not mqtt_host:
            detected = await async_detect_mqtt_broker(base_url=base_url, port=mqtt_port)
            if detected:
                mqtt_host = detected
                _LOGGER.info(
                    "Auto-detected VibeGateway MQTT broker at %s:%s", mqtt_host, mqtt_port
                )
        if mqtt_host:
            mqtt_client = VibeGatewayMqttClient(
                hass,
                gateway_id=coordinator.gateway_id,
                host=mqtt_host,
                port=mqtt_port,
                username=mqtt_username,
                password=mqtt_password,
                on_state=coordinator.handle_mqtt_state,
                on_availability=coordinator.handle_mqtt_availability,
            )
            coordinator.attach_mqtt(mqtt_client)
            await mqtt_client.async_start()
        else:
            _LOGGER.warning(
                "MQTT enabled but no broker host reachable on port %s; "
                "using REST API fallback until configured in Options -> Gateway Settings & Tools.",
                mqtt_port,
            )

    # Register hub device before forwarding platforms so via_device_id links resolve cleanly
    dev_reg = dr.async_get(hass)
    gw_info = coordinator.data.get("gateway", {})
    hub_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, coordinator.gateway_id)},
        name=f"VibeGateway ({coordinator.gateway_id[-6:]})",
        manufacturer=MANUFACTURER,
        model=HUB_MODEL,
        sw_version=gw_info.get("gateway_version") or None,
        hw_version=gw_info.get("gateway_wifi_version") or None,
    )
    coordinator.hub_device_id = hub_device.id

    entry.runtime_data = coordinator
    await async_setup_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: VibeGatewayConfigEntry
) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: VibeGatewayConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator = entry.runtime_data
    if coordinator.mqtt_client is not None:
        await coordinator.mqtt_client.async_stop()
        coordinator.attach_mqtt(None)

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and not hass.config_entries.async_loaded_entries(DOMAIN):
        await async_unload_services(hass)
    return unload_ok
