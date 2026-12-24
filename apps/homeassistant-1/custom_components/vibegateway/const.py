"""Constants for the VibeGateway Home Assistant integration."""

from __future__ import annotations

import uuid

from homeassistant.const import Platform

DOMAIN = "vibegateway"
MANUFACTURER = "DSPWorks"
HUB_MODEL = "VibeGateway Hub"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.COVER,
    Platform.FAN,
    Platform.LIGHT,
    Platform.SCENE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Configuration & entry keys
CONF_BASE_URL = "base_url"
CONF_GATEWAY_ID = "gateway_id"
CONF_GATEWAY_WIFI_ID = "gateway_wifi_id"
CONF_GATEWAY_VERSION = "gateway_version"
CONF_USER_ID = "user_id"
CONF_CLI_USER_ID = "cli_user_id"
CONF_USER_ROLE = "user_role"
CONF_USER_TOKEN = "user_token"
CONF_MASTER_PASSWORD = "master_password"
CONF_USE_ADMIN_BYPASS = "use_admin_bypass"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"

# MQTT broker configuration
CONF_MQTT_ENABLED = "mqtt_enabled"
CONF_MQTT_HOST = "mqtt_host"
CONF_MQTT_PORT = "mqtt_port"
CONF_MQTT_USERNAME = "mqtt_username"
CONF_MQTT_PASSWORD = "mqtt_password"

# Defaults tuned for runtipi_tipi_main_network deployment
API_PATH_PREFIX = "/vibegateway/web/index.php/api"
DEFAULT_HOST = "vibegateway"
DEFAULT_BASE_URL = f"http://{DEFAULT_HOST}{API_PATH_PREFIX}"
ADMIN_BYPASS_USER_ID = "All"
UUID_USER_ID_LEN = 36

DEFAULT_MQTT_ENABLED = True
DEFAULT_MQTT_HOST = "mqtt"
DEFAULT_MQTT_PORT = 1883
DEFAULT_MQTT_USERNAME = ""
DEFAULT_MQTT_PASSWORD = ""
DEFAULT_MQTT_CANDIDATE_HOSTS: tuple[str, ...] = (
    "mqtt",
    "host.docker.internal",
    "172.18.0.1",
    "vibegateway",
    "localhost",
)
MQTT_SCHEMA_VERSION = "vibegateway.ha.v1"
MQTT_COMMAND_TIMEOUT_S = 10.0

DEFAULT_SCAN_INTERVAL = 10


def is_valid_user_uuid(value: object) -> bool:
    """Return True when value matches VibeGateway's 36-char C++ UserID requirement."""
    return isinstance(value, str) and len(value.strip()) == UUID_USER_ID_LEN


def default_ha_user_uuid(gateway_id: str) -> str:
    """Generate a deterministic 36-char UUIDv5 for Home Assistant on this gateway."""
    return str(
        uuid.uuid5(uuid.NAMESPACE_DNS, f"homeassistant.vibegateway.{gateway_id or 'hub'}")
    )
MIN_SCAN_INTERVAL = 3
MAX_SCAN_INTERVAL = 300
REQUEST_TIMEOUT_S = 15
SCAN_PROBE_TIMEOUT_S = 1.5
SCAN_CONCURRENCY = 32

DEFAULT_DISCOVERY_HOSTS: tuple[str, ...] = (
    "vibegateway",
    "vibegateway.local",
    "host.docker.internal",
    "localhost",
)
DEFAULT_DISCOVERY_PORTS: tuple[int, ...] = (80, 8100)

# Hardware scales from common/defs.cpp and WiFiDevice_model.php
INTENSITY_MAX = 50
INTENSITY_UNCHANGED = 255

VAYU_FAN_SPEEDS: tuple[int, ...] = (
    0,
    5,
    10,
    13,
    17,
    20,
    23,
    27,
    30,
    33,
    37,
    40,
    43,
    47,
    50,
    60,
)
VAYU_LED_LEVELS: tuple[int, ...] = (0, 30, 70, 100)

