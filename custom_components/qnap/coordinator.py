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
    CONF_SCAN_INTERVAL_MINUTES,
    CONF_VOLUME_EVERY,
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
        minutes = config_entry.data.get(
            CONF_SCAN_INTERVAL_MINUTES, DEFAULT_SCAN_INTERVAL_MINUTES
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )

        protocol = "https" if config_entry.data[CONF_SSL] else "http"
        self._verify_ssl = config_entry.data.get(CONF_VERIFY_SSL)

        self._api = QNAPStats(
            f"{protocol}://{config_entry.data.get(CONF_HOST)}",
            config_entry.data.get(CONF_PORT),
            config_entry.data.get(CONF_USERNAME),
            config_entry.data.get(CONF_PASSWORD),
            verify_ssl=self._verify_ssl,
            timeout=config_entry.data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
        )

        # get_volumes is by far the slowest call and carries the slowest-moving
        # data, so it is fetched every Nth cycle and cached in between. Start the
        # counter at 0 so the very first refresh does include it, otherwise the
        # volume sensors would have no value until the Nth cycle.
        self._volume_every = max(
            1, int(config_entry.data.get(CONF_VOLUME_EVERY, DEFAULT_VOLUME_EVERY))
        )
        self._cycle = 0
        self._cached_volumes: dict[str, Any] | None = None

    def _sync_update(self) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        fetch_volumes = self._cycle % self._volume_every == 0
        self._cycle += 1

        with (
            suppress_insecure_request_warning()
            if not self._verify_ssl
            else nullcontext()
        ):
            data = {
                "system_stats": self._api.get_system_stats(),
                "system_health": self._api.get_system_health(),
                "smart_drive_health": self._api.get_smart_disk_health(),
                "bandwidth": self._api.get_bandwidth(),
            }

            if fetch_volumes or self._cached_volumes is None:
                volumes = self._api.get_volumes()
                # Only replace a good cached value with another good one. A None
                # here would make the volume sensors unavailable for a whole
                # volume_every window, which is exactly the flapping this fork
                # exists to stop.
                if volumes:
                    self._cached_volumes = volumes
            data["volumes"] = self._cached_volumes or {}

        return data

    @override
    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Get the latest data from the Qnap API."""
        return await self.hass.async_add_executor_job(self._sync_update)
