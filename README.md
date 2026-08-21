# QNAP NAS Advanced

A drop-in replacement for the Home Assistant core `qnap` integration. It makes
the request timeout and the poll interval configurable from the UI, and lets you
switch off individual API calls so a slow or elderly NAS stops timing out.

Everything else is identical to core: same domain, same entities, same entity
names and the same recorded history. It appears in the integrations list as
"QNAP NAS Advanced" so you can tell at a glance which one is running.

## The problem this solves

On a QNAP TS-412 the 17 `sensor.qnap_*` entities were flapping between reporting
and `unavailable`. Over one measured 24 hour window they spent 89.1 percent of
the time reporting, 10.9 percent unavailable, and changed state 103 times. The
only symptom in the log was:

```
ERROR [homeassistant.components.qnap.coordinator] Timeout fetching qnap data
```

The core integration polls every 60 seconds, calls five API endpoints back to
back, and applies a 5 second timeout to each request. If any single call exceeds
it, the whole cycle fails and every entity goes unavailable together until the
next successful poll.

Timing those five calls with the same `qnapstats` library the integration uses:

| Call | Median | Worst seen |
|---|---|---|
| `get_system_stats` | 2.44s | 2.72s |
| `get_system_health` | 0.63s | 0.92s |
| `get_smart_disk_health` | 0.40s | 0.90s |
| `get_volumes` | 3.88s | **8.46s** |
| `get_bandwidth` | 0.09s | 0.14s |

`get_volumes` alone sits at 3.9 seconds on a good day, half a second below the
limit. Any small slowdown crosses it. An 8.46 second response was captured
directly during testing.

The cause was not the network or the disks:

| Check | Result |
|---|---|
| Ping to the NAS | 0.37 ms |
| Disk utilisation (sda, sdb, sdc) | 7.2, 7.8, 2.8 percent |
| CPU usage median | 8.4 percent |
| Free RAM | 13 MB of 250 MB total |
| Swap pages written out | 337k |
| Load average on 1 core | swings 5 to 6, then falls to 0.77 |

The machine is a 2011 model with one ARM core and 250 MB of RAM, serving Samba,
NFS, FTP and SSH. Under memory pressure `kswapd` stalls, and during those stalls
the HTTP API stops answering long enough to blow a 5 second timeout.

## What you can configure

All of these appear in the normal config flow, and can be changed afterwards
through the integration's **Reconfigure** option without editing any files.

| Setting | Default | Range | Effect |
|---|---|---|---|
| Request timeout | 30s | 5 to 120 | Per-request patience |
| Poll interval | 5 min | 1 to 60 | How often the NAS is queried |
| Fetch volume usage | on | | Used space per volume, the slowest call |
| Fetch volume usage every N polls | 6 | 1 to 100 | Only applies when volumes are on |

Defaults match core behaviour for a healthy NAS, apart from the timeout and
interval, which are raised because the tight defaults are what caused the
flapping in the first place.

### Calls stop on their own

There is no switch for system health, SMART or throughput, because none is
needed. A call is skipped automatically once every entity that depends on it is
disabled in the entity registry. Disable the throughput sensors and
`get_bandwidth` stops being made; nothing is ever asked of the NAS that nobody is
looking at.

Volume usage keeps an explicit switch anyway. It is by far the most expensive
call, so it is the first thing to reach for when the integration times out, and
it deserves to be findable in the settings form rather than requiring you to work
out which entities to disable.

`get_system_stats` is always fetched and has no switch either: every sensor
builds its `device_info` from it. It also supplies CPU, memory, system
temperature, uptime, network link status, link speed and error counts, so those
sensors are free.

Note which sensors share a call. Throughput covers only the tx and rx sensors;
link status, speed and error counts come from `get_system_stats`. System health
covers only the `status` sensor, while system temperature and uptime do not.

The sensor-to-call mapping is explicit and covers all 20 sensor keys, with a test
asserting none is unmapped, so a sensor added upstream surfaces as a test failure
rather than being silently assumed free.

Two safeguards in the implementation. Before the platform registers anything the
registry is empty, and that case fetches everything: returning nothing would
deadlock, since no calls means no data, no data means no entities, and no
entities would mean no calls forever. And the registry is read on the event loop
rather than in the executor, because it is not thread safe.

### Why volume usage is staggered rather than just slow

Volume usage is the slowest query and carries the slowest-changing data. On the
machine this was built for it read 89.12 percent unchanged for a week. Fetching
it every sixth poll keeps the sensors accurate to within half an hour while
taking the most unstable call out of most cycles.

