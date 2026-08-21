#!/usr/bin/env python3
"""Exercise the coordinator's call-selection and volume-caching logic.

Runs inside the HA container so the homeassistant imports resolve. QNAPStats is
replaced with a stub that counts calls and can be told to fail, so the tests
cover the parts that are easy to get wrong:

  - a disabled call is never made
  - volumes are fetched on the first refresh, not only on the Nth
  - volumes are fetched every Nth cycle after that
  - a None volume result does not wipe a good cached value
  - the sensors that depend on a disabled call are the only ones dropped

Usage:
    docker exec homeassistant python3 /config/test_coordinator_logic.py
"""
import sys
from unittest.mock import MagicMock

FAILED = []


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
        return {"system": {"name": "nas", "model": "TS-412", "temp_c": 37},
                "firmware": {"version": "4.3.3"},
                "cpu": {"temp_c": 40, "usage_percent": 8},
                "memory": {"free": 10, "total": 250},
                "nics": {"eth0": {"link_status": "Up"}},
                "uptime": {"days": 1, "hours": 2, "minutes": 3, "seconds": 4}}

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
    hass = MagicMock()
    # DataUpdateCoordinator.__init__ touches a lot of hass internals; bypass it
    # and set only what _sync_update needs.
    coord = object.__new__(mod.QnapCoordinator)
    mod.QnapCoordinator.__init__(coord, hass, entry)
    return coord


def main():
    print("all calls enabled, volume_every=1")
    api = StubApi()
    c = make_coordinator(api, volume_every=1)
    c._sync_update()
    check("system_stats always called", api.counts["system_stats"], 1)
    check("system_health called", api.counts["system_health"], 1)
    check("smart called", api.counts["smart"], 1)
    check("volumes called", api.counts["volumes"], 1)
    check("bandwidth called", api.counts["bandwidth"], 1)

    print("\nvolumes disabled")
    api = StubApi()
    c = make_coordinator(api, enable_volumes=False)
    out = c._sync_update()
    c._sync_update()
    check("get_volumes never called", api.counts["volumes"], 0)
    check("volumes key is empty dict", out["volumes"], {})
    check("system_stats still called", api.counts["system_stats"], 1 + 1)

    print("\nsmart and bandwidth and health disabled")
    api = StubApi()
    c = make_coordinator(
        api, enable_smart=False, enable_bandwidth=False,
        enable_system_health=False,
    )
    out = c._sync_update()
    check("smart not called", api.counts["smart"], 0)
    check("bandwidth not called", api.counts["bandwidth"], 0)
    check("health not called", api.counts["system_health"], 0)
    check("smart key empty", out["smart_drive_health"], {})
    check("bandwidth key empty", out["bandwidth"], {})
    check("health key None", out["system_health"], None)

    print("\nvolume_every=3 over 7 cycles")
    api = StubApi()
    c = make_coordinator(api, volume_every=3)
    for _ in range(7):
        c._sync_update()
    # cycles 0, 3, 6 fetch -> 3 calls
    check("volumes fetched 3 times in 7 cycles", api.counts["volumes"], 3)
    check("system_stats fetched every cycle", api.counts["system_stats"], 7)

    print("\nfirst refresh always includes volumes even with a large N")
    api = StubApi()
    c = make_coordinator(api, volume_every=50)
    out = c._sync_update()
    check("volumes fetched on first cycle", api.counts["volumes"], 1)
    check("volumes present in data", bool(out["volumes"]), True)

    print("\na None result must not wipe a good cached value")
    api = StubApi()
    c = make_coordinator(api, volume_every=1)
    first = c._sync_update()
    check("good value cached", first["volumes"], {"vol1": {"free_size": 1, "total_size": 2}})
    api.volumes_return = None
    second = c._sync_update()
    check("cached value survives a None", second["volumes"],
          {"vol1": {"free_size": 1, "total_size": 2}})

    print()
    if FAILED:
        print(f"{len(FAILED)} FAILED: {FAILED}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
