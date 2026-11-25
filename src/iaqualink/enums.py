from __future__ import annotations

from enum import StrEnum


class AqualinkRobotActivity(StrEnum):
    """Operational state of a robot cleaner.

    Mirrors Home Assistant's ``homeassistant.components.vacuum.VacuumActivity``
    so concrete robots map onto the HA vacuum entity without translation.
    """

    CLEANING = "cleaning"
    DOCKED = "docked"
    IDLE = "idle"
    PAUSED = "paused"
    RETURNING = "returning"
    ERROR = "error"


class AqualinkHvacMode(StrEnum):
    """Operating mode of a climate device.

    Values mirror Home Assistant's ``homeassistant.components.climate.HVACMode``
    so a consumer can convert with ``HVACMode(device.hvac_mode)``. Only the
    modes some system can actually express are defined.

    ``HEAT_COOL`` means the device heats *or* cools toward a single set point
    as needed — no system exposes a low/high set-point range.
    """

    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    HEAT_COOL = "heat_cool"


class AqualinkHvacAction(StrEnum):
    """What a climate device is doing right now.

    Values mirror Home Assistant's ``homeassistant.components.climate.HVACAction``.
    ``IDLE`` means enabled but not currently running (set point reached).
    """

    OFF = "off"
    IDLE = "idle"
    HEATING = "heating"
    COOLING = "cooling"
