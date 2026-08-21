# QNAP integration fork

A fork of the Home Assistant core `qnap` integration that makes the request
timeout and the poll interval configurable, and stops the slowest API call from
running on every cycle. It exists because the QNAP TS-412 on this network cannot
answer within the limits the core integration hard-codes.

## Why this fork exists

The 17 `sensor.qnap_*` entities were flapping between reporting and
`unavailable`. Over one measured 24 hour period they spent 89.1 percent of the
time reporting, 10.9 percent unavailable, and changed state 103 times. The log
line was `Timeout fetching qnap data`.

The cause was not the network and not the disks. Measurements on 2026-08-20 and
2026-08-21:

| Check | Result |
|---|---|
| Ping to the NAS | 0.37 ms |
| Disk utilisation (sda, sdb, sdc) | 7.2, 7.8, 2.8 percent |
| CPU usage median | 8.4 percent |
| Free RAM | 13 MB of 250 MB total |
| Swap pages written out | 337k |
| Load average on 1 core | swings 5 to 6, then falls to 0.77 |

The machine is a 2011 TS-412 with a single ARM core and 250 MB of RAM. It serves
Samba, NFS (including Frigate camera recordings), FTP and SSH. Under memory
pressure `kswapd` stalls periodically, and during those stalls its HTTP API
stops answering long enough to blow the timeout.

Timing each of the five calls the coordinator makes per cycle, using the same
`qnapstats` library the integration uses:

| Call | Median | Worst seen |
|---|---|---|
| `get_system_stats` | 2.44s | 2.72s |
| `get_system_health` | 0.63s | 0.92s |
| `get_smart_disk_health` | 0.40s | 0.90s |
| `get_volumes` | 3.88s | **8.46s** |
| `get_bandwidth` | 0.09s | 0.14s |

The core integration applies its timeout per request and defaults to 5 seconds.
`get_volumes` alone sits at 3.9 seconds on a good day, so any small slowdown
crosses the line, and a single failed call takes the whole cycle down with it,
which is why all 17 entities go unavailable together.

## What was tried first and did not work

**Raising the timeout in `.storage/core.config_entries` directly.** The value
applied, survived a restart, and was then silently reverted: Home Assistant
keeps config entries in memory and rewrites the whole file from that image at
moments outside our control, so the edit was overwritten. This is the same
non-durability that applies to MCP edits of automations.

**Changing the timeout from the UI.** Impossible upstream. `CONF_TIMEOUT` is not
in the config flow's `DATA_SCHEMA` at all, it only exists in the entry data as a
leftover from the old YAML import, with `DEFAULT_TIMEOUT = 5` as the constant.

**Disabling the volume sensors.** No effect. `_sync_update` calls all five API
methods in a fixed list regardless of which entities exist; the sensors merely
read from the finished `coordinator.data`. Disabling *every* entity does stop the
polling, because the coordinator unschedules itself when it has no listeners,
but that means losing SMART monitoring too.

**Using a cheaper `disk_select` parameter.** A dead end, and worth recording
because the first measurement was misleading. `disk_select=1` returns in 0.82s
against 4.28s for `disk_select=all`, but inspecting the response body shows it
returns **no volume data at all**. Same for values 2, 3 and 0. Only `all`
returns anything, so the cost cannot be avoided this way. Timing a call without
checking its payload is how that wrong conclusion was reached.

**Reducing the `include=all` parameter.** Also a dead end. `include=none` was
*slower* (4.18s median against 3.56s) and the response differs by only 465
bytes, so the per-folder walk is not where the time goes.

**SNMP instead of HTTP.** Not available. `Server Enable` is `FALSE` in the NAS
config and there is no `snmpd` binary on the device.

## What this fork changes

Four files differ from core, about 99 inserted lines.

`const.py` raises `DEFAULT_TIMEOUT` from 5 to 30 and adds
`DEFAULT_SCAN_INTERVAL_MINUTES` (5) and `DEFAULT_VOLUME_EVERY` (6).

`config_flow.py` adds `timeout`, `scan_interval_minutes` and `volume_every` to
`DATA_SCHEMA` with range validation, so all three are editable from the UI
through the reconfigure flow. Connection validation now uses the timeout being
chosen rather than the constant, so a value that is too tight for this NAS fails
during setup instead of producing a flapping integration later.

`coordinator.py` reads the poll interval from the config entry instead of the
hard-coded `timedelta(minutes=1)`, and fetches `get_volumes` only every Nth
cycle, reusing its last good value in between.

`manifest.json` gains a `version` field, which HA requires for custom
integrations.

`sensor.py` (488 lines) and `icons.json` are unchanged.

### Why the volume call is staggered

Volume usage is the slowest query and the slowest-changing data: it sat at
89.12 percent unchanged for a week. Fetching it every sixth poll keeps the
volume sensors accurate to within half an hour while removing the most unstable
call from most cycles. Two details in the implementation matter:

The cycle counter starts at 0 so the first refresh after a restart does include
volumes, otherwise the volume sensors would have no value until the sixth poll.
And a `None` result never replaces a good cached value, because that would make
the volume sensors unavailable for a whole window, which is the flapping this
fork exists to prevent.

## Layout

```
custom_components/qnap/    the integration, deployed as-is
deploy.sh                  validate, deploy, restart, verify
tools/add_strings.py       adds UI labels for the new fields (idempotent)
```

## Deploying

```bash
./deploy.sh            # validate and show what would change
./deploy.sh --apply    # deploy and restart HA
```

The folder lands at `/root/homeassistant/custom_components/qnap` on the HA host.
Because the domain stays `qnap`, the fork overrides the core integration while
keeping the existing config entry (`010d60ae1aca160ce6e3183fab324285`), the same
entity ids and all their recorded history.

Validation runs the Python files through the container's interpreter rather than
the local one. The integration uses 3.12+ type-alias syntax, so a local Python
3.10 reports a false syntax error.

## Reverting

```bash
ssh homeassistant 'rm -rf /root/homeassistant/custom_components/qnap'
```

Then restart HA. Core takes over again with the same config entry. Note that the
entry data will still hold `timeout`, `scan_interval_minutes` and
`volume_every`; core reads the first, ignores the other two, and its own
`timedelta(minutes=1)` applies again.

## Maintenance risk

This fork tracks two HA APIs, `DataUpdateCoordinator` and `ConfigFlow`. A
breaking change in either will break it, and the symptom will be the integration
failing to load after an HA update. Check the startup log if the QNAP entities
disappear after upgrading.

If core ever adds a configurable timeout or poll interval, delete this fork
rather than maintaining it.

The underlying `qnapstats` library (0.4.0) looks unmaintained; the core
coordinator itself carries a comment about an issue "not being solved
upstream". This fork does not replace the library, it only changes how often and
with what patience it is called.

## Related

The measurement scripts used for the diagnosis live in the Home Assistant
project at `~/work/home_assistant/tools/`: `qnap_probe_endpoints.py`,
`qnap_probe_diskusage.py`, `qnap_probe_diskselect.py` and
`qnap_set_timeout.py`.