# Device types from common/defs.cpp
SWITCH_DEVICE_TYPES: frozenset[str] = frozenset({"switch", "20Aswitch", "30Aswitch"})
DIMMER_DEVICE_TYPES: frozenset[str] = frozenset({"led"})
RGBW_DEVICE_TYPES: frozenset[str] = frozenset({"rgbw"})
FAN_DEVICE_TYPES: frozenset[str] = frozenset({"fan"})
COVER_DEVICE_TYPES: frozenset[str] = frozenset({"curtain"})
MOTION_SENSOR_TYPES: frozenset[str] = frozenset({"motion_sensor"})
GAS_SENSOR_TYPES: frozenset[str] = frozenset({"gas_sensor"})
IR_EMITTER_TYPES: frozenset[str] = frozenset({"ir_emitter"})
BELL_SENSOR_TYPES: frozenset[str] = frozenset({"bell"})
SCENE_SELECTOR_TYPES: frozenset[str] = frozenset({"scene_selector"})
REMOTE_TYPES: frozenset[str] = frozenset({"remote", "scene_selector"})

REMOTE_DEVICE_NONE = "none"
HOME_ROOM_SUFFIX = "-000000000000000"


def is_home_room_id(room_id: str | None, gateway_id: str) -> bool:
    """Return True if room_id is VibeGateway's master Home room spanning all rooms."""
    if not room_id or not gateway_id:
        return False
    rid = str(room_id).strip()
    return rid == f"{gateway_id}{HOME_ROOM_SUFFIX}" or rid.startswith(f"{gateway_id}-")


# Physical 4-button scene selector mapping from common/packet.h (SceneKey 0x0..0x3)
# and seriald/sceneselector.cpp (remote_key values in remote_scene_mapping).
SCENE_SELECTOR_BUTTONS: tuple[dict[str, str], ...] = (
    {
        "key": "scene_a",
        "label": "A",
        "color": "Red",
        "emoji": "🔴",
        "icon": "mdi:alpha-a-circle",
    },
    {
        "key": "scene_b",
        "label": "B",
        "color": "Blue",
        "emoji": "🔵",
        "icon": "mdi:alpha-b-circle",
    },
    {
        "key": "scene_c",
        "label": "C",
        "color": "Green",
        "emoji": "🟢",
        "icon": "mdi:alpha-c-circle",
    },
    {
        "key": "scene_d",
        "label": "D",
        "color": "Yellow",
        "emoji": "🟡",
        "icon": "mdi:alpha-d-circle",
    },
)

# Channel counts per device_type during scan/add (see docs/device_type.md).
# Note: scene_selector is stored as ONE row in `sensors` (...00ff) matching
# seriald's ButtonIDInvalid lookup; its 4 colored buttons are remote_scene_mapping
# keys (scene_a..scene_d). Any device_type not listed defaults to 1.
DEVICE_ID_TOTAL_LEN = 20
DEVICE_ID_SUFFIX_LEN = 4
DEFAULT_DEVICE_CHANNEL_COUNT = 1
DEVICE_TYPE_CHANNEL_COUNTS: dict[str, int] = {
    "ac": 1,
    "bell": 1,
    "fan": 1,
    "switch": 4,
    "20Aswitch": 2,
    "30Aswitch": 1,
}
_DEVICE_TYPE_CHANNEL_COUNTS_LOWER: dict[str, int] = {
    k.lower(): v for k, v in DEVICE_TYPE_CHANNEL_COUNTS.items()
}


