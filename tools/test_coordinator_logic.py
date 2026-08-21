#!/usr/bin/env python3
"""Exercise the coordinator's call-selection and volume-caching logic.

Runs inside the HA container so the homeassistant imports resolve. QNAPStats is
replaced with a stub that counts calls, so the tests cover the parts that are
easy to get wrong:

  - a call switched off in the config is never made
  - a call whose entities are all disabled in the registry is never made
  - an empty registry means fetch everything, otherwise setup would deadlock
  - every sensor key in sensor.py is accounted for in the mapping
  - volumes are fetched on the first refresh, not only on the Nth
  - volumes are fetched every Nth cycle after that
  - a None volume result does not wipe a good cached value

Usage:
    docker exec homeassistant python3 /config/test_coordinator_logic.py
"""
import re
import sys
from unittest.mock import MagicMock

FAILED = []
ALL_CALLS = {"system_health", "smart", "bandwidth", "volumes"}
SENSOR_SRC = "/config/custom_components_test/qnap/sensor.py"


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}: got {got!r}, want {want!r}")
    if not ok:
        FAILED.append(label)


class StubApi:
    """Stands in for QNAPStats, counting calls."""

    def __init__(self, **_kwargs):
        self.counts = {
            "system_stats": 0,
            "system_health": 0,
            "smart": 0,
            "volumes": 0,
            "bandwidth": 0,
        }
        self.volumes_return = {"vol1": {"free_size": 1, "total_size": 2}}

    def get_system_stats(self):
        self.counts["system_stats"] += 1
        return {
            "system": {"name": "nas", "model": "generic", "temp_c": 37},
            "firmware": {"version": "1.0"},
            "cpu": {"temp_c": 40, "usage_percent": 8},
            "memory": {"free": 10, "total": 250},
            "nics": {"eth0": {"link_status": "Up"}},
            "uptime": {"days": 1, "hours": 2, "minutes": 3, "seconds": 4},
        }

    def get_system_health(self):
        self.counts["system_health"] += 1
        return "good"

    def get_smart_disk_health(self):
        self.counts["smart"] += 1
        return {"1": {"health": "OK"}}

    def get_volumes(self):
        self.counts["volumes"] += 1
        return self.volumes_return

    def get_bandwidth(self):
        self.counts["bandwidth"] += 1
        return {"eth0": {"tx": 1, "rx": 2}}


def make_coordinator(monkey_api, **overrides):
    """Build a QnapCoordinator with a stub api and a fake config entry."""
    sys.path.insert(0, "/config/custom_components_test")
    import qnap.coordinator as mod

    mod.QNAPStats = lambda *a, **k: monkey_api

    data = {
        "host": "1.2.3.4", "port": 8080, "username": "u", "password": "p",
        "ssl": False, "verify_ssl": True,
    }
    data.update(overrides)

    entry = MagicMock()
    entry.data = data
    entry.unique_id = "SERIAL1"
    hass = MagicMock()
    # DataUpdateCoordinator.__init__ touches a lot of hass internals; bypass it
    # and set only what the methods under test need.
    coord = object.__new__(mod.QnapCoordinator)
    mod.QnapCoordinator.__init__(coord, hass, entry)
    return coord, mod


def fake_registry(mod, uids_enabled):
    """Point the registry lookup at a fixed list. Maps unique_id -> enabled."""
    entries = []
    for uid, enabled in uids_enabled.items():
        e = MagicMock()
        e.unique_id = uid
        e.disabled_by = None if enabled else "user"
        entries.append(e)
    mod.er.async_get = lambda hass: MagicMock()
    mod.er.async_entries_for_config_entry = lambda reg, eid: entries


