"""Constants for the Amperfied Wallbox integration.

See PROTOCOL.md in the repo root for the full protocol documentation these
constants are based on.
"""
from __future__ import annotations

DOMAIN = "amperfied_wallbox"

# --- Config Entry Keys ---
CONF_HOST = "host"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_PRICE_PER_KWH = "price_per_kwh"  # option, see card_usage.py
CONF_RECALCULATE_COSTS = "recalculate_costs"  # one-shot, never stored
CONF_DEVICE_PREFIX = "device_prefix"  # e.g. "hdm-smart-connect-abc123"

DEFAULT_PORT = 443
DEFAULT_MQTT_PATH = "/mqtt"

# --- Timing ---
# Per PROTOCOL.md, the access token is valid for ~10 minutes -> refresh well before that.
TOKEN_REFRESH_INTERVAL_SECONDS = 480

# --- Command Topics (relative to device_prefix) ---
CMD_USER_AUTH = "api/cmd/user/auth"
CMD_USER_REFRESH_AUTH = "api/cmd/user/refreshAuth"
CMD_LOGIN = "api/cmd/login"
CMD_RFID_LIST_GET = "api/cmd/rfidList/get"
CMD_CLOG_GET = "api/cmd/clog/get"
CMD_ENERGYMANAGER_AUTHENTICATE = "api/cmd/energymanager/authenticate"
CMD_ENERGYMANAGER_PAUSE = "api/cmd/energymanager/pause"
CMD_ENERGYMANAGER_RESUME = "api/cmd/energymanager/resume"
CMD_ENERGYMANAGER_FORCE_SET = "api/cmd/energymanager/force/set"
CMD_ENERGYMANAGER_FORCE_RESET = "api/cmd/energymanager/force/reset"

# --- Response Topics ---
RESP_USER_AUTH = "api/resp/user/auth"
RESP_USER_REFRESH_AUTH = "api/resp/user/refreshAuth"
RESP_LOGIN = "api/resp/login"
RESP_RFID_LIST_GET = "api/resp/rfidList/get"
RESP_CLOG_GET = "api/resp/clog/get"
RESP_ENERGYMANAGER_AUTHENTICATE = "api/resp/energymanager/authenticate"
RESP_ENERGYMANAGER_PAUSE = "api/resp/energymanager/pause"
RESP_ENERGYMANAGER_RESUME = "api/resp/energymanager/resume"
# Live-verified (see PROTOCOL.md, PR #9 discussion): the wallbox answers both
# with {} in ~0.1s.
RESP_ENERGYMANAGER_FORCE_SET = "api/resp/energymanager/force/set"
RESP_ENERGYMANAGER_FORCE_RESET = "api/resp/energymanager/force/reset"

# --- Telemetry topics the coordinator subscribes to ---
TOPIC_EV_STATE = "api/t/power/evState"
TOPIC_TEMP = "api/t/power/temp"
TOPIC_PHASES = "api/t/power/phases"
TOPIC_POWER_LIMIT = "api/t/power/powerLimit"
TOPIC_LIMITER = "api/t/power/limiter"
TOPIC_PHASE_SWITCH_STATE = "api/t/power/phaseSwitchState"
TOPIC_POWERMETER_POWER = "api/t/powermeter/power"
TOPIC_POWERMETER_ENERGY = "api/t/powermeter/energy"
TOPIC_POWERMETER_POWER_PER_PHASES = "api/t/powermeter/powerPerPhases"
TOPIC_POWERMETER_SENSOR = "api/t/powermeter/sensor"
TOPIC_WB_STATE = "api/t/chargectrl/wbState"
TOPIC_EM_STATE = "api/t/energymanager/emState"
TOPIC_CHARGE_PERMISSION = "api/t/energymanager/chargePermission"
# {} when no charging session is active. The wallbox's own web UI only
# enables its Boost button while this is non-empty (see PROTOCOL.md, PR #9
# discussion) -- switch.boost replicates that session check, though not the
# UI's additional Modbus/Amperfied-Solutions-backend checks.
TOPIC_ENERGYMANAGER_SESSION = "api/t/energymanager/session"
TOPIC_GRID_MONITOR_LEADER = "api/t/loadbalancer/grid/monitor/leader"

