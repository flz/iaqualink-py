from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from iaqualink.enums import AqualinkHvacMode
from iaqualink.exception import (
    AqualinkInvalidParameterException,
    AqualinkOperationNotSupportedException,
)
from iaqualink.systems.tcx.device import (
    TcxAuxFreezeProtectSwitch,
    TcxAuxLight,
    TcxAuxSwitch,
    TcxChlorinatorBoost,
    TcxClimate,
    TcxDevice,
    TcxFeatureCircuit,
    TcxFilterPump,
    TcxFreezeSetPoint,
    TcxGenericSensor,
    TcxHeaterEnableSwitch,
    TcxHeaterStatusSensor,
    TcxJvaSwitch,
    TcxSolarSensor,
    TcxSolarSetPoint,
    TcxVariableSpeedPump,
    TcxVspFreezeProtectSpeed,
    TcxVspMaxSpeed,
    TcxVspMinSpeed,
    TcxVspPrimingDuration,
    TcxVspPrimingSpeed,
    TcxWaterSensor,
    TcxWaterSetPoint,
    TcxZigbeeSwitch,
)

from .factories import make_system

VSP_DATA: dict[str, Any] = {
    "name": "ecm0",
    "cmdSpd": 2700,
    "minSpd": 1000,
    "maxSpd": 3450,
    "st": 1,
    "spdList": [
        {"name": "Low", "speed": 1000},
        {"name": "Med", "speed": 2000},
        {"name": "High", "speed": 3450},
    ],
}


