"""Write the outdoor temperature, a water setpoint and the space-heat call."""

# Written by Claude, guided by Chris.

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging

from modbus_connection import ModbusError

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import FEED_INTERVAL
from .coordinator import LochinvarCoordinator
from .lochinvar_modbus import SetpointScale, TemperatureUnit

_LOGGER = logging.getLogger(__name__)

_HA_UNIT = {
    TemperatureUnit.FAHRENHEIT: UnitOfTemperature.FAHRENHEIT,
    TemperatureUnit.CELSIUS: UnitOfTemperature.CELSIUS,
}

# What gets written for the outdoor temperature, clamped to what the library
# will encode. Fahrenheit stops at 32 F: a live boiler fed anything under 0 C
# dropped its space-heat demand, and a reset curve is at its cap long before
# then, so 32 behaves the same.
_CLAMP = {
    TemperatureUnit.FAHRENHEIT: (32.0, 140.0),
    TemperatureUnit.CELSIUS: (-40.0, 60.0),
}


class BmsWriter:
    """The one writer of a boiler's BMS commands.

    Every FEED_INTERVAL seconds, and once as soon as it starts, it writes in
    one pass the outdoor temperature (when an outdoor source is set and has a
    value), the water setpoint (when a setpoint source is set and has a value
    the boiler can take) and the space-heat call (when a heat source is set
    and is on or off). A command whose source has no usable value is stopped
    in that same pass, so the boiler is back on its own outdoor sensor, its
    own thermostat call or its own space heat setpoint within one interval.

    One writer matters: every write to the configuration register counts as a
    refresh, so two writers each keeping the other's bits would keep stale
    commands alive.

    If Home Assistant stops, the boiler drops the setpoint after its BAS
    TIMEOUT and the outdoor value after about 5 minutes.
    """

    def __init__(  # noqa: PLR0913
        self,
        hass: HomeAssistant,
        coordinator: LochinvarCoordinator,
        *,
        outdoor_source: str | None = None,
        setpoint_source: str | None = None,
        scale: SetpointScale | None = None,
        heat_source: str | None = None,
    ) -> None:
        """Initialize the writer."""
        self.hass = hass
        self.coordinator = coordinator
        self.outdoor_source = outdoor_source
        self.setpoint_source = setpoint_source
        self.scale = scale
        self.heat_source = heat_source
        self.outdoor_value: float | None = None
        self.setpoint_value: float | None = None
        self.heat_value: bool | None = None
        self._writing = False
        self._unsub: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._error_logged = False
        self._refused: float | None = None

    @property
    def _unit(self) -> TemperatureUnit:
        return self.coordinator.device.temperature_unit

    @callback
    def async_start(self) -> None:
        """Write once now, then every FEED_INTERVAL seconds."""
        self.hass.async_create_task(
            self._async_tick(), "Lochinvar BMS writer first write"
        )
        self._unsub = async_track_time_interval(
            self.hass,
            self._async_tick,
            timedelta(seconds=FEED_INTERVAL),
            name="Lochinvar BMS writer",
            cancel_on_shutdown=True,
        )

    async def async_stop(self) -> None:
        """Stop writing and hand everything back to the boiler."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        async with self._lock:
            if self._writing:
                await self._async_write(None, None, None, "the writer was stopped")

    def _source_value(self, source: str | None) -> float | None:
        """Return a source's temperature in the boiler's unit, or None."""
        if source is None:
            return None
        state = self.hass.states.get(source)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if unit not in TemperatureConverter.VALID_UNITS:
            return None
        return TemperatureConverter.convert(value, unit, _HA_UNIT[self._unit])

    def _heat(self) -> bool | None:
        """Return the space-heat call to command, or None to leave it to the boiler."""
        if self.heat_source is None:
            return None
        state = self.hass.states.get(self.heat_source)
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    def _setpoint(self) -> float | None:
        """Return the setpoint to command, or None to leave it to the boiler."""
        value = self._source_value(self.setpoint_source)
        if value is None or self.scale is None:
            self._refused = None
            return None
        value = round(value, 1)
        try:
            self.scale.percent(value)
        except ValueError:
            if self._refused != value:
                _LOGGER.warning(
                    "%s: %s asks for a %s water setpoint, outside the %s to %s the"
                    " boiler takes; leaving the water temperature to the boiler",
                    self.coordinator.name,
                    self.setpoint_source,
                    value,
                    self.scale.lowest_setpoint,
                    self.scale.temperature_at_max,
                )
                self._refused = value
            return None
        self._refused = None
        return value

    async def _async_tick(self, now: datetime | None = None) -> None:
        """Write what the sources ask for now."""
        if self._lock.locked():
            return  # the previous write is still waiting on the gateway
        async with self._lock:
            outdoor = self._source_value(self.outdoor_source)
            if outdoor is not None:
                low, high = _CLAMP[self._unit]
                outdoor = round(min(max(outdoor, low), high), 1)
            setpoint = self._setpoint()
            heat = self._heat()
            if (
                outdoor is None
                and setpoint is None
                and heat is None
                and not self._writing
            ):
                return  # nothing to command and nothing to hand back
            await self._async_write(
                outdoor, setpoint, heat, "a source has no usable value"
            )

    async def _async_write(
        self,
        outdoor: float | None,
        setpoint: float | None,
        heat: bool | None,
        why: str,
    ) -> None:
        """Write one pass and log what changed."""
        try:
            await self.coordinator.device.bms.async_write_commands(
                outdoor_temperature=outdoor,
                water_setpoint=setpoint,
                scale=self.scale,
                heat_enable=heat,
            )
        except ModbusError as err:
            if not self._error_logged:
                _LOGGER.warning(
                    "%s: could not write the BMS commands, so the boiler will fall"
                    " back to its own control: %s",
                    self.coordinator.name,
                    err,
                )
                self._error_logged = True
            return
        if self._error_logged:
            _LOGGER.info("%s: writing the BMS commands again", self.coordinator.name)
        self._error_logged = False
        self._log_change("outdoor temperature", self.outdoor_value, outdoor, why)
        self._log_change("water setpoint", self.setpoint_value, setpoint, why)
        self._log_heat(heat, why)
        self.outdoor_value = outdoor
        self.setpoint_value = setpoint
        self.heat_value = heat
        self._writing = outdoor is not None or setpoint is not None or heat is not None

    def _log_heat(self, after: bool | None, why: str) -> None:
        before = self.heat_value
        if before == after:
            return
        if after is None:
            _LOGGER.warning(
                "%s: %s; the space-heat call is back with the boiler",
                self.coordinator.name,
                why,
            )
        else:
            _LOGGER.info(
                "%s: commanding space heat %s",
                self.coordinator.name,
                "on" if after else "off",
            )

    def _log_change(
        self, what: str, before: float | None, after: float | None, why: str
    ) -> None:
        if before is None and after is not None:
            _LOGGER.info("%s: commanding the %s", self.coordinator.name, what)
        elif before is not None and after is None:
            _LOGGER.warning(
                "%s: %s; the %s is back with the boiler",
                self.coordinator.name,
                why,
                what,
            )
