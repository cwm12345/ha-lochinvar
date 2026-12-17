"""Test the BMS writer commanding the space-heat call."""

# Written by Claude, guided by Chris.

from datetime import timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection.mock import MockModbusConnection
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.lochinvar.const import (
    CONF_HEAT_SOURCE,
    CONF_SETPOINT_VOLTS_AT_MIN,
    CONF_WATER_SETPOINT_SOURCE,
    DEFAULT_NAME,
    DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant

from . import MOCK_UNIQUE_ID, MOCK_USER_INPUT

HEAT_SOURCE = "input_boolean.boiler_space_heat"
SETPOINT_SOURCE = "sensor.boiler_water_request"
COMMANDED = "binary_sensor.boiler_space_heat_commanded"
_F = {ATTR_UNIT_OF_MEASUREMENT: UnitOfTemperature.FAHRENHEIT}
ENABLE_BIT = 1
SETPOINT_BIT = 4


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return an entry commanding the space-heat call and a setpoint."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=MOCK_UNIQUE_ID,
        data=MOCK_USER_INPUT,
        options={
            CONF_HEAT_SOURCE: HEAT_SOURCE,
            CONF_WATER_SETPOINT_SOURCE: SETPOINT_SOURCE,
            CONF_SETPOINT_VOLTS_AT_MIN: 1.7,
        },
        title=DEFAULT_NAME,
        version=1,
    )


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int = 30
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_heat_off_and_on(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Off takes the call and turns it off; on with a setpoint turns it on."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(HEAT_SOURCE, STATE_OFF)
    await _tick(hass, freezer)
    assert unit.holding[1] & 1 == 0
    assert unit.holding[0] == ENABLE_BIT

    await _tick(hass, freezer)
    assert hass.states.get(COMMANDED).state == STATE_ON

    hass.states.async_set(HEAT_SOURCE, STATE_ON)
    hass.states.async_set(SETPOINT_SOURCE, "110", _F)
    await _tick(hass, freezer)
    assert unit.holding[1] & 1 == 1
    assert unit.holding[0] == ENABLE_BIT | SETPOINT_BIT


async def test_heat_off_zeroes_a_live_setpoint(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Off with a setpoint source still giving a value writes 0 %."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(SETPOINT_SOURCE, "110", _F)
    hass.states.async_set(HEAT_SOURCE, STATE_ON)
    await _tick(hass, freezer)
    assert unit.holding[2] > 0
    hass.states.async_set(HEAT_SOURCE, STATE_OFF)
    await _tick(hass, freezer)
    assert unit.holding[2] == 0
    assert unit.holding[1] & 1 == 0
    assert unit.holding[0] == ENABLE_BIT | SETPOINT_BIT


async def test_unavailable_hands_the_call_back(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An unavailable source clears bit 0 in the next pass."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(HEAT_SOURCE, STATE_OFF)
    await _tick(hass, freezer)
    assert unit.holding[0] == ENABLE_BIT
    hass.states.async_set(HEAT_SOURCE, STATE_UNAVAILABLE)
    await _tick(hass, freezer)
    assert unit.holding[0] == 0


async def test_first_write_happens_at_setup(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A source already set is written at setup, not one interval later."""
    hass.states.async_set(HEAT_SOURCE, STATE_OFF)
    mock_config_entry.add_to_hass(hass)
    with patch(
        "custom_components.lochinvar.async_get_unit",
        side_effect=lambda hass, entry, params, unit_id: mock_connection.for_unit(
            unit_id
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_connection.for_unit(1).holding[0] == ENABLE_BIT


async def test_unload_hands_the_call_back(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unloading clears bit 0 so the wired thermostat has the call again."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(HEAT_SOURCE, STATE_OFF)
    await _tick(hass, freezer)
    assert unit.holding[0] == ENABLE_BIT
    await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert unit.holding[0] == 0