def get_device_channel_count(device_type: str | None) -> int:
    """Return how many toggle channels to create for a VibeGateway device_type."""
    if not device_type:
        return DEFAULT_DEVICE_CHANNEL_COUNT
    cleaned = str(device_type).strip()
    if cleaned in DEVICE_TYPE_CHANNEL_COUNTS:
        return DEVICE_TYPE_CHANNEL_COUNTS[cleaned]
    return _DEVICE_TYPE_CHANNEL_COUNTS_LOWER.get(
        cleaned.lower(), DEFAULT_DEVICE_CHANNEL_COUNT
    )


def expand_device_channels(device_id: str, device_type: str | None) -> list[str]:
    """Expand a scanned 20-char device_id into all 0-indexed channel IDs.

    ButtonID in common/packet.h is 0-indexed (0000..0003):
      - switch (4): a0764e8cf038fe1b0003 -> 0000, 0001, 0002, 0003
      - 20Aswitch (2): a0764e8cf038fe1b0001 -> 0000, 0001
      - 30Aswitch / fan / ac / bell / scene_selector / undefined (1): [device_id]
    """
    dev_id = str(device_id).strip()
    count = get_device_channel_count(device_type)
    if count <= 1 or len(dev_id) != DEVICE_ID_TOTAL_LEN:
        return [dev_id]

    prefix = dev_id[:-DEVICE_ID_SUFFIX_LEN]
    return [f"{prefix}{idx:0{DEVICE_ID_SUFFIX_LEN}x}" for idx in range(count)]


def build_default_channel_names(
    device_type: str | None, channel_count: int, base_name: str = ""
) -> list[str]:
    """Build default friendly names for each channel of a scanned device."""
    cleaned_base = base_name.strip()
    if not cleaned_base:
        raw_type = str(device_type or "").strip()
        if not raw_type:
            cleaned_base = "Device"
        elif raw_type.lower() == "ac":
            cleaned_base = "AC"
        elif raw_type in ("20Aswitch", "30Aswitch"):
            cleaned_base = raw_type
        else:
            cleaned_base = raw_type.replace("_", " ").title()

    if channel_count <= 1:
        return [cleaned_base]
    return [f"{cleaned_base} {idx}" for idx in range(1, channel_count + 1)]
VALID_DEVICE_STATES: tuple[str, ...] = (
    "on",
    "off",
    "open",
    "close",
    "stop",
    "mute",
    "unmute",
)
RGBW_MODES: tuple[str, ...] = (
    "static",
    "breathing",
    "strobe",
    "flash",
    "fade",
    "smooth",
)
RGBW_SPEEDS: tuple[str, ...] = ("1", "2", "3", "4", "5")
MOTION_SENSITIVITIES: tuple[str, ...] = ("low", "high")
WIFI_DEVICE_TYPES: tuple[str, ...] = ("vayu", "switch")
DAYS_OF_WEEK: tuple[str, ...] = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

# Tables requested during full POST /server/poll/{user_id}/{gateway_id}
POLL_TABLES: tuple[str, ...] = (
    "devices",
    "wifi_devices",
    "rgbw",
    "rooms",
    "sensors",
    "motion_sensors",
    "motion_sensor_trigger",
    "ir_emitters",
    "bells",
    "scenes",
    "scene_device_mapping",
    "scene_wifi_mapping",
    "scene_rgbw_mapping",
    "schedules",
    "schedule_device_mapping",
    "schedule_scene_mapping",
    "schedule_wifi_mapping",
    "schedule_rgbw_mapping",
    "schedule_motion_sensor_mapping",
    "schedule_temperature_mapping",
    "reminders",
    "reminder_device_mapping",
    "remote_device_mapping",
    "remote_scene_mapping",
    "temperature_profiles",
    "room_temperature_mapping",
    "cameras",
    "restricted_access_passwords",
    "restricted_access_rooms_mapping",
    "restricted_access_users_mapping",
    "users",
    "version",
)