ALL_TELEMETRY_TOPICS = [
    TOPIC_EV_STATE,
    TOPIC_TEMP,
    TOPIC_PHASES,
    TOPIC_POWER_LIMIT,
    TOPIC_LIMITER,
    TOPIC_PHASE_SWITCH_STATE,
    TOPIC_POWERMETER_POWER,
    TOPIC_POWERMETER_ENERGY,
    TOPIC_POWERMETER_POWER_PER_PHASES,
    TOPIC_POWERMETER_SENSOR,
    TOPIC_WB_STATE,
    TOPIC_ENERGYMANAGER_SESSION,
    TOPIC_EM_STATE,
    TOPIC_CHARGE_PERMISSION,
    TOPIC_GRID_MONITOR_LEADER,
]

# --- Static factory/device info topics (retained, essentially never change) ---
# See PROTOCOL.md, "Device/factory info" section. Fetched once via
# api.async_get_device_info() and merged into coordinator.data like telemetry.
TOPIC_EOL_SOFTWARE_VERSION = "api/eol/config/softwareVersion"
TOPIC_EOL_HARDWARE_VERSION = "api/eol/config/hardwareVersion"
TOPIC_EOL_BOX_SERIAL = "api/eol/canstartup/boxSerial"
TOPIC_EOL_ETH0_MAC = "api/eol/config/eth0_MAC"
TOPIC_EOL_WIFI_MAC = "api/eol/config/wifi_MAC"
TOPIC_CONF_INITIAL_PASSWORD = "api/conf/mqttapi/user/initialPassword"
# The installer-configured max charging current for this installation (not
# anonymously visible, requires the logged-in connection). Used as the
# `value` in the Boost/ForceCurrent payload instead of a hardcoded number --
# see switch.py and CLAUDE.md point 8's Boost exception, and PR #9's
# discussion for why a fixed 16 was wrong.
TOPIC_CONF_HW_CURRENT_LIMIT = "api/conf/canstartup/hwCurrentLimit"

# Topics fetched once via api.async_get_diagnostics_device_details(), used only
# for the diagnostics export (not merged into coordinator.data / no entities).
TOPIC_EOL_PRODUCT_NAME = "api/eol/canstartup/productName"
TOPIC_EOL_SOFTWARE_VARIANT = "api/eol/config/softwareVariant"
TOPIC_EOL_VAN30 = "api/eol/config/van30"
TOPIC_EOL_BOX_PART = "api/eol/canstartup/boxPart"
TOPIC_EOL_BOX_DATE = "api/eol/canstartup/boxDate"
TOPIC_EOL_HCB_PART = "api/eol/canstartup/hcbPart"
TOPIC_EOL_HCB_SERIAL = "api/eol/canstartup/hcbSerial"
TOPIC_EOL_HCB_DATE = "api/eol/canstartup/hcbDate"
TOPIC_EOL_HMI_PART = "api/eol/canstartup/hmiPart"
TOPIC_EOL_HMI_SERIAL = "api/eol/canstartup/hmiSerial"
TOPIC_EOL_HMI_DATE = "api/eol/canstartup/hmiDate"
TOPIC_EOL_RELAIS_AVAILABLE = "api/eol/canstartup/relaisAvailable"
TOPIC_EOL_MID_AVAILABLE = "api/eol/canstartup/midAvailable"
TOPIC_EOL_RFID_AVAILABLE = "api/eol/canstartup/rfidAvailable"
TOPIC_EOL_PLC_AVAILABLE = "api/eol/canstartup/plcAvailable"
TOPIC_EOL_RS485_AVAILABLE = "api/eol/canstartup/RS485available"
TOPIC_EOL_INCO_AVAILABLE = "api/eol/canstartup/incoAvailable"
TOPIC_EOL_MID_IDENTIFICATION = "api/eol/mid/identification"
TOPIC_CONF_PARAGRAPH14A = "api/conf/canstartup/paragraph14a"

# Synthetic key (not a real MQTT topic) for the most recent completed charge
# session, refreshed on startup and whenever the car is unplugged. Stored in
# coordinator.data like a telemetry topic for the sensor to read uniformly.
LAST_CHARGE_SESSION_KEY = "_last_charge_session"

# EV state values per EN 61851-1 (see PROTOCOL.md)
EV_STATE_NO_CAR = "A1"

# energymanager/emState value while Boost/ForceCurrent is active (see PROTOCOL.md)
EM_STATE_FORCE_CURRENT = "ForceCurrent"