def main():
    print("all calls enabled, volume_every=1, everything needed")
    api = StubApi()
    c, _ = make_coordinator(api, volume_every=1)
    c._sync_update(ALL_CALLS)
    check("system_stats always called", api.counts["system_stats"], 1)
    check("system_health called", api.counts["system_health"], 1)
    check("smart called", api.counts["smart"], 1)
    check("volumes called", api.counts["volumes"], 1)
    check("bandwidth called", api.counts["bandwidth"], 1)

    print("\nvolumes switched off in config")
    api = StubApi()
    c, _ = make_coordinator(api, enable_volumes=False)
    out = c._sync_update(ALL_CALLS)
    c._sync_update(ALL_CALLS)
    check("get_volumes never called", api.counts["volumes"], 0)
    check("volumes key is empty dict", out["volumes"], {})
    check("system_stats still called", api.counts["system_stats"], 2)

    print("\nhealth, smart and bandwidth have no switch, only the registry")
    api = StubApi()
    c, _ = make_coordinator(api)
    out = c._sync_update(set())
    check("smart not called", api.counts["smart"], 0)
    check("bandwidth not called", api.counts["bandwidth"], 0)
    check("health not called", api.counts["system_health"], 0)
    check("volumes not called", api.counts["volumes"], 0)
    check("smart key empty", out["smart_drive_health"], {})
    check("bandwidth key empty", out["bandwidth"], {})
    check("health key None", out["system_health"], None)
    check("system_stats still called", api.counts["system_stats"], 1)

    print("\ncall skipped because nothing consumes it")
    api = StubApi()
    c, _ = make_coordinator(api)
    c._sync_update(ALL_CALLS - {"bandwidth"})
    check("bandwidth not called", api.counts["bandwidth"], 0)
    check("smart still called", api.counts["smart"], 1)
    check("volumes still called", api.counts["volumes"], 1)

    print("\nvolume_every=3 over 7 cycles")
    api = StubApi()
    c, _ = make_coordinator(api, volume_every=3)
    for _ in range(7):
        c._sync_update(ALL_CALLS)
    check("volumes fetched 3 times in 7 cycles", api.counts["volumes"], 3)
    check("system_stats fetched every cycle", api.counts["system_stats"], 7)

    print("\nfirst refresh always includes volumes even with a large N")
    api = StubApi()
    c, _ = make_coordinator(api, volume_every=50)
    out = c._sync_update(ALL_CALLS)
    check("volumes fetched on first cycle", api.counts["volumes"], 1)
    check("volumes present in data", bool(out["volumes"]), True)

    print("\na None result must not wipe a good cached value")
    api = StubApi()
    c, _ = make_coordinator(api, volume_every=1)
    good = {"vol1": {"free_size": 1, "total_size": 2}}
    check("good value cached", c._sync_update(ALL_CALLS)["volumes"], good)
    api.volumes_return = None
    check("cached value survives a None", c._sync_update(ALL_CALLS)["volumes"], good)

    print("\nregistry inspection: which calls still have a live entity")
    api = StubApi()
    c, mod = make_coordinator(api)

    fake_registry(mod, {})
    check("empty registry means fetch everything",
          c._calls_with_live_entities(), set(mod.KEYS_BY_CALL))

    fake_registry(mod, {
        "SERIAL1_status": True,
        "SERIAL1_drive_smart_status_1": True,
        "SERIAL1_volume_percentage_used_Volume 1": True,
        "SERIAL1_network_tx_eth0": False,
        "SERIAL1_network_rx_eth0": False,
    })
    check("bandwidth dropped, rest kept", c._calls_with_live_entities(),
          {"system_health", "smart", "volumes"})

    fake_registry(mod, {
        "SERIAL1_status": False,
        "SERIAL1_drive_temp_1": False,
        "SERIAL1_volume_size_free_Volume 3": False,
        "SERIAL1_network_rx_eth1": False,
        "SERIAL1_cpu_usage": True,
    })
    check("all optional entities disabled means no optional calls",
          c._calls_with_live_entities(), set())

    fake_registry(mod, {"SERIAL1_volume_percentage_used_Volume 1": True})
    check("a volume label containing a space still matches",
          c._calls_with_live_entities(), {"volumes"})

    fake_registry(mod, {"SERIAL1_drive_temp_2": True})
    check("drive_temp maps to smart", c._calls_with_live_entities(), {"smart"})

    fake_registry(mod, {
        "SERIAL1_network_max_speed_eth0": True,
        "SERIAL1_network_err_eth0": True,
        "SERIAL1_network_link_status_eth0": True,
    })
    check("system_stats-backed network keys do not trigger bandwidth",
          c._calls_with_live_entities(), set())

    print("\nevery sensor key in sensor.py is accounted for")
    from qnap.const import ALWAYS_FETCHED_KEYS, KEYS_BY_CALL

    src = open(SENSOR_SRC).read()
    declared = set(re.findall(r'\bkey="([^"]+)"', src))
    mapped = set(ALWAYS_FETCHED_KEYS)
    for keys in KEYS_BY_CALL.values():
        mapped |= set(keys)
    check("no sensor key is unmapped", sorted(declared - mapped), [])
    check("no mapped key is stale", sorted(mapped - declared), [])
    check("key count", len(declared), 20)

    print()
    if FAILED:
        print(f"{len(FAILED)} FAILED: {FAILED}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
