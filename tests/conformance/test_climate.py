"""Conformance tests for AqualinkClimate contract."""

from __future__ import annotations

from unittest.mock import PropertyMock, patch

import pytest
import respx
import respx.router

from iaqualink.device import AqualinkClimate
from iaqualink.enums import AqualinkHvacAction, AqualinkHvacMode
from iaqualink.exception import AqualinkInvalidParameterException

from .conftest import dotstar, resp_200
from .fixtures import ClimateFixture


def test_inheritance(climate_fixture: ClimateFixture) -> None:
    assert isinstance(climate_fixture.device_on, AqualinkClimate)


def test_property_is_on_true(climate_fixture: ClimateFixture) -> None:
    assert climate_fixture.device_on.is_on is True


def test_property_is_on_false(climate_fixture: ClimateFixture) -> None:
    assert climate_fixture.device_off.is_on is False


async def test_turn_on(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_off.turn_on()
    assert len(respx_mock.calls) > 0


async def test_turn_on_noop(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_on.turn_on()
    if climate_fixture.has_noop_guard:
        assert len(respx_mock.calls) == 0
    else:
        assert len(respx_mock.calls) > 0


async def test_turn_off(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_on.turn_off()
    assert len(respx_mock.calls) > 0


async def test_turn_off_noop(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_off.turn_off()
    if climate_fixture.has_noop_guard:
        assert len(respx_mock.calls) == 0
    else:
        assert len(respx_mock.calls) > 0


def test_property_temperature_unit(climate_fixture: ClimateFixture) -> None:
    assert climate_fixture.device_on.temperature_unit in ["C", "F"]


def test_property_min_temp(climate_fixture: ClimateFixture) -> None:
    assert isinstance(climate_fixture.device_on.min_temp, int)


def test_property_max_temp(climate_fixture: ClimateFixture) -> None:
    assert isinstance(climate_fixture.device_on.max_temp, int)


def test_property_min_temp_f(climate_fixture: ClimateFixture) -> None:
    if not climate_fixture.supports_fahrenheit:
        pytest.skip("Device doesn't support Fahrenheit")
    with patch.object(
        type(climate_fixture.device_on),
        "temperature_unit",
        new_callable=PropertyMock,
    ) as mock_unit:
        mock_unit.return_value = "F"
        assert isinstance(climate_fixture.device_on.min_temp, int)


def test_property_min_temp_c(climate_fixture: ClimateFixture) -> None:
    with patch.object(
        type(climate_fixture.device_on),
        "temperature_unit",
        new_callable=PropertyMock,
    ) as mock_unit:
        mock_unit.return_value = "C"
        assert isinstance(climate_fixture.device_on.min_temp, int)


def test_property_max_temp_f(climate_fixture: ClimateFixture) -> None:
    if not climate_fixture.supports_fahrenheit:
        pytest.skip("Device doesn't support Fahrenheit")
    with patch.object(
        type(climate_fixture.device_on),
        "temperature_unit",
        new_callable=PropertyMock,
    ) as mock_unit:
        mock_unit.return_value = "F"
        assert isinstance(climate_fixture.device_on.max_temp, int)


def test_property_max_temp_c(climate_fixture: ClimateFixture) -> None:
    with patch.object(
        type(climate_fixture.device_on),
        "temperature_unit",
        new_callable=PropertyMock,
    ) as mock_unit:
        mock_unit.return_value = "C"
        assert isinstance(climate_fixture.device_on.max_temp, int)


def test_property_current_temperature(
    climate_fixture: ClimateFixture,
) -> None:
    assert isinstance(climate_fixture.device_on.current_temperature, float)


def test_property_target_temperature(
    climate_fixture: ClimateFixture,
) -> None:
    assert isinstance(climate_fixture.device_on.target_temperature, float)


async def test_set_temperature_valid(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    min_t = climate_fixture.device_on.min_temp
    max_t = climate_fixture.device_on.max_temp
    valid_temp = (min_t + max_t) // 2
    await climate_fixture.device_on.set_temperature(valid_temp)
    assert len(respx_mock.calls) > 0


async def test_set_temperature_invalid_above_max(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    max_t = climate_fixture.device_on.max_temp
    with pytest.raises(AqualinkInvalidParameterException):
        await climate_fixture.device_on.set_temperature(max_t + 100)
    assert len(respx_mock.calls) == 0


async def test_set_temperature_invalid_below_min(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    min_t = climate_fixture.device_on.min_temp
    with pytest.raises(AqualinkInvalidParameterException):
        await climate_fixture.device_on.set_temperature(min_t - 100)
    assert len(respx_mock.calls) == 0


def test_from_data(climate_fixture: ClimateFixture) -> None:
    if climate_fixture.expected_class is not None:
        assert isinstance(
            climate_fixture.device_on, climate_fixture.expected_class
        )


def test_property_target_temperature_step(
    climate_fixture: ClimateFixture,
) -> None:
    assert climate_fixture.device_on.target_temperature_step > 0


def test_hvac_modes_include_off_and_heat(
    climate_fixture: ClimateFixture,
) -> None:
    modes = climate_fixture.device_on.hvac_modes
    assert AqualinkHvacMode.OFF in modes
    assert AqualinkHvacMode.HEAT in modes


def test_hvac_mode_off_when_off(climate_fixture: ClimateFixture) -> None:
    assert climate_fixture.device_off.hvac_mode is AqualinkHvacMode.OFF


def test_hvac_mode_not_off_when_on(climate_fixture: ClimateFixture) -> None:
    device = climate_fixture.device_on
    assert device.hvac_mode is not AqualinkHvacMode.OFF
    assert device.hvac_mode in device.hvac_modes


def test_hvac_action_type(climate_fixture: ClimateFixture) -> None:
    for device in (climate_fixture.device_on, climate_fixture.device_off):
        action = device.hvac_action
        assert action is None or isinstance(action, AqualinkHvacAction)


def test_hvac_action_off_when_off(climate_fixture: ClimateFixture) -> None:
    assert climate_fixture.device_off.hvac_action in (
        None,
        AqualinkHvacAction.OFF,
    )


async def test_set_hvac_mode_heat(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_off.set_hvac_mode(AqualinkHvacMode.HEAT)
    assert len(respx_mock.calls) > 0


async def test_set_hvac_mode_off(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_on.set_hvac_mode("off")
    assert len(respx_mock.calls) > 0


async def test_set_hvac_mode_off_noop(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    await climate_fixture.device_off.set_hvac_mode(AqualinkHvacMode.OFF)
    if climate_fixture.has_noop_guard:
        assert len(respx_mock.calls) == 0


@pytest.mark.parametrize("mode", ["dry", "bogus"])
async def test_set_hvac_mode_invalid(
    climate_fixture: ClimateFixture,
    respx_mock: respx.router.MockRouter,
    mode: str,
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    with pytest.raises(AqualinkInvalidParameterException):
        await climate_fixture.device_on.set_hvac_mode(mode)
    assert len(respx_mock.calls) == 0


async def test_set_hvac_mode_unsupported(
    climate_fixture: ClimateFixture, respx_mock: respx.router.MockRouter
) -> None:
    respx_mock.route(dotstar).mock(resp_200)
    device = climate_fixture.device_on
    unsupported = [m for m in AqualinkHvacMode if m not in device.hvac_modes]
    if not unsupported:
        pytest.skip("Device supports every hvac mode")
    with pytest.raises(AqualinkInvalidParameterException):
        await device.set_hvac_mode(unsupported[0])
    assert len(respx_mock.calls) == 0