Two implementation details matter. The cycle counter starts at zero, so the
first refresh after a restart does include volumes; otherwise the volume sensors
would sit empty until the sixth poll. And a `None` result never overwrites a
good cached value, because that would blank the volume sensors for a whole
window, which is exactly the flapping this integration exists to avoid.

## Installation

### HACS

Add this repository as a custom repository of type **Integration**, install it,
then restart Home Assistant.

Because the domain is `qnap`, this **overrides** the core integration. An
existing QNAP setup keeps its config entry, its entity ids and all of their
recorded history. The new settings appear under Reconfigure with the defaults
above.

### Manual

Copy `custom_components/qnap` into your Home Assistant `config/custom_components`
directory and restart.

## Removing it

Delete `custom_components/qnap` and restart. Core takes over again with the same
config entry.

The entry will still hold `timeout`, `scan_interval_minutes`, `volume_every` and
`enable_volumes`. Core reads `timeout` and ignores the rest, and its own 60
second interval applies again.

## Approaches that did not work

Recorded so nobody repeats them.

**Editing `timeout` in `.storage/core.config_entries`.** The value applies and
even survives a restart, then gets silently reverted. Home Assistant holds config
entries in memory and rewrites the whole file from that image at moments you do
not control.

**Changing the timeout from the UI on core.** Not possible. `CONF_TIMEOUT` is
absent from the core config flow's schema; it exists in the entry data only as a
leftover from the old YAML import, with a hard-coded default of 5.

**Disabling the volume sensors on core.** No effect. `_sync_update` calls all
five endpoints in a fixed list regardless of which entities exist, and the
sensors just read the finished result. Disabling *every* entity does stop the
polling, since a coordinator with no listeners unschedules itself, but that costs
you SMART monitoring too. This integration makes the calls themselves optional
instead.

**Using a cheaper `disk_select` parameter.** A dead end, and the first
measurement was actively misleading. `disk_select=1` returns in 0.82s against
4.28s for `disk_select=all`, but its response body contains **no volume data at
all**. Same for 2, 3 and 0. Only `all` returns anything.

**Dropping `include=all`.** Also a dead end. `include=none` measured *slower*
(4.18s median against 3.56s) and the response differs by 465 bytes, so the
per-folder walk is not where the time goes.

**SNMP instead of HTTP.** Not available on the tested device: `Server Enable` is
`FALSE` in its config and there is no `snmpd` binary.

## Differences from core, file by file

| File | Change |
|---|---|
| `const.py` | Timeout default 5 to 30, new interval and volume-stagger constants, plus the sensor-key to API-call mapping |
| `config_flow.py` | Four new schema fields with range validation; connection test uses the chosen timeout; password optional on reconfigure |
| `coordinator.py` | Interval from config, optional calls, registry-driven call skipping, volume staggering and caching |
| `sensor.py` | Guards the per-device reads so a skipped call cannot raise |
| `manifest.json` | Adds `version` (required for custom integrations), renames to "QNAP NAS Advanced", points documentation and issues at this repo |
| `translations/en.json` | Ships resolved English, since HACS installs skip HA's translation build |

`icons.json` is untouched. `sensor.py` differs by only a few lines out of 488.

## Development

```
custom_components/qnap/           the integration
deploy.sh                         validate, deploy to a HA host over ssh, restart
tools/add_strings.py              generate UI labels and translations (idempotent)
tools/test_coordinator_logic.py   32 checks on call selection, registry skipping and caching
tools/test_review_findings.py     regression checks for defects found in review
tools/test_config_flow_schema.py  17 checks on the schemas, field order and optional password
hacs.json                         HACS metadata
```

Validate and test against the container's interpreter, not your local one. The
integration uses 3.12+ type-alias syntax, so an older local Python reports a
false syntax error:

```bash
docker exec homeassistant python3 /config/test_coordinator_logic.py
```

`deploy.sh` does that compile check automatically before copying anything.

## Maintenance risk

This tracks two Home Assistant APIs, `DataUpdateCoordinator` and `ConfigFlow`. A
breaking change in either will stop it loading, and the symptom is the QNAP
entities disappearing after an HA upgrade. Check the startup log if that happens.

If core ever gains a configurable timeout and poll interval, delete this and go
back to core.

The underlying `qnapstats` library (0.4.0) appears unmaintained, and the core
coordinator itself carries a comment about a library issue "not being solved
upstream". This integration does not replace the library. It only changes how
often, how patiently, and which of its calls are made.

## Credit

Based on the Home Assistant core `qnap` integration by @disforw. The changes here
are limited to polling behaviour and configurability.