# Service names — Gateway
SERVICE_SYNC = "sync"
SERVICE_BLINK_LED = "blink_led"
SERVICE_GET_TIME = "get_time"
SERVICE_SET_TIME = "set_time"
SERVICE_RENAME_ENTITY = "rename_entity"
SERVICE_CHANGE_MASTER_PASSWORD = "change_master_password"
SERVICE_LIST_OTA = "list_ota"
SERVICE_SEND_OTA = "send_ota"
SERVICE_GET_RSSI = "get_rssi"

# Service names — Rooms
SERVICE_CREATE_ROOM = "create_room"
SERVICE_UPDATE_ROOM = "update_room"
SERVICE_DELETE_ROOM = "delete_room"
SERVICE_SET_ROOM_STATE = "set_room_state"
SERVICE_SET_ROOM_NIGHT_MODE = "set_room_night_mode"

# Service names — Devices (RF/serial/ESP-NOW/RGBW)
SERVICE_SCAN_DEVICES = "scan_devices"
SERVICE_POLL_SCANNED_DEVICES = "poll_scanned_devices"
SERVICE_CANCEL_DEVICE_SCAN = "cancel_device_scan"
SERVICE_ADD_DEVICE = "add_device"
SERVICE_DELETE_SCANNED_DEVICE = "delete_scanned_device"
SERVICE_CONTROL_DEVICE = "control_device"
SERVICE_UPDATE_DEVICE = "update_device"
SERVICE_FREEZE_DEVICE = "freeze_device"
SERVICE_TRANSFER_DEVICES = "transfer_devices"
SERVICE_DELETE_DEVICE = "delete_device"
SERVICE_SET_RGBW = "set_rgbw"
SERVICE_SET_ROOM_TEMPERATURE = "set_room_temperature"

# Service names — Wi-Fi Devices
SERVICE_SCAN_WIFI_DEVICE = "scan_wifi_device"
SERVICE_ADD_WIFI_DEVICE = "add_wifi_device"
SERVICE_CONTROL_WIFI_DEVICE = "control_wifi_device"
SERVICE_FREEZE_WIFI_DEVICE = "freeze_wifi_device"
SERVICE_DELETE_WIFI_DEVICE = "delete_wifi_device"

# Service names — Scenes
SERVICE_CREATE_SCENE = "create_scene"
SERVICE_ACTIVATE_SCENE = "activate_scene"
SERVICE_UPDATE_SCENE = "update_scene"
SERVICE_DELETE_SCENE = "delete_scene"

# Service names — Schedules
SERVICE_SAVE_SCHEDULE = "save_schedule"
SERVICE_SET_SCHEDULE = "set_schedule"
SERVICE_DELETE_SCHEDULE = "delete_schedule"

# Service names — Reminders
SERVICE_SAVE_REMINDER = "save_reminder"
SERVICE_SET_REMINDER = "set_reminder"
SERVICE_DELETE_REMINDER = "delete_reminder"

# Service names — Sensors / Remotes / IR / Temperature / Cameras / Restricted
SERVICE_SWITCH_OFF_VALVE = "switch_off_valve"
SERVICE_CONFIGURE_MOTION_SENSOR = "configure_motion_sensor"
SERVICE_SET_BELL = "set_bell"
SERVICE_SET_REMOTE_KEY = "set_remote_key"
SERVICE_ADD_REMOTE_KEY = "add_remote_key"
SERVICE_DELETE_REMOTE = "delete_remote"
SERVICE_GET_IR_CATALOG = "get_ir_catalog"
SERVICE_SAVE_IR_EMITTER = "save_ir_emitter"
SERVICE_SAVE_IR_ACTION = "save_ir_action"
SERVICE_DELETE_IR_EMITTER = "delete_ir_emitter"
SERVICE_SAVE_TEMPERATURE_PROFILE = "save_temperature_profile"
SERVICE_DELETE_TEMPERATURE_PROFILE = "delete_temperature_profile"
SERVICE_SAVE_ROOM_TEMPERATURE_PROFILE = "save_room_temperature_profile"
SERVICE_DELETE_ROOM_TEMPERATURE_PROFILE = "delete_room_temperature_profile"
SERVICE_SAVE_CAMERA = "save_camera"
SERVICE_DELETE_CAMERA = "delete_camera"
SERVICE_SYNC_CAMERA_BELL = "sync_camera_bell"
SERVICE_UNLINK_CAMERA = "unlink_camera"
SERVICE_SAVE_RESTRICTED_ACCESS = "save_restricted_access"
SERVICE_DELETE_RESTRICTED_ACCESS = "delete_restricted_access"

