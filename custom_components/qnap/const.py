"""The Qnap constants."""

CONF_DRIVES = "drives"
CONF_NICS = "nics"
CONF_VOLUMES = "volumes"

# Local additions. Upstream hard-codes the poll interval, keeps timeout out of
# the config flow, and always calls all five API endpoints. See README.md for the
# measurements behind the defaults.
CONF_SCAN_INTERVAL_MINUTES = "scan_interval_minutes"
CONF_VOLUME_EVERY = "volume_every"

# Only volume usage gets an explicit switch. The other calls stop on their own
# once every entity depending on them is disabled in the entity registry, which
# makes a per-call toggle redundant. Volume usage keeps one because it is by far
# the most expensive call, so it is the first thing to reach for when the
# integration times out, and it deserves to be findable in the settings form
# rather than requiring the user to work out which entities to disable.
CONF_ENABLE_VOLUMES = "enable_volumes"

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

DEFAULT_ENABLE_VOLUMES = True

DOMAIN = "qnap"

# Which sensor description key is fed by which API call. Used to skip a call
# when every entity depending on it has been disabled in the entity registry, so
# the NAS is never asked for data nobody is looking at.
#
# Unique ids are built as "<serial>_<key>" or "<serial>_<key>_<device>", so a
# prefix match on the part after the serial identifies the key. Volume labels can
# contain spaces ("volume_percentage_used_Volume 1"), which is why matching uses
# a trailing separator rather than splitting on underscores.
KEYS_BY_CALL: dict[str, frozenset[str]] = {
    "system_health": frozenset({"status"}),
    "bandwidth": frozenset({"network_tx", "network_rx"}),
    "smart": frozenset({"drive_smart_status", "drive_temp"}),
    "volumes": frozenset(
        {
            "volume_percentage_used",
            "volume_size_free",
            "volume_size_total",
            "volume_size_used",
        }
    ),
}

# Keys fed by get_system_stats, which has no toggle: every sensor takes its
# device_info from that call, so it is always made. Listed explicitly rather
# than treated as "everything else" so a new upstream sensor shows up as an
# unmapped key in the tests instead of being silently assumed to be free.
ALWAYS_FETCHED_KEYS: frozenset[str] = frozenset(
    {
        "system_temp",
        "uptime",
        "cpu_temp",
        "cpu_usage",
        "memory_size",
        "memory_free",
        "memory_used",
        "memory_percent_used",
        "network_link_status",
        "network_err",
        "network_max_speed",
    }
)
