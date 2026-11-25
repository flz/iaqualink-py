from __future__ import annotations

from typing import Any, cast

import pytest

from iaqualink.client import AqualinkClient
from iaqualink.enums import AqualinkHvacAction, AqualinkHvacMode
from iaqualink.systems.hpm.device import (
    HpmAirTemperature,
    HpmAttributeSensor,
    HpmCoolingPriority,
    HpmDevice,
    HpmHeatPump,
    HpmMode,
    HpmOperatingState,
    HpmOperatingStatusSensor,
    HpmPerformanceMode,
    HpmStandbyReason,
    HpmStandbyReasonSensor,
    HpmWaterFlow,
    HpmWaterTemperature,
)
from iaqualink.systems.hpm.system import HpmSystem


def _make_system() -> HpmSystem:
    client = AqualinkClient("foo", "bar")
    data: dict[str, Any] = {"serial_number": "JX00000000", "device_type": "hpm"}
    return HpmSystem(client, data=data)


def _data(**kwargs: Any) -> dict[str, Any]:
    # Keeps ty from inferring a narrow structural type for an inline
    # mixed-value literal, which then doesn't satisfy DeviceData.
    return dict(kwargs)


class TestHpmDeviceDispatch:
    def test_heatpump(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(
            system, _data(name="heatpump", state=1, tsp=28)
        )
        assert isinstance(dev, HpmHeatPump)

    def test_mode(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="mode", st=0))
        assert isinstance(dev, HpmMode)

    def test_cooling_priority(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="cooling_priority", cl=0))
        assert isinstance(dev, HpmCoolingPriority)

    def test_status(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="status", status=1))
        assert isinstance(dev, HpmOperatingStatusSensor)

    def test_reason(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="reason", reason=0))
        assert isinstance(dev, HpmStandbyReasonSensor)

    def test_water_temp(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(
            system,
            _data(
                name="water_temp", type="water", state="connected", value=30.4
            ),
        )
        assert isinstance(dev, HpmWaterTemperature)

    def test_air_temp(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(
            system,
            _data(name="air_temp", type="air", state="connected", value=28.6),
        )
        assert isinstance(dev, HpmAirTemperature)

    def test_water_flow(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="water_flow", wf=1))
        assert isinstance(dev, HpmWaterFlow)

    def test_unrecognized_falls_back_to_attribute_sensor(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(
            system, _data(name="some_future_field", state=42)
        )
        assert isinstance(dev, HpmAttributeSensor)

    def test_manufacturer_and_model(self) -> None:
        system = _make_system()
        dev = HpmDevice.from_data(system, _data(name="status", status=1))
        assert dev.manufacturer == "Fluidra"
        assert dev.model == "Heat Pump Module"


class TestHpmProbeSensor:
    def test_value_when_connected(self) -> None:
        system = _make_system()
        dev = cast(
            HpmWaterTemperature,
            HpmDevice.from_data(
                system,
                _data(
                    name="water_temp",
                    type="water",
                    state="connected",
                    value=30.4,
                ),
            ),
        )
        assert dev.value == 30.4

    def test_value_none_when_disconnected(self) -> None:
        system = _make_system()
        dev = cast(
            HpmWaterTemperature,
            HpmDevice.from_data(
                system,
                _data(
                    name="water_temp",
                    type="water",
                    state="disconnected",
                    value=30.4,
                ),
            ),
        )
        assert dev.value is None


class TestHpmOperatingStatusSensor:
    def test_value_enum_translation(self) -> None:
        system = _make_system()
        dev = cast(
            HpmOperatingStatusSensor,
            HpmDevice.from_data(system, _data(name="status", status=2)),
        )
        assert dev.value == 2
        assert dev.value_translated == HpmOperatingState.HEATING.name

    def test_value_none_when_absent(self) -> None:
        system = _make_system()
        dev = cast(
            HpmOperatingStatusSensor,
            HpmDevice.from_data(system, _data(name="status")),
        )
        assert dev.value is None


class TestHpmStandbyReasonSensor:
    def test_value_enum_translation(self) -> None:
        system = _make_system()
        dev = cast(
            HpmStandbyReasonSensor,
            HpmDevice.from_data(system, _data(name="reason", reason=1)),
        )
        assert dev.value == 1
        assert dev.value_translated == HpmStandbyReason.NO_FLOW.name


class TestHpmMode:
    def test_current_option(self) -> None:
        system = _make_system()
        dev = cast(
            HpmMode, HpmDevice.from_data(system, _data(name="mode", st=2))
        )
        assert dev.current_option == HpmPerformanceMode.SMART.name.lower()

    def test_options(self) -> None:
        system = _make_system()
        dev = cast(
            HpmMode, HpmDevice.from_data(system, _data(name="mode", st=0))
        )
        assert dev.options == ["boost", "silent", "smart"]

    async def test_select_option_sends_correct_value(self) -> None:
        system = _make_system()
        dev = cast(
            HpmMode, HpmDevice.from_data(system, _data(name="mode", st=0))
        )
        sent: list[int] = []

        async def fake_set_mode(mode: int) -> None:
            sent.append(mode)

        system.set_mode = fake_set_mode  # type: ignore[method-assign]  # ty: ignore
        await dev.select_option("silent")
        assert sent == [HpmPerformanceMode.SILENT.value]


class TestHpmHeatPump:
    def test_current_temperature_reads_water_sensor(self) -> None:
        system = _make_system()
        water = HpmDevice.from_data(
            system,
            _data(
                name="water_temp", type="water", state="connected", value=30.4
            ),
        )
        heatpump = cast(
            HpmHeatPump,
            HpmDevice.from_data(
                system, _data(name="heatpump", state=1, tsp=28)
            ),
        )
        system.devices = {"water_temp": water}
        assert heatpump.current_temperature == 30.4

    def test_current_temperature_none_without_sensor(self) -> None:
        system = _make_system()
        heatpump = cast(
            HpmHeatPump,
            HpmDevice.from_data(
                system, _data(name="heatpump", state=1, tsp=28)
            ),
        )
        system.devices = {}
        assert heatpump.current_temperature is None


def _heatpump(
    *, state: int, cl: int | None = None, status: int | None = None
) -> tuple[HpmSystem, HpmHeatPump, list[tuple]]:
    """Heat pump plus its `cooling_priority`/`status` siblings, if given."""
    system = _make_system()
    dev = cast(
        HpmHeatPump,
        HpmDevice.from_data(
            system, _data(name="heatpump", state=state, tsp=28)
        ),
    )
    system.devices = {"heatpump": dev}
    if cl is not None:
        system.devices["cooling_priority"] = HpmDevice.from_data(
            system, _data(name="cooling_priority", cl=cl)
        )
    if status is not None:
        system.devices["status"] = HpmDevice.from_data(
            system, _data(name="status", status=status)
        )
    sent: list[tuple] = []

    async def fake_set_state(state: int) -> None:
        sent.append(("state", state))

    async def fake_set_cooling_priority(enabled: int) -> None:
        sent.append(("cl", enabled))

    system.set_state = fake_set_state  # type: ignore[method-assign]  # ty: ignore
    system.set_cooling_priority = fake_set_cooling_priority  # type: ignore[method-assign]  # ty: ignore
    return system, dev, sent


class TestHpmHeatPumpHvac:
    def test_modes_without_cl(self) -> None:
        _, dev, _ = _heatpump(state=1)
        assert dev.hvac_modes == [AqualinkHvacMode.OFF, AqualinkHvacMode.HEAT]

    def test_modes_with_cl(self) -> None:
        _, dev, _ = _heatpump(state=1, cl=0)
        assert AqualinkHvacMode.HEAT_COOL in dev.hvac_modes

    @pytest.mark.parametrize(
        ("state", "cl", "mode"),
        [
            (0, 1, AqualinkHvacMode.OFF),
            (1, 0, AqualinkHvacMode.HEAT),
            (1, 1, AqualinkHvacMode.HEAT_COOL),
        ],
    )
    def test_mode(self, state: int, cl: int, mode: AqualinkHvacMode) -> None:
        _, dev, _ = _heatpump(state=state, cl=cl)
        assert dev.hvac_mode is mode

    @pytest.mark.parametrize(
        ("status", "action"),
        [
            (0, AqualinkHvacAction.OFF),
            (1, AqualinkHvacAction.IDLE),
            (2, AqualinkHvacAction.HEATING),
            (3, AqualinkHvacAction.COOLING),
            (9, None),
            (None, None),  # no status sensor
        ],
    )
    def test_action(
        self, status: int | None, action: AqualinkHvacAction | None
    ) -> None:
        _, dev, _ = _heatpump(state=1, status=status)
        assert dev.hvac_action is action

    async def test_set_heat_cool_from_off(self) -> None:
        _, dev, sent = _heatpump(state=0, cl=0)
        await dev.set_hvac_mode(AqualinkHvacMode.HEAT_COOL)
        assert sent == [("cl", 1), ("state", 1)]

    async def test_set_heat_from_heat_cool(self) -> None:
        _, dev, sent = _heatpump(state=1, cl=1)
        await dev.set_hvac_mode(AqualinkHvacMode.HEAT)
        assert sent == [("cl", 0)]

    async def test_set_heat_noop(self) -> None:
        _, dev, sent = _heatpump(state=1, cl=0)
        await dev.set_hvac_mode(AqualinkHvacMode.HEAT)
        assert sent == []

    async def test_set_heat_without_cl_doesnt_write_cl(self) -> None:
        _, dev, sent = _heatpump(state=0)
        await dev.set_hvac_mode(AqualinkHvacMode.HEAT)
        assert sent == [("state", 1)]

    async def test_set_off_leaves_cl(self) -> None:
        _, dev, sent = _heatpump(state=1, cl=1)
        await dev.set_hvac_mode(AqualinkHvacMode.OFF)
        assert sent == [("state", 0)]

    def test_target_temperature_float(self) -> None:
        _, dev, _ = _heatpump(state=1)
        assert dev.target_temperature == 28.0