ALL_SERVICES: tuple[str, ...] = (
    SERVICE_SYNC,
    SERVICE_BLINK_LED,
    SERVICE_GET_TIME,
    SERVICE_SET_TIME,
    SERVICE_RENAME_ENTITY,
    SERVICE_CHANGE_MASTER_PASSWORD,
    SERVICE_LIST_OTA,
    SERVICE_SEND_OTA,
    SERVICE_GET_RSSI,
    SERVICE_CREATE_ROOM,
    SERVICE_UPDATE_ROOM,
    SERVICE_DELETE_ROOM,
    SERVICE_SET_ROOM_STATE,
    SERVICE_SET_ROOM_NIGHT_MODE,
    SERVICE_SCAN_DEVICES,
    SERVICE_POLL_SCANNED_DEVICES,
    SERVICE_CANCEL_DEVICE_SCAN,
    SERVICE_ADD_DEVICE,
    SERVICE_DELETE_SCANNED_DEVICE,
    SERVICE_CONTROL_DEVICE,
    SERVICE_UPDATE_DEVICE,
    SERVICE_FREEZE_DEVICE,
    SERVICE_TRANSFER_DEVICES,
    SERVICE_DELETE_DEVICE,
    SERVICE_SET_RGBW,
    SERVICE_SET_ROOM_TEMPERATURE,
    SERVICE_SCAN_WIFI_DEVICE,
    SERVICE_ADD_WIFI_DEVICE,
    SERVICE_CONTROL_WIFI_DEVICE,
    SERVICE_FREEZE_WIFI_DEVICE,
    SERVICE_DELETE_WIFI_DEVICE,
    SERVICE_CREATE_SCENE,
    SERVICE_ACTIVATE_SCENE,
    SERVICE_UPDATE_SCENE,
    SERVICE_DELETE_SCENE,
    SERVICE_SAVE_SCHEDULE,
    SERVICE_SET_SCHEDULE,
    SERVICE_DELETE_SCHEDULE,
    SERVICE_SAVE_REMINDER,
    SERVICE_SET_REMINDER,
    SERVICE_DELETE_REMINDER,
    SERVICE_SWITCH_OFF_VALVE,
    SERVICE_CONFIGURE_MOTION_SENSOR,
    SERVICE_SET_BELL,
    SERVICE_SET_REMOTE_KEY,
    SERVICE_ADD_REMOTE_KEY,
    SERVICE_DELETE_REMOTE,
    SERVICE_GET_IR_CATALOG,
    SERVICE_SAVE_IR_EMITTER,
    SERVICE_SAVE_IR_ACTION,
    SERVICE_DELETE_IR_EMITTER,
    SERVICE_SAVE_TEMPERATURE_PROFILE,
    SERVICE_DELETE_TEMPERATURE_PROFILE,
    SERVICE_SAVE_ROOM_TEMPERATURE_PROFILE,
    SERVICE_DELETE_ROOM_TEMPERATURE_PROFILE,
    SERVICE_SAVE_CAMERA,
    SERVICE_DELETE_CAMERA,
    SERVICE_SYNC_CAMERA_BELL,
    SERVICE_UNLINK_CAMERA,
    SERVICE_SAVE_RESTRICTED_ACCESS,
    SERVICE_DELETE_RESTRICTED_ACCESS,
)
