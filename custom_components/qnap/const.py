"""The Qnap constants."""

CONF_DRIVES = "drives"
CONF_NICS = "nics"
CONF_VOLUMES = "volumes"

# Local additions. Upstream hard-codes the poll interval, keeps timeout out of
# the config flow, and always calls all five API endpoints. See README.md for the
# measurements behind the defaults.
CONF_SCAN_INTERVAL_MINUTES = "scan_interval_minutes"
CONF_VOLUME_EVERY = "volume_every"

# Which API calls to make. get_system_stats is deliberately absent: every sensor
# builds its device_info from it (name, model, firmware version), so it is not
# optional. The other four are.
CONF_ENABLE_SYSTEM_HEALTH = "enable_system_health"
CONF_ENABLE_SMART = "enable_smart"
CONF_ENABLE_VOLUMES = "enable_volumes"
CONF_ENABLE_BANDWIDTH = "enable_bandwidth"

DEFAULT_PORT = 8080
DEFAULT_SSL = False
DEFAULT_VERIFY_SSL = True

# Upstream default is 5 seconds. On a TS-412 the single get_volumes call alone
# measured 3.9s median and 8.46s worst case, so 5 guaranteed periodic failures
# that took all 17 entities down together.
DEFAULT_TIMEOUT = 30

# Upstream polls every 60 seconds. The calls total about 7.5s, so a
# minute-by-minute poll keeps the NAS busy and never lets its disks reach the
# 30 minute standby the firmware is configured for.
DEFAULT_SCAN_INTERVAL_MINUTES = 5

# get_volumes is the slow, unstable call and it carries the slowest-changing
# data (volume usage sat unchanged at 89.12 percent for a week). When enabled,
# fetch it only every Nth cycle and reuse the last value in between.
DEFAULT_VOLUME_EVERY = 6

# All four default to on, matching upstream behaviour for a fresh install.
DEFAULT_ENABLE_SYSTEM_HEALTH = True
DEFAULT_ENABLE_SMART = True
DEFAULT_ENABLE_VOLUMES = True
DEFAULT_ENABLE_BANDWIDTH = True

DOMAIN = "qnap"
