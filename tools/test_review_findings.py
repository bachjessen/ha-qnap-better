#!/usr/bin/env python3
"""Reproduce two defects found while reviewing the call-skipping change.

1. Stale volume cache. _cached_volumes is never cleared, and the data dict is
   built as "self._cached_volumes or {}" regardless of whether volumes were
   wanted this cycle. So once volumes have been fetched, switching them off
   leaves the sensors reporting a frozen old value forever instead of going
   unavailable.

2. Unrecognised unique_id shape. If an entity's unique_id does not match the
   expected "<serial>_<key>" shape, it matches no key, contributes nothing, and
   its call is silently dropped. A single such entity in an otherwise disabled
   group means the group stops being fetched while its entity is still enabled
   and expecting data.

Run inside the HA container:
    docker exec homeassistant python3 /config/test_review_findings.py
"""
import sys
from unittest.mock import MagicMock

ALL_CALLS = {"system_health", "smart", "bandwidth", "volumes"}


class StubApi:
    def __init__(self):
        self.counts = {k: 0 for k in
                       ("system_stats", "system_health", "smart", "volumes", "bandwidth")}
        self.volumes_return = {"vol1": {"free_size": 1, "total_size": 2}}

    def get_system_stats(self):
        self.counts["system_stats"] += 1
        return {"system": {"name": "n", "model": "m", "temp_c": 1},
                "firmware": {"version": "1"}, "cpu": {"temp_c": 1, "usage_percent": 1},
                "memory": {"free": 1, "total": 2}, "nics": {},
                "uptime": {"days": 0, "hours": 0, "minutes": 0, "seconds": 0}}

    def get_system_health(self):
        self.counts["system_health"] += 1
        return "good"

    def get_smart_disk_health(self):
        self.counts["smart"] += 1
        return {"1": {}}

    def get_volumes(self):
        self.counts["volumes"] += 1
        return self.volumes_return

    def get_bandwidth(self):
        self.counts["bandwidth"] += 1
        return {}


def build(api, **overrides):
    sys.path.insert(0, "/config/custom_components_test")
    import qnap.coordinator as mod
    mod.QNAPStats = lambda *a, **k: api
    data = {"host": "h", "port": 1, "username": "u", "password": "p",
            "ssl": False, "verify_ssl": True}
    data.update(overrides)
    entry = MagicMock()
    entry.data = data
    entry.unique_id = "SER"
    c = object.__new__(mod.QnapCoordinator)
    mod.QnapCoordinator.__init__(c, MagicMock(), entry)
    return c, mod


def registry(mod, uids):
    entries = []
    for uid, enabled in uids.items():
        e = MagicMock()
        e.unique_id = uid
        e.disabled_by = None if enabled else "user"
        entries.append(e)
    mod.er.async_get = lambda hass: MagicMock()
    mod.er.async_entries_for_config_entry = lambda reg, eid: entries


def main():
    failures = []

    print("finding 1: volumes stop being wanted after having been cached")
    api = StubApi()
    c, _ = build(api, volume_every=1)
    first = c._sync_update(ALL_CALLS)
    print(f"  cycle 1, volumes wanted   -> {first['volumes']}")
    # Now nothing consumes volumes any more (all volume entities disabled).
    second = c._sync_update(ALL_CALLS - {"volumes"})
    print(f"  cycle 2, volumes NOT wanted -> {second['volumes']}")
    if second["volumes"]:
        print("  FAIL stale cached volumes still served after the call was dropped")
        failures.append("stale volume cache")
    else:
        print("  PASS volumes cleared once nothing consumes them")
    print(f"  get_volumes call count: {api.counts['volumes']} (should be 1)")

    print("\nfinding 2: an entity whose unique_id does not match the expected shape")
    api = StubApi()
    c, mod = build(api)
    # One enabled drive entity, but with a unique_id that carries no serial
    # prefix, as an older or hand-edited registry entry might.
    registry(mod, {"drive_temp_1": True})
    got = c._calls_with_live_entities()
    print(f"  enabled entity 'drive_temp_1' (no serial prefix) -> needed={got or set()}")
    if "smart" not in got:
        print("  FAIL its call was dropped while the entity is enabled")
        failures.append("unmatched unique_id drops a call")
    else:
        print("  PASS matched anyway")

    print()
    if failures:
        print(f"{len(failures)} defect(s) reproduced: {failures}")
        return 1
    print("no defects reproduced")
    return 0


if __name__ == "__main__":
    sys.exit(main())
