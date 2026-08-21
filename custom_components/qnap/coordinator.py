"""Data coordinator for the qnap integration."""

from contextlib import contextmanager, nullcontext
from datetime import timedelta
import logging
from typing import Any, override
import warnings

from qnapstats import QNAPStats
import urllib3

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_ENABLE_VOLUMES,
    CONF_SCAN_INTERVAL_MINUTES,
    CONF_VOLUME_EVERY,
    DEFAULT_ENABLE_VOLUMES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_TIMEOUT,
    DEFAULT_VOLUME_EVERY,
    DOMAIN,
    KEYS_BY_CALL,
)

type QnapConfigEntry = ConfigEntry[QnapCoordinator]

_LOGGER = logging.getLogger(__name__)


@contextmanager
def suppress_insecure_request_warning():
    """Context manager to suppress InsecureRequestWarning.

    Was added in here to solve the following issue, not being solved upstream.
    https://github.com/colinodell/python-qnapstats/issues/96
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
        yield


class QnapCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Custom coordinator for the qnap integration."""

    config_entry: QnapConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: QnapConfigEntry) -> None:
        """Initialize the qnap coordinator."""
        data = config_entry.data
        minutes = data.get(
            CONF_SCAN_INTERVAL_MINUTES, DEFAULT_SCAN_INTERVAL_MINUTES
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )

        protocol = "https" if data[CONF_SSL] else "http"
        self._verify_ssl = data.get(CONF_VERIFY_SSL)

        self._api = QNAPStats(
            f"{protocol}://{data.get(CONF_HOST)}",
            data.get(CONF_PORT),
            data.get(CONF_USERNAME),
            data.get(CONF_PASSWORD),
            verify_ssl=self._verify_ssl,
            timeout=data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
        )

        # Volume usage is the only call with an explicit switch. The rest stop on
        # their own once nothing consumes them, see _calls_with_live_entities.
        # get_system_stats is always called: every sensor takes its device_info
        # from it.
        self.enable_volumes: bool = data.get(
            CONF_ENABLE_VOLUMES, DEFAULT_ENABLE_VOLUMES
        )

        # When volumes are enabled they are still fetched only every Nth cycle,
        # because it is the slowest and least stable call. Start the counter at 0
        # so the first refresh includes it, otherwise the volume sensors would
        # have no value until the Nth poll.
        self._volume_every = max(
            1, int(data.get(CONF_VOLUME_EVERY, DEFAULT_VOLUME_EVERY))
        )
        self._cycle = 0
        self._cached_volumes: dict[str, Any] | None = None

    def _calls_with_live_entities(self) -> set[str]:
        """Return the optional calls that still have an enabled entity.

        Runs on the event loop, not in the executor, because the entity registry
        is not thread safe.

        Before the platform has registered anything there is nothing to go on,
        so every call is reported as needed. Returning an empty set there would
        deadlock: no calls means no data, no data means no entities, and no
        entities would mean no calls forever.
        """
        all_calls = set(KEYS_BY_CALL)
        registry = er.async_get(self.hass)
        entries = er.async_entries_for_config_entry(
            registry, self.config_entry.entry_id
        )
        if not entries:
            return all_calls

        serial = self.config_entry.unique_id
        prefix = f"{serial}_" if serial else ""

        needed: set[str] = set()
        for entry in entries:
            if entry.disabled_by is not None:
                continue
            uid = entry.unique_id
            if prefix and uid.startswith(prefix):
                uid = uid[len(prefix) :]
            for call, keys in KEYS_BY_CALL.items():
                if call in needed:
                    continue
                if any(uid == key or uid.startswith(f"{key}_") for key in keys):
                    needed.add(call)

        return needed

    def _sync_update(self, needed: set[str]) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        # Health, SMART and bandwidth are driven purely by whether anything still
        # consumes them. Volume usage additionally honours its explicit switch.
        want_health = "system_health" in needed
        want_smart = "smart" in needed
        want_bandwidth = "bandwidth" in needed
        want_volumes = self.enable_volumes and "volumes" in needed

        fetch_volumes = want_volumes and (
            self._cycle % self._volume_every == 0 or self._cached_volumes is None
        )
        self._cycle += 1

        with (
            suppress_insecure_request_warning()
            if not self._verify_ssl
            else nullcontext()
        ):
            data: dict[str, Any] = {
                "system_stats": self._api.get_system_stats(),
            }

            data["system_health"] = (
                self._api.get_system_health() if want_health else None
            )
            data["smart_drive_health"] = (
                self._api.get_smart_disk_health() if want_smart else {}
            )
            data["bandwidth"] = self._api.get_bandwidth() if want_bandwidth else {}

            if want_volumes:
                if fetch_volumes:
                    volumes = self._api.get_volumes()
                    # Only replace a good cached value with another good one. A
                    # None here would blank the volume sensors for a whole
                    # volume_every window, which is the flapping this fork exists
                    # to stop.
                    if volumes:
                        self._cached_volumes = volumes
                data["volumes"] = self._cached_volumes or {}
            else:
                # Nothing wants volumes any more, either because the switch went
                # off or because every volume entity was disabled. Drop the cache
                # rather than keep serving it: a frozen value that never updates
                # again is worse than no value, since nothing signals that it has
                # stopped tracking reality.
                self._cached_volumes = None
                data["volumes"] = {}

        return data

    @override
    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        needed = self._calls_with_live_entities()
        return await self.hass.async_add_executor_job(self._sync_update, needed)
