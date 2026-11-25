"""IaquaClimate hvac mode/action mapping, incl. the chill-capable heat pump."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, call

import pytest

from iaqualink.enums import AqualinkHvacAction, AqualinkHvacMode
from iaqualink.exception import AqualinkInvalidParameterException
from iaqualink.systems.iaqua.device import (
    IaquaClimate,
    IaquaHeater,
    IaquaHeatPump,
    IaquaHeatPumpMode,
    IaquaSensor,
    IaquaSetPoint,
)
from iaqualink.systems.iaqua.enums import IaquaTemperatureUnit
from iaqualink.systems.iaqua.system import IaquaSystem

from .factories import make_system

OFF = AqualinkHvacMode.OFF
HEAT = AqualinkHvacMode.HEAT
COOL = AqualinkHvacMode.COOL


def _make(
    prefix: str = "pool",
    *,
    heater: str = "0",
    heatpump: str | None = None,
    heatpump_mode: str = "heat",
    chill_set_point: str | None = "90",
) -> tuple[IaquaSystem, IaquaClimate, MagicMock]:
    """Build a thermostat; heatpump=None means no chill-capable heat pump.

    Returns (system, sut, calls) where `calls` records system writes in order.
    """
    system = make_system()
    system.temp_unit = IaquaTemperatureUnit.FAHRENHEIT
    devices = system.devices
    devices[f"{prefix}_set_point"] = IaquaSetPoint(
        system, {"name": f"{prefix}_set_point", "state": "86"}
    )
    devices[f"{prefix}_heater"] = IaquaHeater(
        system, {"name": f"{prefix}_heater", "state": heater}
    )
    devices[f"{prefix}_temp"] = IaquaSensor(
        system, {"name": f"{prefix}_temp", "state": "80"}
    )
    if heatpump is not None:
        devices["heatpump"] = IaquaHeatPump(
            system, {"name": "heatpump", "state": heatpump}
        )
        devices["heatpump_mode"] = IaquaHeatPumpMode(
            system, {"name": "heatpump_mode", "state": heatpump_mode}
        )
        if chill_set_point is not None:
            devices["pool_chill_set_point"] = IaquaSetPoint(
                system,
                {"name": "pool_chill_set_point", "state": chill_set_point},
            )
    sut = IaquaClimate(system, {"name": f"{prefix}_thermostat"})
    devices[sut.name] = sut

    calls = MagicMock()
    for method in (
        "set_switch",
        "switch_hpm_mode",
        "enable_disable_hpm",
        "setpoint_hpm_temp",
        "set_temps",
    ):
        mock = AsyncMock()
        setattr(system, method, mock)
        calls.attach_mock(mock, method)
    return system, sut, calls


class TestHeaterOnly:
    @pytest.mark.parametrize(
        ("state", "mode", "action"),
        [
            ("0", OFF, AqualinkHvacAction.OFF),
            ("1", HEAT, AqualinkHvacAction.HEATING),
            # "3" = enabled, set point maintained, not firing.
            ("3", HEAT, AqualinkHvacAction.IDLE),
            ("-1", OFF, AqualinkHvacAction.OFF),
        ],
    )
    def test_mode_and_action(
        self,
        state: str,
        mode: AqualinkHvacMode,
        action: AqualinkHvacAction,
    ) -> None:
        _, sut, _ = _make(heater=state)
        assert sut.hvac_mode is mode
        assert sut.hvac_action is action
        assert sut.is_on is (mode is not OFF)

    def test_modes_without_heatpump(self) -> None:
        _, sut, _ = _make()
        assert sut.hvac_modes == [OFF, HEAT]

    def test_spa_never_offers_cool(self) -> None:
        _, sut, _ = _make("spa", heatpump="off", heatpump_mode="heat")
        assert COOL not in sut.hvac_modes

    def test_no_cool_without_chill_set_point(self) -> None:
        _, sut, _ = _make(
            heatpump="off", heatpump_mode="heat", chill_set_point=None
        )
        assert COOL not in sut.hvac_modes

    async def test_set_heat_toggles_heater(self) -> None:
        _, sut, calls = _make()
        await sut.set_hvac_mode(HEAT)
        assert calls.mock_calls == [call.set_switch("set_pool_heater")]

    async def test_set_off_toggles_heater(self) -> None:
        _, sut, calls = _make(heater="3")
        await sut.set_hvac_mode(OFF)
        assert calls.mock_calls == [call.set_switch("set_pool_heater")]

    async def test_set_cool_rejected(self) -> None:
        _, sut, calls = _make()
        with pytest.raises(AqualinkInvalidParameterException):
            await sut.set_hvac_mode(COOL)
        assert calls.mock_calls == []


class TestChillHeatPump:
    def test_modes(self) -> None:
        _, sut, _ = _make(heatpump="off", heatpump_mode="heat")
        assert sut.hvac_modes == [OFF, HEAT, COOL]

    @pytest.mark.parametrize(
        ("heater", "hp", "hp_mode", "mode", "action"),
        [
            ("0", "off", "heat", OFF, AqualinkHvacAction.OFF),
            ("0", "off", "chill", OFF, AqualinkHvacAction.OFF),
            ("0", "on", "chill", COOL, AqualinkHvacAction.COOLING),
            ("0", "enabled", "chill", COOL, AqualinkHvacAction.IDLE),
            # Chilling wins over a relay heater left on.
            ("3", "enabled", "chill", COOL, AqualinkHvacAction.IDLE),
            ("0", "on", "heat", HEAT, AqualinkHvacAction.HEATING),
            ("0", "enabled", "heat", HEAT, AqualinkHvacAction.IDLE),
            ("1", "enabled", "heat", HEAT, AqualinkHvacAction.HEATING),
            ("3", "off", "chill", HEAT, AqualinkHvacAction.IDLE),
        ],
    )
    def test_mode_and_action(
        self,
        heater: str,
        hp: str,
        hp_mode: str,
        mode: AqualinkHvacMode,
        action: AqualinkHvacAction,
    ) -> None:
        _, sut, _ = _make(heater=heater, heatpump=hp, heatpump_mode=hp_mode)
        assert sut.hvac_mode is mode
        assert sut.hvac_action is action

    def test_target_temperature_follows_mode(self) -> None:
        _, sut, _ = _make(heatpump="enabled", heatpump_mode="chill")
        assert sut.target_temperature == 90.0
        _, sut, _ = _make(heatpump="enabled", heatpump_mode="heat")
        assert sut.target_temperature == 86.0

    async def test_set_temperature_in_cool_writes_chill_set_point(
        self,
    ) -> None:
        _, sut, calls = _make(heatpump="enabled", heatpump_mode="chill")
        await sut.set_temperature(92)
        assert calls.mock_calls == [
            call.setpoint_hpm_temp({"poolchillsetpointtemp": "92"})
        ]

    async def test_set_temperature_in_heat_writes_heat_set_point(
        self,
    ) -> None:
        _, sut, calls = _make(heater="3", heatpump="off", heatpump_mode="heat")
        await sut.set_temperature(84)
        assert calls.mock_calls == [
            call.setpoint_hpm_temp({"poolheatsetpointtemp": "84"})
        ]

    async def test_set_cool_from_off(self) -> None:
        _, sut, calls = _make(heatpump="off", heatpump_mode="heat")
        await sut.set_hvac_mode(COOL)
        # Heater already off, so no toggle.
        assert calls.mock_calls == [
            call.switch_hpm_mode("chill"),
            call.enable_disable_hpm(True),
        ]

    async def test_set_cool_from_heat_turns_heater_off(self) -> None:
        _, sut, calls = _make(
            heater="1", heatpump="enabled", heatpump_mode="heat"
        )
        await sut.set_hvac_mode(COOL)
        assert calls.mock_calls == [
            call.switch_hpm_mode("chill"),
            call.set_switch("set_pool_heater"),
        ]

    async def test_set_heat_from_cool(self) -> None:
        _, sut, calls = _make(heatpump="enabled", heatpump_mode="chill")
        await sut.set_hvac_mode(HEAT)
        assert calls.mock_calls == [
            call.switch_hpm_mode("heat"),
            call.set_switch("set_pool_heater"),
        ]

    async def test_set_off_disables_heater_and_heatpump(self) -> None:
        _, sut, calls = _make(
            heater="3", heatpump="enabled", heatpump_mode="chill"
        )
        await sut.set_hvac_mode(OFF)
        assert calls.mock_calls == [
            call.set_switch("set_pool_heater"),
            call.enable_disable_hpm(False),
        ]

    async def test_set_off_noop(self) -> None:
        _, sut, calls = _make(heatpump="off", heatpump_mode="chill")
        await sut.set_hvac_mode(OFF)
        assert calls.mock_calls == []
