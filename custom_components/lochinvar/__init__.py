"""The Lochinvar boiler integration."""

# Written by Claude, guided by Chris.

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from modbus_connection import ModbusTcpParams

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .bms_writer import BmsWriter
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
    SCALE_DEFAULTS,
)
from .coordinator import LochinvarConfigEntry, LochinvarCoordinator
from .lochinvar_modbus import LochinvarBoiler, SetpointScale, TemperatureUnit

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


def unique_id_for(host: str, port: int, unit_id: int) -> str:
    """Return the config entry unique ID for one boiler behind one gateway port."""
    return f"{host}:{port}:{unit_id}"


async def async_setup_entry(hass: HomeAssistant, entry: LochinvarConfigEntry) -> bool:
    """Set up a Lochinvar boiler from a config entry."""
    unit = async_get_unit(
        hass,
        entry,
        ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT]),
        entry.data[CONF_UNIT_ID],
    )
    device = LochinvarBoiler(unit, TemperatureUnit(entry.data[CONF_TEMPERATURE_UNIT]))
    coordinator = LochinvarCoordinator(hass, entry, device)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    outdoor_source = entry.options.get(CONF_OUTDOOR_TEMPERATURE_SOURCE)
    setpoint_source = entry.options.get(CONF_WATER_SETPOINT_SOURCE)
    heat_source = entry.options.get(CONF_HEAT_SOURCE)
    if outdoor_source or setpoint_source or heat_source:
        coordinator.bms_writer = BmsWriter(
            hass,
            coordinator,
            outdoor_source=outdoor_source or None,
            setpoint_source=setpoint_source or None,
            scale=setpoint_scale(entry.options) if setpoint_source else None,
            heat_source=heat_source or None,
        )
        coordinator.bms_writer.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def setpoint_scale(options: Mapping[str, Any]) -> SetpointScale:
    """Return the boiler's setpoint scale from the entry's options."""
    value = {key: options.get(key, default) for key, default in SCALE_DEFAULTS.items()}
    return SetpointScale(
        temperature_at_min=value[CONF_SETPOINT_TEMPERATURE_AT_MIN],
        temperature_at_max=value[CONF_SETPOINT_TEMPERATURE_AT_MAX],
        volts_at_min=value[CONF_SETPOINT_VOLTS_AT_MIN],
        volts_at_max=value[CONF_SETPOINT_VOLTS_AT_MAX],
        on_volts=value[CONF_SETPOINT_ON_VOLTS],
    )


async def _async_options_updated(
    hass: HomeAssistant, entry: LochinvarConfigEntry
) -> None:
    """Reload so new sources or a new scale take effect."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: LochinvarConfigEntry) -> bool:
    """Unload a config entry, handing every BMS command back first."""
    if (writer := entry.runtime_data.bms_writer) is not None:
        await writer.async_stop()
        entry.runtime_data.bms_writer = None
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
