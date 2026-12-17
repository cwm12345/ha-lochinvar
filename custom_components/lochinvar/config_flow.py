"""Config flow for Lochinvar boilers."""

# Written by Claude, guided by Chris.

from __future__ import annotations

import logging
from typing import Any

from modbus_connection import ModbusError, ModbusTcpParams
import voluptuous as vol

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from . import setpoint_scale, unique_id_for
from .const import (
    CONF_HEAT_SOURCE,
    CONF_OUTDOOR_TEMPERATURE_SOURCE,
    CONF_SETPOINT_ON_VOLTS,
    CONF_SETPOINT_TEMPERATURE_AT_MAX,
    CONF_SETPOINT_TEMPERATURE_AT_MIN,
    CONF_SETPOINT_VOLTS_AT_MAX,
    CONF_SETPOINT_VOLTS_AT_MIN,
    CONF_TEMPERATURE_UNIT,
    CONF_UNIT_ID,
    CONF_WATER_SETPOINT_SOURCE,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    SCALE_DEFAULTS,
)
from .lochinvar_modbus import LochinvarBoiler, TemperatureUnit

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
            NumberSelector(
                NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=65535)
            ),
            vol.Coerce(int),
        ),
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): vol.All(
            NumberSelector(
                NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=247)
            ),
            vol.Coerce(int),
        ),
        vol.Required(
            CONF_TEMPERATURE_UNIT, default=TemperatureUnit.FAHRENHEIT.value
        ): SelectSelector(
            SelectSelectorConfig(
                options=[unit.value for unit in TemperatureUnit],
                mode=SelectSelectorMode.LIST,
            )
        ),
    }
)


async def _async_probe(
    hass: HomeAssistant, host: str, port: int, unit_id: int, unit: TemperatureUnit
) -> None:
    """Read the boiler once over a temporary unit, or raise."""
    params = ModbusTcpParams(host=host, port=port)
    async with async_get_temporary_unit(hass, params, unit_id) as modbus_unit:
        report = await LochinvarBoiler(modbus_unit, unit).async_update()
    if not report.updated:
        raise next(iter(report.failed.values()))


class LochinvarConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a Lochinvar boiler config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> LochinvarOptionsFlow:
        """Return the options flow."""
        return LochinvarOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the gateway, unit ID and display unit; check the boiler answers."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            unit_id = user_input[CONF_UNIT_ID]
            await self.async_set_unique_id(unique_id_for(host, port, unit_id))
            self._abort_if_unique_id_configured()
            try:
                await _async_probe(
                    self.hass,
                    host,
                    port,
                    unit_id,
                    TemperatureUnit(user_input[CONF_TEMPERATURE_UNIT]),
                )
            except (ModbusError, HomeAssistantError) as err:
                _LOGGER.debug("Could not read the boiler: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title=DEFAULT_NAME, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA, user_input
            ),
            errors=errors,
        )


def _with_default(key: str) -> vol.Required:
    """Make a required option that defaults to the manual's value."""
    return vol.Required(key, default=SCALE_DEFAULTS[key])


_VOLTS = NumberSelector(
    NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=0, max=10, step=0.1)
)
_DEGREES = NumberSelector(
    NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=-40, max=250, step=1)
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_OUTDOOR_TEMPERATURE_SOURCE): EntitySelector(
            EntitySelectorConfig(
                domain="sensor", device_class=SensorDeviceClass.TEMPERATURE
            )
        ),
        vol.Optional(CONF_WATER_SETPOINT_SOURCE): EntitySelector(
            EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        ),
        vol.Optional(CONF_HEAT_SOURCE): EntitySelector(
            EntitySelectorConfig(domain=["binary_sensor", "input_boolean", "switch"])
        ),
        _with_default(CONF_SETPOINT_TEMPERATURE_AT_MIN): _DEGREES,
        _with_default(CONF_SETPOINT_TEMPERATURE_AT_MAX): _DEGREES,
        _with_default(CONF_SETPOINT_VOLTS_AT_MIN): _VOLTS,
        _with_default(CONF_SETPOINT_VOLTS_AT_MAX): _VOLTS,
        _with_default(CONF_SETPOINT_ON_VOLTS): _VOLTS,
    }
)


class LochinvarOptionsFlow(OptionsFlow):
    """Choose what Home Assistant writes into the boiler."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the sources, or leave them empty for none, and the BMS scale."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                setpoint_scale(user_input)
            except ValueError:
                errors["base"] = "invalid_scale"
            else:
                return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, user_input or self.config_entry.options
            ),
            errors=errors,
        )
