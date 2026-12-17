"""Constants for the Lochinvar boiler integration."""

# Written by Claude, guided by Chris.

DOMAIN = "lochinvar"

MANUFACTURER = "Lochinvar"
MODEL = "Boiler with MODB-I-O board"
DEFAULT_NAME = "Boiler"

CONF_UNIT_ID = "unit_id"
CONF_TEMPERATURE_UNIT = "temperature_unit"
DEFAULT_PORT = 502
DEFAULT_UNIT_ID = 1

SCAN_INTERVAL = 30

CONF_OUTDOOR_TEMPERATURE_SOURCE = "outdoor_temperature_source"
CONF_WATER_SETPOINT_SOURCE = "water_setpoint_source"
CONF_HEAT_SOURCE = "heat_source"
FEED_INTERVAL = 30
"""Seconds between BMS command writes. The manual asks for a refresh at least
every 4 minutes; a live boiler kept an unrefreshed outdoor value 5 min 10 s.
A water setpoint lapses after the boiler's BAS TIMEOUT, so keep that above
this interval."""

# The boiler's BMS settings that turn a setpoint into its 0-10 V input
# (installer menu, Control Modes, with BMS TYPE set to SETPOINT). Defaults are
# the manual's.
CONF_SETPOINT_TEMPERATURE_AT_MIN = "setpoint_temperature_at_min"
CONF_SETPOINT_TEMPERATURE_AT_MAX = "setpoint_temperature_at_max"
CONF_SETPOINT_VOLTS_AT_MIN = "setpoint_volts_at_min"
CONF_SETPOINT_VOLTS_AT_MAX = "setpoint_volts_at_max"
CONF_SETPOINT_ON_VOLTS = "setpoint_on_volts"
SCALE_DEFAULTS = {
    CONF_SETPOINT_TEMPERATURE_AT_MIN: 70.0,
    CONF_SETPOINT_TEMPERATURE_AT_MAX: 180.0,
    CONF_SETPOINT_VOLTS_AT_MIN: 2.0,
    CONF_SETPOINT_VOLTS_AT_MAX: 10.0,
    CONF_SETPOINT_ON_VOLTS: 2.0,
}
