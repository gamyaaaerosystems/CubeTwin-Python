"""Interface Control Document (ICD) — the agreed contract between satellite and ground.

Real missions maintain an ICD (often as a "telemetry and telecommand database")
that both the flight software team and the ground software team build against.
It lists every telemetry channel, every command, its parameters and limits.

This module is that contract for CubeTwin. The firmware, the Digital Twin and
the ground software all import it, which is exactly the point: the ICD is the
shared language. Each side still performs its *own* checks — the firmware
always has the final say about what it executes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class OperatingMode(Enum):
    """Satellite operating modes managed by the firmware."""

    BOOT = "BOOT"
    SAFE = "SAFE"
    NOMINAL = "NOMINAL"
    SCIENCE = "SCIENCE"


COMMANDABLE_MODES = (OperatingMode.SAFE, OperatingMode.NOMINAL, OperatingMode.SCIENCE)


class CommandCode(Enum):
    """Supported educational telecommands."""

    PAYLOAD_ON = "PAYLOAD_ON"
    PAYLOAD_OFF = "PAYLOAD_OFF"
    SET_MODE = "SET_MODE"
    REQUEST_TELEMETRY = "REQUEST_TELEMETRY"
    SET_SAMPLING = "SET_SAMPLING"
    REQUEST_DIAGNOSTIC = "REQUEST_DIAGNOSTIC"


@dataclass(frozen=True)
class TelemetryChannelDef:
    """Definition of one telemetry channel."""

    channel: str
    name: str
    unit: str
    subsystem: str
    valid_min: float
    valid_max: float
    decimals: int
    description: str


TELEMETRY_CHANNELS: dict[str, TelemetryChannelDef] = {
    c.channel: c
    for c in (
        TelemetryChannelDef("BATT_V", "Battery voltage", "V", "EPS", 5.5, 8.6, 3, "Battery terminal voltage"),
        TelemetryChannelDef("BATT_I", "Battery current", "A", "EPS", -4.0, 4.0, 3, "Positive while charging"),
        TelemetryChannelDef("BATT_SOC", "Battery state of charge", "%", "EPS", 0.0, 100.0, 2, "Fuel-gauge estimate"),
        TelemetryChannelDef("SOLAR_P", "Solar power", "W", "EPS", 0.0, 30.0, 2, "Solar array output"),
        TelemetryChannelDef("LOAD_P", "Load power", "W", "EPS", 0.0, 30.0, 2, "Total consumption"),
        TelemetryChannelDef("TEMP_BATT", "Battery temperature", "°C", "THERMAL", -40.0, 85.0, 2, "Analog sensor"),
        TelemetryChannelDef("TEMP_OBC", "OBC temperature", "°C", "THERMAL", -40.0, 85.0, 2, "Digital sensor"),
        TelemetryChannelDef("SUN_SENSOR", "Sun illumination", "fraction", "ADCS", 0.0, 1.0, 3, "Coarse sun sensor"),
    )
}

SUBSYSTEMS: dict[str, str] = {
    "EPS": "Electrical Power System",
    "OBC": "Onboard Computer and flight software",
    "COMMS": "UHF communication",
    "PAYLOAD": "Multispectral imager (illustrative)",
    "THERMAL": "Thermal monitoring (passive)",
    "ADCS": "Attitude determination (coarse sun sensor; control conceptual)",
}


@dataclass(frozen=True)
class ParameterDef:
    """Definition of one command parameter."""

    name: str
    kind: str  # "int", "float" or "choice"
    unit: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommandDef:
    """Definition of one telecommand."""

    code: CommandCode
    title: str
    description: str
    parameters: tuple[ParameterDef, ...] = ()
    effect: str = ""


COMMAND_DICTIONARY: dict[CommandCode, CommandDef] = {
    d.code: d
    for d in (
        CommandDef(CommandCode.PAYLOAD_ON, "Payload ON", "Close the payload load switch (GPIO pin 5).",
                   effect="status.payload_enabled becomes true; payload warms up then images."),
        CommandDef(CommandCode.PAYLOAD_OFF, "Payload OFF", "Open the payload load switch.",
                   effect="status.payload_enabled becomes false."),
        CommandDef(CommandCode.SET_MODE, "Change operating mode", "Request a new operating mode.",
                   (ParameterDef("mode", "choice", choices=tuple(m.value for m in COMMANDABLE_MODES)),),
                   effect="status.mode equals the requested mode."),
        CommandDef(CommandCode.REQUEST_TELEMETRY, "Request telemetry", "Sample sensors and send telemetry now.",
                   effect="A telemetry packet sampled after execution arrives."),
        CommandDef(CommandCode.SET_SAMPLING, "Update sampling configuration",
                   "Change the housekeeping sampling period.",
                   (ParameterDef("period_s", "int", "s", 1, 60),),
                   effect="status.sampling_period_s equals the requested period."),
        CommandDef(CommandCode.REQUEST_DIAGNOSTIC, "Request diagnostic status",
                   "Return firmware health, subsystem list and telemetry channels in the acknowledgement."),
    )
}


def validate_command_parameters(code: CommandCode, params: dict[str, Any]) -> list[str]:
    """Check parameters against the ICD. Returns a list of error messages (empty = valid)."""
    definition = COMMAND_DICTIONARY[code]
    errors: list[str] = []
    expected = {p.name for p in definition.parameters}
    for name in params:
        if name not in expected:
            errors.append(f"unexpected parameter '{name}'")
    for p in definition.parameters:
        if p.name not in params:
            errors.append(f"missing parameter '{p.name}'")
            continue
        value = params[p.name]
        if p.kind == "choice":
            if value not in p.choices:
                errors.append(f"'{p.name}' must be one of {', '.join(p.choices)}")
        elif p.kind in ("int", "float"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                errors.append(f"'{p.name}' must be a number")
                continue
            if p.kind == "int" and int(value) != value:
                errors.append(f"'{p.name}' must be an integer")
            if p.minimum is not None and value < p.minimum:
                errors.append(f"'{p.name}' below minimum {p.minimum:g} {p.unit}".rstrip())
            if p.maximum is not None and value > p.maximum:
                errors.append(f"'{p.name}' above maximum {p.maximum:g} {p.unit}".rstrip())
    return errors


def expected_status_after(code: CommandCode, params: dict[str, Any]) -> dict[str, Any]:
    """Telemetry status fields that should hold once a command has taken effect.

    Used by ground software and the Digital Twin to decide when a command's
    effect has been *reconciled* with observed telemetry — transmission and even
    acknowledgement are not proof that the physical state changed.
    """
    if code is CommandCode.PAYLOAD_ON:
        return {"payload_enabled": True}
    if code is CommandCode.PAYLOAD_OFF:
        return {"payload_enabled": False}
    if code is CommandCode.SET_MODE:
        return {"mode": params.get("mode")}
    if code is CommandCode.SET_SAMPLING:
        return {"sampling_period_s": params.get("period_s")}
    return {}
