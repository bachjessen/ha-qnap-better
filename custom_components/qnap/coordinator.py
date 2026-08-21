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
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_ENABLE_BANDWIDTH,
    CONF_ENABLE_SMART,
    CONF_ENABLE_SYSTEM_HEALTH,
    CONF_ENABLE_VOLUMES,
    CONF_SCAN_INTERVAL_MINUTES,
    CONF_VOLUME_EVERY,
    DEFAULT_ENABLE_BANDWIDTH,
    DEFAULT_ENABLE_SMART,
    DEFAULT_ENABLE_SYSTEM_HEALTH,
    DEFAULT_ENABLE_VOLUMES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_TIMEOUT,
    DEFAULT_VOLUME_EVERY,
    DOMAIN,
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

        # Which optional calls to make. get_system_stats is always called: every
        # sensor takes its device_info from it.
        self.enable_system_health: bool = data.get(
            CONF_ENABLE_SYSTEM_HEALTH, DEFAULT_ENABLE_SYSTEM_HEALTH
        )
        self.enable_smart: bool = data.get(CONF_ENABLE_SMART, DEFAULT_ENABLE_SMART)
        self.enable_volumes: bool = data.get(
            CONF_ENABLE_VOLUMES, DEFAULT_ENABLE_VOLUMES
        )
        self.enable_bandwidth: bool = data.get(
            CONF_ENABLE_BANDWIDTH, DEFAULT_ENABLE_BANDWIDTH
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

    def _sync_update(self) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        fetch_volumes = self.enable_volumes and (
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
                self._api.get_system_health() if self.enable_system_health else None
            )
            data["smart_drive_health"] = (
                self._api.get_smart_disk_health() if self.enable_smart else {}
            )
            data["bandwidth"] = (
                self._api.get_bandwidth() if self.enable_bandwidth else {}
            )

            if fetch_volumes:
                volumes = self._api.get_volumes()
                # Only replace a good cached value with another good one. A None
                # here would make the volume sensors unavailable for a whole
                # volume_every window, which is the flapping this fork exists to
                # stop.
                if volumes:
                    self._cached_volumes = volumes
            data["volumes"] = self._cached_volumes or {}

        return data

    @override
    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        return await self.hass.async_add_executor_job(self._sync_update)
