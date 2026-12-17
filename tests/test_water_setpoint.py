"""Test the BMS writer commanding a water setpoint alongside the outdoor feed."""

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
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.lochinvar.const import (
    CONF_OUTDOOR_TEMPERATURE_SOURCE,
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
from homeassistant.data_entry_flow import FlowResultType

from . import MOCK_UNIQUE_ID, MOCK_USER_INPUT

OUTDOOR_SOURCE = "sensor.outdoor_best"
SETPOINT_SOURCE = "sensor.boiler_water_request"
COMMANDED = "binary_sensor.boiler_water_setpoint_commanded"
_F = {ATTR_UNIT_OF_MEASUREMENT: UnitOfTemperature.FAHRENHEIT}
OUTDOOR_BIT = 32
SETPOINT_BIT = 4


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return an entry feeding the outdoor temperature and a setpoint.

    The scale is the live boiler's: 70 F at 1.7 V, 180 F at 10 V, on at 2 V.
    """
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=MOCK_UNIQUE_ID,
        data=MOCK_USER_INPUT,
        options={
            CONF_OUTDOOR_TEMPERATURE_SOURCE: OUTDOOR_SOURCE,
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


async def test_setpoint_and_outdoor_go_out_together(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Both commands are written in the same pass, each with its bit."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(OUTDOOR_SOURCE, "41.0", _F)
    hass.states.async_set(SETPOINT_SOURCE, "100", _F)
    await _tick(hass, freezer)
    assert unit.holding[5] == 410
    assert unit.holding[2] == 40
    assert unit.holding[0] == OUTDOOR_BIT | SETPOINT_BIT

    await _tick(hass, freezer)
    assert hass.states.get(COMMANDED).state == STATE_ON


async def test_a_setpoint_alone_is_written(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """With no outdoor value, the setpoint still goes out on its own."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(SETPOINT_SOURCE, "115", _F)
    await _tick(hass, freezer)
    assert unit.holding[0] == SETPOINT_BIT
    assert unit.holding[2] == 51
    assert unit.holding[5] == 629


@pytest.mark.parametrize(
    "stop",
    [
        (STATE_UNAVAILABLE, _F),
        ("74", _F),  # under the lowest setpoint the boiler takes as a call
        ("181", _F),  # past the top of the scale
        ("100", {}),  # no unit
    ],
)
async def test_an_unusable_setpoint_hands_back_to_the_boiler(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
    stop: tuple[str, dict[str, str]],
) -> None:
    """The setpoint bit clears and 40003 is zeroed; the outdoor feed goes on."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(OUTDOOR_SOURCE, "41.0", _F)
    hass.states.async_set(SETPOINT_SOURCE, "100", _F)
    await _tick(hass, freezer)
    assert unit.holding[0] == OUTDOOR_BIT | SETPOINT_BIT

    hass.states.async_set(SETPOINT_SOURCE, *stop)
    await _tick(hass, freezer)
    assert unit.holding[0] == OUTDOOR_BIT
    assert unit.holding[2] == 0
    assert unit.holding[5] == 410


async def test_a_stale_setpoint_bit_is_cleared(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A command left by another writer is not kept alive by the outdoor feed."""
    unit = mock_connection.for_unit(1)
    unit.holding[0] = 1 | SETPOINT_BIT
    unit.holding[2] = 40
    await _tick(hass, freezer)  # the poll reads the stale bits
    hass.states.async_set(OUTDOOR_SOURCE, "41.0", _F)
    await _tick(hass, freezer)
    assert unit.holding[0] == OUTDOOR_BIT
    assert unit.holding[2] == 0


async def test_nothing_is_written_with_no_values(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Sources with no value never touch the boiler."""
    unit = mock_connection.for_unit(1)
    writes: list[int] = []
    unit.on_write(lambda event: writes.append(event.function_code))
    await _tick(hass, freezer)
    await _tick(hass, freezer)
    assert writes == []
    assert hass.states.get(COMMANDED).state == STATE_OFF


async def test_unload_hands_everything_back(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unloading clears both bits and zeroes the setpoint."""
    unit = mock_connection.for_unit(1)
    hass.states.async_set(OUTDOOR_SOURCE, "41.0", _F)
    hass.states.async_set(SETPOINT_SOURCE, "100", _F)
    await _tick(hass, freezer)

    await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()
    assert init_integration.state is ConfigEntryState.NOT_LOADED
    assert unit.holding[0] == 0
    assert unit.holding[2] == 0


async def test_diagnostics_show_the_setpoint(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Diagnostics name both sources, the values written and the scale."""
    hass.states.async_set(SETPOINT_SOURCE, "100", _F)
    await _tick(hass, freezer)
    result = await get_diagnostics_for_config_entry(hass, hass_client, init_integration)
    assert result["bms_writer"] == {
        "outdoor_source": OUTDOOR_SOURCE,
        "outdoor_value": None,
        "setpoint_source": SETPOINT_SOURCE,
        "setpoint_value": 100.0,
        "heat_source": None,
        "heat_value": None,
        "scale": {
            "temperature_at_min": 70.0,
            "temperature_at_max": 180.0,
            "volts_at_min": 1.7,
            "volts_at_max": 10.0,
            "on_volts": 2.0,
        },
    }


async def test_options_flow_refuses_a_backwards_scale(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A scale whose top is below its bottom is refused, and nothing changes."""
    result = await hass.config_entries.options.async_init(init_integration.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "setpoint_temperature_at_min": 180,
            "setpoint_temperature_at_max": 70,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_scale"}

    with patch(
        "custom_components.lochinvar.async_get_unit",
        side_effect=lambda hass, entry, params, unit_id: mock_connection.for_unit(
            unit_id
        ),
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_WATER_SETPOINT_SOURCE: SETPOINT_SOURCE,
                CONF_SETPOINT_VOLTS_AT_MIN: 1.7,
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert init_integration.options[CONF_WATER_SETPOINT_SOURCE] == SETPOINT_SOURCE
    assert init_integration.options["setpoint_temperature_at_max"] == 180
