"""The Qnap constants."""

CONF_DRIVES = "drives"
CONF_NICS = "nics"
CONF_VOLUMES = "volumes"

# Local additions. The upstream integration hard-codes both of these, which is
# why this fork exists. See README.md for the measurements behind the defaults.
CONF_SCAN_INTERVAL_MINUTES = "scan_interval_minutes"
CONF_VOLUME_EVERY = "volume_every"

DEFAULT_PORT = 8080
DEFAULT_SSL = False
DEFAULT_VERIFY_SSL = True

# Upstream default is 5 seconds. On a TS-412 the single get_volumes call alone
# measured 3.5s median and 8.46s worst case, so 5 guaranteed periodic failures
# that took all 17 entities down with them.
DEFAULT_TIMEOUT = 30

# Upstream polls every 60 seconds. The four fast calls total about 3.5s, so a
# minute-by-minute poll keeps the NAS busy and never lets its disks reach the
# 30 minute standby the firmware is configured for.
DEFAULT_SCAN_INTERVAL_MINUTES = 5

# get_volumes is the slow, unstable call and it carries the slowest-changing
# data (volume usage sat unchanged at 89.12 percent for a week). Fetch it only
# every Nth cycle and reuse the last value in between.
DEFAULT_VOLUME_EVERY = 6

DOMAIN = "qnap"
