"""Config flow to configure qnap component."""

import logging
from typing import Any, override

from qnapstats import QNAPStats
from requests.exceptions import ConnectTimeout
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_ENABLE_VOLUMES,
    CONF_SCAN_INTERVAL_MINUTES,
    CONF_VOLUME_EVERY,
    DEFAULT_ENABLE_VOLUMES,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_SSL,
    DEFAULT_TIMEOUT,
    DEFAULT_VERIFY_SSL,
    DEFAULT_VOLUME_EVERY,
    DOMAIN,
)

# Everything from CONF_TIMEOUT down is the reason this fork exists. Upstream
# hard-codes the poll interval, keeps timeout out of the schema entirely, and
# always calls all five API endpoints. On slow hardware the only way to change
# any of it was to edit .storage, which HA overwrites from memory at
# unpredictable moments.
#
# get_system_stats has no toggle on purpose: every sensor builds its device_info
# from it, so switching it off would leave the integration with no devices.
def _build_schema(*, password_required: bool) -> vol.Schema:
    """Build the field schema, with the password required or not.

    Built by a function rather than by extending a base schema, because
    vol.Schema.extend appends replaced keys at the end of the dict and the UI
    renders fields in dict order. Extending would have pushed the password field
    below all the tuning options instead of leaving it under the username.
    """
    password_key = (
        vol.Required(CONF_PASSWORD)
        if password_required
        else vol.Optional(CONF_PASSWORD)
    )
    return vol.Schema(
        {
            vol.Required(CONF_HOST): cv.string,
            vol.Required(CONF_USERNAME): cv.string,
            password_key: cv.string,
            vol.Optional(CONF_SSL, default=DEFAULT_SSL): cv.boolean,
            vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): cv.boolean,
            vol.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
            vol.Optional(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): vol.All(
                vol.Coerce(int), vol.Range(min=5, max=120)
            ),
            vol.Optional(
                CONF_SCAN_INTERVAL_MINUTES, default=DEFAULT_SCAN_INTERVAL_MINUTES
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=10080)),
            vol.Optional(
                CONF_ENABLE_VOLUMES, default=DEFAULT_ENABLE_VOLUMES
            ): cv.boolean,
            vol.Optional(CONF_VOLUME_EVERY, default=DEFAULT_VOLUME_EVERY): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=100)
            ),
        }
    )


DATA_SCHEMA = _build_schema(password_required=True)

# Reconfigure keeps the same field order but leaves the password optional, so
# changing a poll interval does not force you to retype the credentials.
RECONFIGURE_SCHEMA = _build_schema(password_required=False)

_LOGGER = logging.getLogger(__name__)


class QnapConfigFlow(ConfigFlow, domain=DOMAIN):
    """Qnap configuration flow."""

    VERSION = 1

    async def _async_validate_input(
        self, user_input: dict[str, Any]
    ) -> tuple[dict[str, str], dict[str, Any] | None]:
        """Validate user input by connecting to the QNAP device."""
        errors: dict[str, str] = {}
        host = user_input[CONF_HOST]
        protocol = "https" if user_input[CONF_SSL] else "http"
        api = QNAPStats(
            host=f"{protocol}://{host}",
            port=user_input[CONF_PORT],
            username=user_input[CONF_USERNAME],
            password=user_input[CONF_PASSWORD],
            verify_ssl=user_input[CONF_VERIFY_SSL],
            # Validate with the timeout the user is actually choosing, so a value
            # that is too tight for this NAS fails here instead of silently
            # producing a flapping integration later.
            timeout=user_input.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
        )
        try:
            stats = await self.hass.async_add_executor_job(api.get_system_stats)
        except ConnectTimeout:
            errors["base"] = "cannot_connect"
        except TypeError:
            errors["base"] = "invalid_auth"
        except Exception:
            _LOGGER.exception("Unexpected error")
            errors["base"] = "unknown"
        else:
            return errors, stats
        return errors, None

    @override
    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle a flow initialized by the user."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, stats = await self._async_validate_input(user_input)
            if not errors and stats is not None:
                unique_id = stats["system"]["serial_number"]
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                title = stats["system"]["name"]
                return self.async_create_entry(title=title, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle reconfiguration of the integration."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()

        if user_input is not None:
            # An empty password field means "keep the one you already have", so
            # changing a poll interval does not require retyping credentials.
            user_input = dict(user_input)
            if not user_input.get(CONF_PASSWORD):
                user_input[CONF_PASSWORD] = reconfigure_entry.data[CONF_PASSWORD]

            errors, stats = await self._async_validate_input(user_input)
            if not errors and stats is not None:
                unique_id = stats["system"]["serial_number"]
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data_updates=user_input,
                )

        # Show every current value except the password, which is never sent to
        # the browser. The field renders empty and stays optional.
        suggested_values: dict[str, Any] = dict(user_input or reconfigure_entry.data)
        suggested_values.pop(CONF_PASSWORD, None)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA,
                suggested_values,
            ),
            errors=errors,
        )