class TestTcxVariableSpeedPumpOnOff:
    def test_is_on_true(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "st": 1}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "st": 0}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.is_on is False

    async def test_turn_on_not_supported(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        with pytest.raises(AqualinkOperationNotSupportedException):
            await sut.turn_on()

    async def test_turn_off_not_supported(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        with pytest.raises(AqualinkOperationNotSupportedException):
            await sut.turn_off()


class TestTcxVariableSpeedPumpPresets:
    def test_supports_presets_true(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        assert sut.supports_presets is True

    def test_supports_presets_false_when_empty(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "spdList": []}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.supports_presets is False

    def test_preset_modes(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        assert sut.preset_modes == ["Low", "Med", "High"]

    def test_preset_mode_matches_cmd_spd(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "cmdSpd": 2000}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.preset_mode == "Med"

    def test_preset_mode_none_when_no_match(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "cmdSpd": 2700}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.preset_mode is None

    def test_preset_mode_none_when_cmd_spd_missing(self) -> None:
        data = {k: v for k, v in VSP_DATA.items() if k != "cmdSpd"}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.preset_mode is None

    async def test_set_preset_mode_sends_speed(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        with patch.object(
            sut.system, "set_vsp_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_preset_mode("High")
        mock_set.assert_awaited_once_with(3450)


class TestTcxVariableSpeedPumpPercentage:
    @pytest.mark.parametrize(
        "cmd_spd,min_spd,max_spd,expected",
        [
            (2700, 1000, 3450, 69),
            (1000, 1000, 3450, 0),
            (3450, 1000, 3450, 100),
        ],
        ids=["mid-range", "at-min", "at-max"],
    )
    def test_percentage(
        self, cmd_spd: int, min_spd: int, max_spd: int, expected: int
    ) -> None:
        data: dict[str, Any] = {
            **VSP_DATA,
            "cmdSpd": cmd_spd,
            "minSpd": min_spd,
            "maxSpd": max_spd,
        }
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.percentage == expected

    def test_percentage_none_when_cmd_spd_missing(self) -> None:
        data = {k: v for k, v in VSP_DATA.items() if k != "cmdSpd"}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.percentage is None

    def test_percentage_none_when_min_equals_max(self) -> None:
        data: dict[str, Any] = {**VSP_DATA, "minSpd": 1000, "maxSpd": 1000}
        sut = TcxVariableSpeedPump(make_system(), data)
        assert sut.percentage is None

    async def test_set_percentage_sends_mapped_speed(self) -> None:
        sut = TcxVariableSpeedPump(make_system(), {**VSP_DATA})
        with patch.object(
            sut.system, "set_vsp_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_percentage(50)
        mock_set.assert_awaited_once_with(2225)


ECM0_WRITABLE_DATA: dict[str, Any] = {
    "name": "ecm0_minSpd",
    "minSpd": 1000,
    "maxSpd": 3450,
    "prmSpd": 3200,
    "frzSpd": 1200,
    "prmDur": 180,
}


class TestTcxVspMinSpeed:
    def test_label(self) -> None:
        sut = TcxVspMinSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.label == "VSP Minimum Speed"

    def test_current_value(self) -> None:
        sut = TcxVspMinSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.current_value == 1000

    def test_bounds_use_absolute_min_and_dynamic_max(self) -> None:
        sut = TcxVspMinSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.min_value == 600
        assert sut.max_value == 3450
        assert sut.step == 25
        assert sut.unit_of_measurement == "rpm"

    def test_max_value_falls_back_when_max_spd_absent(self) -> None:
        data: dict[str, Any] = {"name": "ecm0_minSpd", "minSpd": 1000}
        sut = TcxVspMinSpeed(make_system(), data)
        assert sut.max_value == 3450

    async def test_set_value_sends_command(self) -> None:
        sut = TcxVspMinSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        with patch.object(
            sut.system, "set_vsp_min_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(1050)
        mock_set.assert_awaited_once_with(1050)


class TestTcxVspMaxSpeed:
    def test_label(self) -> None:
        sut = TcxVspMaxSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.label == "VSP Maximum Speed"

    def test_current_value(self) -> None:
        sut = TcxVspMaxSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.current_value == 3450

    def test_bounds_use_dynamic_min_and_absolute_max(self) -> None:
        sut = TcxVspMaxSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.min_value == 1000
        assert sut.max_value == 3450
        assert sut.step == 25
        assert sut.unit_of_measurement == "rpm"

    def test_min_value_falls_back_when_min_spd_absent(self) -> None:
        data: dict[str, Any] = {"name": "ecm0_maxSpd", "maxSpd": 3450}
        sut = TcxVspMaxSpeed(make_system(), data)
        assert sut.min_value == 600

    async def test_set_value_sends_command(self) -> None:
        sut = TcxVspMaxSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        with patch.object(
            sut.system, "set_vsp_max_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(3400)
        mock_set.assert_awaited_once_with(3400)


class TestTcxVspPrimingSpeed:
    def test_label(self) -> None:
        sut = TcxVspPrimingSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.label == "VSP Priming Speed"

    def test_current_value(self) -> None:
        sut = TcxVspPrimingSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.current_value == 3200

    def test_bounds_are_dynamic(self) -> None:
        sut = TcxVspPrimingSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.min_value == 1000
        assert sut.max_value == 3450
        assert sut.step == 25

    async def test_set_value_sends_command(self) -> None:
        sut = TcxVspPrimingSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        with patch.object(
            sut.system, "set_vsp_priming_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(3225)
        mock_set.assert_awaited_once_with(3225)


class TestTcxVspFreezeProtectSpeed:
    def test_label(self) -> None:
        sut = TcxVspFreezeProtectSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.label == "VSP Freeze Protect Speed"

    def test_current_value(self) -> None:
        sut = TcxVspFreezeProtectSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.current_value == 1200

    def test_bounds_are_dynamic(self) -> None:
        sut = TcxVspFreezeProtectSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.min_value == 1000
        assert sut.max_value == 3450
        assert sut.step == 25

    async def test_set_value_sends_command(self) -> None:
        sut = TcxVspFreezeProtectSpeed(make_system(), {**ECM0_WRITABLE_DATA})
        with patch.object(
            sut.system, "set_vsp_freeze_protect_speed", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(1225)
        mock_set.assert_awaited_once_with(1225)


class TestTcxVspPrimingDuration:
    def test_label(self) -> None:
        sut = TcxVspPrimingDuration(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.label == "VSP Priming Duration"

    def test_current_value(self) -> None:
        sut = TcxVspPrimingDuration(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.current_value == 180

    def test_bounds(self) -> None:
        sut = TcxVspPrimingDuration(make_system(), {**ECM0_WRITABLE_DATA})
        assert sut.min_value == 0
        assert sut.max_value == 300
        assert sut.step == 60
        assert sut.unit_of_measurement == "s"

    async def test_set_value_sends_command(self) -> None:
        sut = TcxVspPrimingDuration(make_system(), {**ECM0_WRITABLE_DATA})
        with patch.object(
            sut.system, "set_vsp_priming_duration", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(60)
        mock_set.assert_awaited_once_with(60)


class TestTcxFromDataDispatchVspFields:
    @pytest.mark.parametrize(
        "name,expected_class",
        [
            ("ecm0_minSpd", TcxVspMinSpeed),
            ("ecm0_maxSpd", TcxVspMaxSpeed),
            ("ecm0_prmSpd", TcxVspPrimingSpeed),
            ("ecm0_frzSpd", TcxVspFreezeProtectSpeed),
            ("ecm0_prmDur", TcxVspPrimingDuration),
        ],
    )
    def test_dispatches_to_expected_class(
        self, name: str, expected_class: type
    ) -> None:
        data: dict[str, Any] = {**ECM0_WRITABLE_DATA, "name": name}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, expected_class)


class TestTcxFilterPumpLabel:
    def test_label_uses_fr(self) -> None:
        sut = TcxFilterPump(make_system(), {"name": "filt0", "fr": "Pump A"})
        assert sut.label == "Pump A"

    def test_label_falls_back(self) -> None:
        sut = TcxFilterPump(make_system(), {"name": "filt0"})
        assert sut.label == "Filter Pump"


class TestTcxAuxSwitchLabel:
    def test_label_uses_fr(self) -> None:
        sut = TcxAuxSwitch(make_system(), {"name": "aux0", "fr": "Waterfall"})
        assert sut.label == "Waterfall"

    def test_label_falls_back_to_name(self) -> None:
        sut = TcxAuxSwitch(make_system(), {"name": "aux0"})
        assert sut.label == "AUX0"


class TestTcxAuxSwitchModel:
    def test_model_translates_ty(self) -> None:
        data: dict[str, Any] = {"name": "aux0", "ty": 4}
        sut = TcxAuxSwitch(make_system(), data)
        assert sut.model == "Relay"

    def test_model_falls_back_without_ty(self) -> None:
        sut = TcxAuxSwitch(make_system(), {"name": "aux0"})
        assert sut.model == "AuxSwitch"

    def test_model_falls_back_on_unknown_ty(self) -> None:
        data: dict[str, Any] = {"name": "aux0", "ty": 99}
        sut = TcxAuxSwitch(make_system(), data)
        assert sut.model == "AuxSwitch"


class TestTcxWaterSensorStatus:
    def test_value_when_valid(self) -> None:
        # Wire value is tenths of a degree (live-confirmed) -> 82.0.
        data: dict[str, Any] = {"name": "water", "value": 820, "us": 1}
        sut = TcxWaterSensor(make_system(), data)
        assert sut.value == "82.0"

    def test_value_empty_when_not_valid(self) -> None:
        data: dict[str, Any] = {"name": "water", "value": 820, "us": 2}
        sut = TcxWaterSensor(make_system(), data)
        assert sut.value == ""


class TestTcxSolarSensorStatus:
    def test_value_when_present(self) -> None:
        # Wire value is tenths of a degree (live-confirmed) -> 105.0.
        data: dict[str, Any] = {"name": "solar", "value": 1050, "us": 1}
        sut = TcxSolarSensor(make_system(), data)
        assert sut.value == "105.0"

    def test_value_empty_when_not_present(self) -> None:
        data: dict[str, Any] = {"name": "solar", "value": 1050, "us": 4}
        sut = TcxSolarSensor(make_system(), data)
        assert sut.value == ""


class TestTcxSpeedFieldsNotModeled:
    # Confirmed via user-supplied research into the reference app: none of
    # these fields are displayed or written by the app (manSpd/reqSpd/
    # filt0.sp), or quick-clean is confirmed unused by TCX firmware
    # (qcSpd) — intentionally not modeled, falls through to the generic
    # sensor rather than dispatching to a dedicated device class.
    @pytest.mark.parametrize(
        "name",
        ["filt0_manSpd", "ecm0_manSpd", "ecm0_qcSpd"],
    )
    def test_falls_through_to_generic_sensor(self, name: str) -> None:
        data: dict[str, Any] = {"name": name, "value": 1000}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxGenericSensor)


class TestTcxClimateLabel:
    def test_label_uses_body_name(self) -> None:
        sut = TcxClimate(make_system(), {"name": "TspBdy0", "bodyName": "Pool"})
        assert sut.label == "Pool"

    def test_label_falls_back_when_no_body_name(self) -> None:
        sut = TcxClimate(make_system(), {"name": "TspBdy0"})
        assert sut.label == "Heater"

    def test_current_temperature_none_without_water_sensor(self) -> None:
        sut = TcxClimate(make_system(), {"name": "TspBdy0"})
        assert sut.current_temperature is None


class TestTcxClimateTemperatureScaling:
    # Wire temperature fields are tenths of a degree (live-confirmed against
    # real hardware — see _wire_temp_to_display in device.py).

    def test_target_temperature_scales_wire_value(self) -> None:
        data: dict[str, Any] = {"name": "TspBdy0", "waterTempSet": 283}
        sut = TcxClimate(make_system(), data)
        assert sut.target_temperature == 28.3

    def test_current_temperature_scales_via_water_sensor(self) -> None:
        system = make_system()
        water_data: dict[str, Any] = {"name": "water", "value": 283, "us": 1}
        system.devices["water"] = TcxWaterSensor(system, water_data)
        sut = TcxClimate(system, {"name": "TspBdy0"})
        assert sut.current_temperature == 28.3


class TestTcxClimateBounds:
    def test_bounds_default_to_fahrenheit(self) -> None:
        sut = TcxClimate(make_system(), {"name": "TspBdy0"})
        assert sut.min_temp == 60
        assert sut.max_temp == 104

    def test_bounds_switch_to_celsius(self) -> None:
        system = make_system()
        system.temp_unit = "C"
        sut = TcxClimate(system, {"name": "TspBdy0"})
        assert sut.min_temp == 16
        assert sut.max_temp == 40


WATER_SP_DATA: dict[str, Any] = {"name": "TspBdy0_water", "waterTempSet": 880}


class TestTcxWaterSetPoint:
    def test_label(self) -> None:
        sut = TcxWaterSetPoint(make_system(), {**WATER_SP_DATA})
        assert sut.label == "Water Heater Set Point"

    def test_current_value_scales_wire_value(self) -> None:
        sut = TcxWaterSetPoint(make_system(), {**WATER_SP_DATA})
        assert sut.current_value == 88.0

    def test_current_value_none_when_absent(self) -> None:
        sut = TcxWaterSetPoint(make_system(), {"name": "TspBdy0_water"})
        assert sut.current_value is None

    def test_bounds_and_unit_default_to_fahrenheit(self) -> None:
        sut = TcxWaterSetPoint(make_system(), {**WATER_SP_DATA})
        assert sut.min_value == 60
        assert sut.max_value == 104
        assert sut.unit_of_measurement == "°F"

    def test_bounds_and_unit_switch_to_celsius(self) -> None:
        system = make_system()
        system.temp_unit = "C"
        sut = TcxWaterSetPoint(system, {**WATER_SP_DATA})
        assert sut.min_value == 16
        assert sut.max_value == 40
        assert sut.unit_of_measurement == "°C"

    async def test_set_value_sends_scaled_wire_value(self) -> None:
        sut = TcxWaterSetPoint(make_system(), {**WATER_SP_DATA})
        with patch.object(
            sut.system, "set_water_temp_setpoint", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(90)
        mock_set.assert_awaited_once_with(900)


class TestTcxFromDataDispatchWaterSetPoint:
    def test_tspbdy0_water_dispatches_to_water_set_point(self) -> None:
        data: dict[str, Any] = {**WATER_SP_DATA}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxWaterSetPoint)


SOLAR_SP_DATA: dict[str, Any] = {"name": "TspBdy0_solar", "solarTempSet": 1000}


class TestTcxSolarSetPoint:
    def test_label(self) -> None:
        sut = TcxSolarSetPoint(make_system(), {**SOLAR_SP_DATA})
        assert sut.label == "Solar Heater Set Point"

    def test_current_value_scales_wire_value(self) -> None:
        sut = TcxSolarSetPoint(make_system(), {**SOLAR_SP_DATA})
        assert sut.current_value == 100.0

    def test_current_value_none_when_absent(self) -> None:
        sut = TcxSolarSetPoint(make_system(), {"name": "TspBdy0_solar"})
        assert sut.current_value is None

    def test_bounds_and_unit_default_to_fahrenheit(self) -> None:
        sut = TcxSolarSetPoint(make_system(), {**SOLAR_SP_DATA})
        assert sut.min_value == 60
        assert sut.max_value == 104
        assert sut.unit_of_measurement == "°F"

    def test_bounds_and_unit_switch_to_celsius(self) -> None:
        system = make_system()
        system.temp_unit = "C"
        sut = TcxSolarSetPoint(system, {**SOLAR_SP_DATA})
        assert sut.min_value == 16
        assert sut.max_value == 40
        assert sut.unit_of_measurement == "°C"

    async def test_set_value_sends_scaled_wire_value(self) -> None:
        sut = TcxSolarSetPoint(make_system(), {**SOLAR_SP_DATA})
        with patch.object(
            sut.system, "set_solar_temp_setpoint", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_value(90)
        mock_set.assert_awaited_once_with(900)


class TestTcxFromDataDispatchSolarSetPoint:
    def test_tspbdy0_solar_dispatches_to_solar_set_point(self) -> None:
        data: dict[str, Any] = {**SOLAR_SP_DATA}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxSolarSetPoint)


FREEZE_SP_DATA: dict[str, Any] = {"name": "freezeSP", "value": 340}


class TestTcxFreezeSetPoint:
    def test_label(self) -> None:
        sut = TcxFreezeSetPoint(make_system(), {**FREEZE_SP_DATA})
        assert sut.label == "Freeze Protection Set Point"

    def test_current_value_scales_wire_value(self) -> None:
        sut = TcxFreezeSetPoint(make_system(), {**FREEZE_SP_DATA})
        assert sut.current_value == 34.0

    def test_current_value_none_when_absent(self) -> None:
        sut = TcxFreezeSetPoint(make_system(), {"name": "freezeSP"})
        assert sut.current_value is None

    def test_bounds_and_unit_default_to_fahrenheit(self) -> None:
        sut = TcxFreezeSetPoint(make_system(), {**FREEZE_SP_DATA})
        assert sut.min_value == 34
        assert sut.max_value == 42
        assert sut.unit_of_measurement == "°F"

    def test_bounds_and_unit_switch_to_celsius(self) -> None:
        system = make_system()
        system.temp_unit = "C"
        data: dict[str, Any] = {"name": "freezeSP", "value": 33}
        sut = TcxFreezeSetPoint(system, data)
        assert sut.min_value == 1
        assert sut.max_value == 6
        assert sut.unit_of_measurement == "°C"

    async def test_set_value_sends_scaled_wire_value(self) -> None:
        sut = TcxFreezeSetPoint(make_system(), {**FREEZE_SP_DATA})
        with patch.object(
            sut.system, "set_freeze_set_point", new_callable=AsyncMock
        ) as mock_set:
            # set_value() takes a whole-degree float (AqualinkNumber
            # contract); the wire field is tenths of a degree.
            await sut.set_value(35)
        mock_set.assert_awaited_once_with(350)


class TestTcxFromDataDispatchFreezeSetPoint:
    def test_freeze_sp_dispatches_to_freeze_set_point(self) -> None:
        data: dict[str, Any] = {"name": "freezeSP", "value": 340}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxFreezeSetPoint)


class TestTcxFromDataDispatchTspBdy0:
    def test_wire_name_does_not_break_dispatch(self) -> None:
        """`TspBdy0.name` ("Pool") must not collide with the `TspBdy0` dispatch key."""
        system = make_system()
        data: dict[str, Any] = {
            "name": "TspBdy0",
            "bodyName": "Pool",
            "heatEnabled": True,
        }
        sut = TcxDevice.from_data(system, data)
        assert isinstance(sut, TcxClimate)
        assert sut.name == "TspBdy0"
        assert sut.label == "Pool"


class TestTcxFeatureCircuitLabel:
    def test_label_uses_fr(self) -> None:
        sut = TcxFeatureCircuit(
            make_system(), {"name": "fcr0", "fr": "Spa Jets"}
        )
        assert sut.label == "Spa Jets"

    def test_label_falls_back_to_index(self) -> None:
        sut = TcxFeatureCircuit(make_system(), {"name": "fcr2"})
        assert sut.label == "Feature Circuit 2"


class TestTcxZigbeeSwitchLabel:
    def test_label_uses_fr(self) -> None:
        sut = TcxZigbeeSwitch(
            make_system(), {"name": "auxz0", "fr": "Pool Light"}
        )
        assert sut.label == "Pool Light"

    def test_label_falls_back_to_name(self) -> None:
        sut = TcxZigbeeSwitch(make_system(), {"name": "auxz0"})
        assert sut.label == "ZigBee 0"


# ---------------------------------------------------------------------------
# Switch/climate on-off dispatch to WS command methods.
#
# These devices are excluded from the generic switch/climate conformance
# suites (tests/conformance/test_switch.py, test_climate.py) because those
# assert turn_on/turn_off make an HTTP request via respx — TCX writes now go
# over WS, which respx can't intercept. Covered directly here instead,
# mirroring the pattern already used for TcxVariableSpeedPump above.
# ---------------------------------------------------------------------------


FILTER_PUMP_ON: dict[str, Any] = {"name": "filt0", "st": 1}
FILTER_PUMP_OFF: dict[str, Any] = {"name": "filt0", "st": 0}
AUX_SWITCH_ON: dict[str, Any] = {"name": "aux0", "st": 1}
AUX_SWITCH_OFF: dict[str, Any] = {"name": "aux0", "st": 0}
JVA_SWITCH_ON: dict[str, Any] = {"name": "jva1", "st": 1}
JVA_SWITCH_OFF: dict[str, Any] = {"name": "jva1", "st": 0}
CHLORINATOR_BOOST_ON: dict[str, Any] = {"name": "swc0", "boost": 1}
CHLORINATOR_BOOST_OFF: dict[str, Any] = {"name": "swc0", "boost": 0}
FEATURE_CIRCUIT_ON: dict[str, Any] = {"name": "fcr0", "st": 1}
FEATURE_CIRCUIT_OFF: dict[str, Any] = {"name": "fcr0", "st": 0}
ZIGBEE_SWITCH_ON: dict[str, Any] = {"name": "auxz0", "st": 1}
ZIGBEE_SWITCH_OFF: dict[str, Any] = {"name": "auxz0", "st": 0}
CLIMATE_ON: dict[str, Any] = {"name": "TspBdy0", "heatEnabled": True}
CLIMATE_OFF: dict[str, Any] = {"name": "TspBdy0", "heatEnabled": False}
LVH1_ENABLE_ON: dict[str, Any] = {"name": "lvh1_enable", "app": "HEAT"}
LVH1_ENABLE_OFF: dict[str, Any] = {"name": "lvh1_enable", "app": "OFF"}
AUX_LIGHT_ON: dict[str, Any] = {"name": "aux1", "st": 1, "et": "JL"}
AUX_LIGHT_OFF: dict[str, Any] = {"name": "aux1", "st": 0, "et": "JL"}
AUX_FP_ON: dict[str, Any] = {"name": "aux0_fp", "fp": True}
AUX_FP_OFF: dict[str, Any] = {"name": "aux0_fp", "fp": False}


class TestTcxFilterPumpOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_OFF)
        with patch.object(
            sut.system, "set_filter_pump", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with(1)

    async def test_turn_on_noop_when_already_on(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_ON)
        with patch.object(
            sut.system, "set_filter_pump", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_not_called()

    async def test_turn_off_sends_command(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_ON)
        with patch.object(
            sut.system, "set_filter_pump", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with(0)

    async def test_turn_off_noop_when_already_off(self) -> None:
        sut = TcxFilterPump(make_system(), FILTER_PUMP_OFF)
        with patch.object(
            sut.system, "set_filter_pump", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_not_called()


class TestTcxAuxSwitchOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxAuxSwitch(make_system(), AUX_SWITCH_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxAuxSwitch(make_system(), AUX_SWITCH_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command_with_name(self) -> None:
        sut = TcxAuxSwitch(make_system(), AUX_SWITCH_OFF)
        with patch.object(
            sut.system, "set_aux", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with("aux0", 1)

    async def test_turn_off_sends_command_with_name(self) -> None:
        sut = TcxAuxSwitch(make_system(), AUX_SWITCH_ON)
        with patch.object(
            sut.system, "set_aux", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with("aux0", 0)


class TestTcxJvaSwitchOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxJvaSwitch(make_system(), JVA_SWITCH_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxJvaSwitch(make_system(), JVA_SWITCH_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command_with_name(self) -> None:
        sut = TcxJvaSwitch(make_system(), JVA_SWITCH_OFF)
        with patch.object(
            sut.system, "set_jva_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with("jva1", 1)

    async def test_turn_off_sends_command_with_name(self) -> None:
        sut = TcxJvaSwitch(make_system(), JVA_SWITCH_ON)
        with patch.object(
            sut.system, "set_jva_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with("jva1", 0)

    def test_from_data_dispatches_jva1_and_jva2(self) -> None:
        for name in ("jva1", "jva2"):
            data: dict[str, Any] = {"name": name, "st": 0}
            sut = TcxDevice.from_data(make_system(), data)
            assert isinstance(sut, TcxJvaSwitch)


class TestTcxChlorinatorBoostOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxChlorinatorBoost(make_system(), CHLORINATOR_BOOST_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxChlorinatorBoost(make_system(), CHLORINATOR_BOOST_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command(self) -> None:
        sut = TcxChlorinatorBoost(make_system(), CHLORINATOR_BOOST_OFF)
        with patch.object(
            sut.system, "set_swc_boost", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with(True)

    async def test_turn_off_sends_command(self) -> None:
        sut = TcxChlorinatorBoost(make_system(), CHLORINATOR_BOOST_ON)
        with patch.object(
            sut.system, "set_swc_boost", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with(False)


class TestTcxFeatureCircuitOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxFeatureCircuit(make_system(), FEATURE_CIRCUIT_ON)
        assert sut.is_on is True

    async def test_turn_on_sends_command_with_name(self) -> None:
        sut = TcxFeatureCircuit(make_system(), FEATURE_CIRCUIT_OFF)
        with patch.object(
            sut.system, "set_feature_circuit_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with("fcr0", 1)

    async def test_turn_off_sends_command_with_name(self) -> None:
        sut = TcxFeatureCircuit(make_system(), FEATURE_CIRCUIT_ON)
        with patch.object(
            sut.system, "set_feature_circuit_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with("fcr0", 0)


class TestTcxZigbeeSwitchOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxZigbeeSwitch(make_system(), ZIGBEE_SWITCH_ON)
        assert sut.is_on is True

    async def test_turn_on_sends_command_with_name(self) -> None:
        sut = TcxZigbeeSwitch(make_system(), ZIGBEE_SWITCH_OFF)
        with patch.object(
            sut.system, "set_zigbee_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with("auxz0", 1)

    async def test_turn_off_sends_command_with_name(self) -> None:
        sut = TcxZigbeeSwitch(make_system(), ZIGBEE_SWITCH_ON)
        with patch.object(
            sut.system, "set_zigbee_state", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with("auxz0", 0)


class TestTcxClimateOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxClimate(make_system(), CLIMATE_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxClimate(make_system(), CLIMATE_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command(self) -> None:
        sut = TcxClimate(make_system(), CLIMATE_OFF)
        with patch.object(
            sut.system, "set_heat_enabled", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with(True)

    async def test_turn_off_sends_command(self) -> None:
        sut = TcxClimate(make_system(), CLIMATE_ON)
        with patch.object(
            sut.system, "set_heat_enabled", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with(False)

    async def test_set_temperature_sends_command(self) -> None:
        data: dict[str, Any] = {
            "name": "TspBdy0",
            "heatEnabled": True,
            "waterTempSet": 800,
        }
        sut = TcxClimate(make_system(), data)
        with patch.object(
            sut.system, "set_water_temp_setpoint", new_callable=AsyncMock
        ) as mock_set:
            # set_temperature() takes a whole-degree int (AqualinkClimate
            # contract); the wire field is tenths of a degree.
            await sut.set_temperature(88)
        mock_set.assert_awaited_once_with(880)


class TestTcxHeaterStatusSensor:
    # lvh1.en is a ranged code (docs/reference/systems/tcx.md "lvh1"), not a
    # 1:1 wire code, so it's classified directly rather than via
    # AqualinkSensor.value_enum's exact-membership lookup.
    @pytest.mark.parametrize(
        "en,expected",
        [
            (0, "off"),
            (1, "standby"),
            (5, "standby"),
            (6, "heating"),
            (7, "off"),
            (99, "off"),
        ],
        ids=["0", "1", "5", "6", "7", "99"],
    )
    def test_value_buckets(self, en: int, expected: str) -> None:
        data: dict[str, Any] = {"name": "lvh1", "en": en}
        sut = TcxHeaterStatusSensor(make_system(), data)
        assert sut.value == expected

    def test_value_empty_when_en_missing(self) -> None:
        sut = TcxHeaterStatusSensor(make_system(), {"name": "lvh1"})
        assert sut.value == ""

    def test_label_ignores_fr(self) -> None:
        # fr is shared with TcxHeaterEnableSwitch's sibling object, so the
        # label is always hardcoded rather than falling back to it.
        sut = TcxHeaterStatusSensor(
            make_system(), {"name": "lvh1", "fr": "Pool Heater"}
        )
        assert sut.label == "Low Voltage Heater Status"

    def test_label_without_fr(self) -> None:
        sut = TcxHeaterStatusSensor(make_system(), {"name": "lvh1"})
        assert sut.label == "Low Voltage Heater Status"


class TestTcxHeaterEnableSwitchOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxHeaterEnableSwitch(make_system(), LVH1_ENABLE_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxHeaterEnableSwitch(make_system(), LVH1_ENABLE_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command(self) -> None:
        sut = TcxHeaterEnableSwitch(make_system(), LVH1_ENABLE_OFF)
        with patch.object(
            sut.system, "set_lvh_app_type", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with(True)

    async def test_turn_off_sends_command(self) -> None:
        sut = TcxHeaterEnableSwitch(make_system(), LVH1_ENABLE_ON)
        with patch.object(
            sut.system, "set_lvh_app_type", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with(False)


class TestTcxAuxLightOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_OFF)
        assert sut.is_on is False

    async def test_turn_on_sends_command_with_name(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_OFF)
        with patch.object(
            sut.system, "set_aux", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with("aux1", 1)

    async def test_turn_off_sends_command_with_name(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        with patch.object(
            sut.system, "set_aux", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with("aux1", 0)


class TestTcxAuxLightColor:
    def test_effect_list_empty_for_unmapped_light_type(self) -> None:
        # et can change to a non-color type (e.g. WL) after creation via a
        # later refresh/WS delta, since devices are never re-dispatched to
        # a different class in place.
        data: dict[str, Any] = {**AUX_LIGHT_ON, "et": "WL"}
        sut = TcxAuxLight(make_system(), data)
        assert sut.effect_list == []

    def test_effect_none_for_unmapped_light_type(self) -> None:
        data: dict[str, Any] = {**AUX_LIGHT_ON, "et": "WL", "currClr": 1}
        sut = TcxAuxLight(make_system(), data)
        assert sut.effect is None

    def test_effect_list_empty_for_unrecognized_light_type(self) -> None:
        # et can change to a value outside LightType entirely (e.g. a new
        # firmware-introduced type), not just a known non-color type.
        data: dict[str, Any] = {**AUX_LIGHT_ON, "et": "NOT_A_LIGHT_TYPE"}
        sut = TcxAuxLight(make_system(), data)
        assert sut.effect_list == []

    def test_current_color_index(self) -> None:
        data: dict[str, Any] = {**AUX_LIGHT_ON, "currClr": 3}
        sut = TcxAuxLight(make_system(), data)
        assert sut.current_color_index == 3

    def test_current_color_index_none_when_absent(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        assert sut.current_color_index is None

    def test_current_color_index_uses_lock_clr_when_locked(self) -> None:
        data: dict[str, Any] = {
            **AUX_LIGHT_ON,
            "statClr": 6,
            "currClr": 3,
            "lockClr": 7,
        }
        sut = TcxAuxLight(make_system(), data)
        assert sut.current_color_index == 7

    def test_current_color_index_uses_curr_clr_when_not_locked(self) -> None:
        data: dict[str, Any] = {
            **AUX_LIGHT_ON,
            "statClr": 4,
            "currClr": 3,
            "lockClr": 7,
        }
        sut = TcxAuxLight(make_system(), data)
        assert sut.current_color_index == 3

    async def test_set_color_index_sends_command_with_name(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        with patch.object(
            sut.system, "set_aux_light", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_color_index(5)
        mock_set.assert_awaited_once_with("aux1", 5)

    async def test_reset_color_sends_command_with_current_index(self) -> None:
        data: dict[str, Any] = {**AUX_LIGHT_ON, "currClr": 3}
        sut = TcxAuxLight(make_system(), data)
        with patch.object(
            sut.system, "reset_aux_light", new_callable=AsyncMock
        ) as mock_set:
            await sut.reset_color()
        mock_set.assert_awaited_once_with("aux1", 3)

    async def test_reset_color_sends_lock_clr_when_locked(self) -> None:
        data: dict[str, Any] = {
            **AUX_LIGHT_ON,
            "statClr": 6,
            "currClr": 3,
            "lockClr": 7,
        }
        sut = TcxAuxLight(make_system(), data)
        with patch.object(
            sut.system, "reset_aux_light", new_callable=AsyncMock
        ) as mock_set:
            await sut.reset_color()
        mock_set.assert_awaited_once_with("aux1", 7)

    async def test_reset_color_noop_when_current_index_unknown(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        with patch.object(
            sut.system, "reset_aux_light", new_callable=AsyncMock
        ) as mock_set:
            await sut.reset_color()
        mock_set.assert_not_awaited()


class TestTcxAuxLightEffect:
    def test_effect_list_returns_jl_colors(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        assert sut.effect_list == [
            "Alpine White",
            "Sky Blue",
            "Cobalt Blue",
            "Caribbean Blue",
            "Spring Green",
            "Emerald Green",
            "Emerald Rose",
            "Magenta",
            "Violet",
            "Slow Color Splash",
            "Fast Color Splash",
            "America the Beautiful",
            "Fat Tuesday",
            "Disco Tech",
        ]

    def test_supports_effect_true(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        assert sut.supports_effect is True

    def test_effect_returns_name_for_current_color_index(self) -> None:
        data: dict[str, Any] = {**AUX_LIGHT_ON, "currClr": 3}
        sut = TcxAuxLight(make_system(), data)
        assert sut.effect == "Cobalt Blue"

    def test_effect_none_when_current_color_index_absent(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        assert sut.effect is None

    async def test_set_effect_sends_command_with_one_based_index(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        with patch.object(
            sut.system, "set_aux_light", new_callable=AsyncMock
        ) as mock_set:
            await sut.set_effect("Cobalt Blue")
        mock_set.assert_awaited_once_with("aux1", 3)

    async def test_set_effect_invalid_name_raises(self) -> None:
        sut = TcxAuxLight(make_system(), AUX_LIGHT_ON)
        with pytest.raises(AqualinkInvalidParameterException):
            await sut.set_effect("Not A Real Color")


class TestTcxAuxFreezeProtectSwitchOnOff:
    def test_is_on_true(self) -> None:
        sut = TcxAuxFreezeProtectSwitch(make_system(), AUX_FP_ON)
        assert sut.is_on is True

    def test_is_on_false(self) -> None:
        sut = TcxAuxFreezeProtectSwitch(make_system(), AUX_FP_OFF)
        assert sut.is_on is False

    def test_label(self) -> None:
        sut = TcxAuxFreezeProtectSwitch(make_system(), AUX_FP_OFF)
        assert sut.label == "Freeze Protect"

    async def test_turn_on_sends_command(self) -> None:
        sut = TcxAuxFreezeProtectSwitch(make_system(), AUX_FP_OFF)
        with patch.object(
            sut.system, "set_aux_freeze_protect", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_on()
        mock_set.assert_awaited_once_with(True)

    async def test_turn_off_sends_command(self) -> None:
        sut = TcxAuxFreezeProtectSwitch(make_system(), AUX_FP_ON)
        with patch.object(
            sut.system, "set_aux_freeze_protect", new_callable=AsyncMock
        ) as mock_set:
            await sut.turn_off()
        mock_set.assert_awaited_once_with(False)


class TestTcxFromDataDispatchLight:
    def test_light_et_dispatches_to_aux_light(self) -> None:
        data: dict[str, Any] = {"name": "aux1", "st": 1, "et": "JL"}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxAuxLight)

    def test_white_light_et_dispatches_to_aux_switch(self) -> None:
        data: dict[str, Any] = {"name": "aux0", "st": 1, "et": "WL"}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxAuxSwitch)

    def test_no_et_dispatches_to_aux_switch(self) -> None:
        data: dict[str, Any] = {"name": "aux0", "st": 1}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxAuxSwitch)


class TestTcxFromDataDispatchFreezeProtect:
    def test_aux0_fp_dispatches_to_freeze_protect_switch(self) -> None:
        data: dict[str, Any] = {"name": "aux0_fp", "fp": True}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxAuxFreezeProtectSwitch)

    def test_aux1_fp_does_not_special_case_dispatch(self) -> None:
        # Freeze protect is aux0-only (setIsAux0FreezeProtect hardcodes the
        # target) — a hypothetical aux1_fp key isn't a recognized wire
        # device name, so it falls through to the generic sensor.
        data: dict[str, Any] = {"name": "aux1_fp", "fp": True}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxGenericSensor)


class TestTcxFromDataDispatchLvh1:
    def test_lvh1_dispatches_to_status_sensor(self) -> None:
        data: dict[str, Any] = {"name": "lvh1", "en": 0}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxHeaterStatusSensor)

    def test_lvh1_enable_dispatches_to_enable_switch(self) -> None:
        data: dict[str, Any] = {"name": "lvh1_enable", "app": "HEAT"}
        sut = TcxDevice.from_data(make_system(), data)
        assert isinstance(sut, TcxHeaterEnableSwitch)


class TestTcxClimateHvac:
    def test_mode_follows_heat_enabled(self) -> None:
        data: dict[str, Any] = {"name": "TspBdy0", "heatEnabled": True}
        sut = TcxClimate(make_system(), data)
        assert sut.hvac_mode is AqualinkHvacMode.HEAT
        data["heatEnabled"] = False
        assert sut.hvac_mode is AqualinkHvacMode.OFF

    def test_action_unreported(self) -> None:
        # lvh1 vs TspBdy0 linkage unconfirmed; see TcxClimate.
        data: dict[str, Any] = {"name": "TspBdy0", "heatEnabled": True}
        sut = TcxClimate(make_system(), data)
        assert sut.hvac_action is None
