"""Diagnostics for Lochinvar boilers."""

# Written by Claude, guided by Chris.

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from modbus_connection import ModbusError

from homeassistant.core import HomeAssistant

from .coordinator import LochinvarConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LochinvarConfigEntry
) -> dict[str, Any]:
    """Return the raw register tables and the latest poll's outcome.

    The board holds no serial number or other personal information, so nothing
    needs redacting from the registers. The gateway address is left out.
    """
    coordinator = entry.runtime_data
    device = coordinator.device
    try:
        registers: dict[str, Any] = await device.async_read_raw()
    except ModbusError as err:
        registers = {"error": str(err) or type(err).__name__}
    writer = coordinator.bms_writer
    return {
        "temperature_unit": device.temperature_unit.value,
        "bms_writer": None
        if writer is None
        else {
            "outdoor_source": writer.outdoor_source,
            "outdoor_value": writer.outdoor_value,
            "setpoint_source": writer.setpoint_source,
            "setpoint_value": writer.setpoint_value,
            "heat_source": writer.heat_source,
            "heat_value": writer.heat_value,
            "scale": None if writer.scale is None else asdict(writer.scale),
        },
        "updated": sorted(coordinator.data.updated),
        "failed": {k: str(v) for k, v in coordinator.data.failed.items()},
        "registers": registers,
    }
