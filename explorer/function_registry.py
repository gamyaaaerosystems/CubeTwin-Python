"""Safe function experiments for the Architecture & Source Explorer.

Students can run selected project functions with their own inputs and compare
the result with an independent hand calculation.

Safety rules (from the project specification):

* No ``eval`` or ``exec``, and no reflection: every experiment is a small,
  hand-written runner that calls one known function directly.
* Inputs are parsed with ``float()``, ``int()`` or a fixed list of choices —
  student text is never executed.
* Experiments are pure calculations on copies of data; they never touch the
  running simulation, files, the network or real hardware.
"""

from __future__ import annotations

import binascii
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from communication.icd import CommandCode, OperatingMode
from communication.protocol import SequenceTracker, crc16_ccitt
from digital_twin.battery_model import BatteryModelParameters, propagate_soc
from digital_twin.thermal_model import ThermalModelParameters, equilibrium_temperature
from firmware.device_drivers import AdcVoltageDriver, Measurement, MeasurementQuality
from firmware.safety_manager import SafetyManager
from hardware.battery import open_circuit_voltage, update_soc
from hardware.solar_panel import solar_power_physics
from hardware.thermal import lumped_temperature_step
from software.mission_control import linear_trend


@dataclass
class Param:
    """One input of an experiment."""

    name: str
    label: str
    kind: str  # float, int, choice, text, numbers
    default: Any
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    unit: str = ""
    choices: tuple[str, ...] = ()


@dataclass
class Outcome:
    """What an experiment produced."""

    ok: bool
    result: str
    expected: str = ""
    steps: list[str] = field(default_factory=list)
    explanation: str = ""
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Experiment:
    """A safe, hand-written experiment around one project function."""

    key: str
    module: str
    function: str
    title: str
    question: str
    params: list[Param]
    runner: Callable[[dict[str, Any]], Outcome]


class InputError(ValueError):
    """Raised when a student input cannot be parsed or is out of range."""


def parse_inputs(experiment: Experiment, raw: dict[str, str]) -> dict[str, Any]:
    """Convert text inputs to typed values without executing anything."""
    values: dict[str, Any] = {}
    for p in experiment.params:
        text = str(raw.get(p.name, p.default)).strip()
        try:
            if p.kind == "float":
                value: Any = float(text)
                if not math.isfinite(value):
                    raise InputError(f"{p.label}: must be a finite number")
            elif p.kind == "int":
                value = int(float(text))
            elif p.kind == "choice":
                if text not in p.choices:
                    raise InputError(f"{p.label}: choose one of {', '.join(p.choices)}")
                value = text
            elif p.kind == "numbers":
                value = [float(part) for part in text.replace(";", ",").split(",") if part.strip()]
                if not value:
                    raise InputError(f"{p.label}: enter numbers separated by commas")
            else:
                value = text
        except ValueError as exc:
            if isinstance(exc, InputError):
                raise
            raise InputError(f"{p.label}: '{text}' is not a valid {p.kind}") from None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if p.minimum is not None and value < p.minimum:
                raise InputError(f"{p.label}: must be ≥ {p.minimum:g} {p.unit}".rstrip())
            if p.maximum is not None and value > p.maximum:
                raise InputError(f"{p.label}: must be ≤ {p.maximum:g} {p.unit}".rstrip())
        values[p.name] = value
    return values


def run_experiment(experiment: Experiment, raw: dict[str, str]) -> Outcome:
    """Parse inputs and run; errors are reported, never hidden."""
    try:
        values = parse_inputs(experiment, raw)
    except InputError as exc:
        return Outcome(False, f"Input rejected: {exc}", explanation="Inputs are validated before the function runs.")
    try:
        return experiment.runner(values)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        return Outcome(False, f"The function raised {type(exc).__name__}: {exc}",
                       explanation="Real code must handle invalid physical inputs — this is how the project does it.")


# --------------------------------------------------------------------------- runners
def _update_soc(v: dict[str, Any]) -> Outcome:
    r = update_soc(v["capacity"], v["soc"], v["gen"], v["load"], v["duration"], v["eff"], v["eff"])
    net = v["gen"] - v["load"]
    eff = v["eff"] if net >= 0 else 1 / v["eff"]
    hand = v["soc"] + net * v["duration"] / 3600 * eff / v["capacity"] * 100
    hand_clamped = max(0.0, min(100.0, hand))
    return Outcome(abs(r.new_soc_percent - hand_clamped) < 1e-6, f"new SOC = {r.new_soc_percent:.4f} %",
                   f"{v['soc']:g} + ({net:+g} W × {v['duration'] / 3600:g} h × η) ÷ {v['capacity']:g} Wh × 100 = "
                   f"{hand:.4f} %" + (" → clamped" if hand != hand_clamped else ""), list(r.steps),
                   "Energy bookkeeping: stored energy changes by net power × time; efficiency is lost on the way in "
                   "(charging) and on the way out (discharging).",
                   {"limited_by": r.limited_by or "—", "energy change Wh": round(r.stored_energy_change_wh, 6)})


def _ocv(v: dict[str, Any]) -> Outcome:
    volts = open_circuit_voltage(v["soc"])
    return Outcome(True, f"OCV = {volts:.4f} V", "Linear interpolation in the 2S Li-ion OCV table",
                   [f"Look up the two table points around {v['soc']:g} %", "Interpolate linearly between them"],
                   "Open-circuit voltage rises with state of charge, but not linearly — the firmware cannot read SOC "
                   "directly, so voltage-based estimates need this curve.")


def _solar(v: dict[str, Any]) -> Outcome:
    p = solar_power_physics(v["irradiance"], v["area"], v["efficiency"], v["angle"], v["degradation"])
    hand = v["irradiance"] * v["area"] * v["efficiency"] * max(0.0, math.cos(math.radians(v["angle"]))) * (1 - v["degradation"])
    return Outcome(abs(p - hand) < 1e-9, f"P = {p:.4f} W",
                   f"G·A·η·cos θ·(1−d) = {v['irradiance']:g}·{v['area']:g}·{v['efficiency']:g}·"
                   f"cos {v['angle']:g}°·(1−{v['degradation']:g}) = {hand:.4f} W",
                   ["Projected irradiance = G · cos θ (zero when the Sun is behind the panel)",
                    "Electrical power = projected irradiance · area · cell efficiency", "Degradation removes a fraction"],
                   "Try 60° incidence: cos 60° = 0.5 halves the power. At 90° the panel is edge-on and produces nothing.")


def _thermal(v: dict[str, Any]) -> Outcome:
    r = lumped_temperature_step(v["temp"], v["heat_in"], v["capacity"], v["emissivity"], v["area"], v["sink"], v["dt"])
    sigma = 5.670374419e-8
    t_k, s_k = v["temp"] + 273.15, v["sink"] + 273.15
    out = v["emissivity"] * sigma * v["area"] * (t_k ** 4 - s_k ** 4)
    return Outcome(True, f"T(t+Δt) = {r.new_temperature_c:.4f} °C  (ΔT {r.temperature_change_k:+.4f} K)",
                   f"Q_out = ε·σ·A·(T⁴ − T_sink⁴) = {out:.3f} W; ΔT ≈ (Q_in − Q_out)·Δt ÷ C",
                   [f"Heat in {r.heat_in_w:.3f} W", f"Radiated out {r.heat_out_w:.3f} W (Stefan–Boltzmann)",
                    f"Net {r.net_heat_w:+.3f} W over {v['dt']:g} s with C = {v['capacity']:g} J/K"],
                   "A spacecraft can only lose heat by radiation. Hotter bodies radiate much more (T⁴).",
                   {"heat_out_w": round(r.heat_out_w, 4)})


def _crc(v: dict[str, Any]) -> Outcome:
    data = v["text"].encode("utf-8")
    ours = crc16_ccitt(data)
    reference = binascii.crc_hqx(data, 0xFFFF)
    return Outcome(ours == reference, f"crc16_ccitt = 0x{ours:04X}",
                   f"Python's binascii.crc_hqx(data, 0xFFFF) = 0x{reference:04X} (independent implementation)",
                   ["Start with 0xFFFF", "For each byte: XOR into the high byte, then 8 shift/XOR-with-0x1021 steps",
                    "Result is a 16-bit checksum"],
                   "Matching an independent implementation is how engineers gain confidence in checksum code.",
                   {"bytes": len(data)})


def _sequence(v: dict[str, Any]) -> Outcome:
    tracker = SequenceTracker()
    rows = []
    for number in v["sequence"]:
        result = tracker.classify(int(number))
        rows.append(f"{int(number)} → {result.status.value}" + (f" (missing {result.missing})" if result.missing else ""))
    return Outcome(True, "; ".join(rows[-12:]), "In-order numbers increase by one; anything else is flagged",
                   rows, "Sequence numbers let a receiver detect lost (gap), repeated (duplicate) and late "
                         "(out-of-order) frames without trusting the link.",
                   {"duplicates": tracker.duplicates, "out_of_order": tracker.out_of_order,
                    "missing_total": tracker.missing_total})


def _adc(v: dict[str, Any]) -> Outcome:
    driver = AdcVoltageDriver()
    volts = driver.convert(v["raw"])
    hand = v["raw"] / 4095 * 3.3 * 3
    return Outcome(abs(volts - hand) < 1e-9, f"{volts:.4f} V", f"{v['raw']} / 4095 × 3.3 V × 3 = {hand:.4f} V",
                   [driver.conversion_text(v["raw"])],
                   "A 12-bit ADC gives counts 0…4095 for 0…3.3 V; the ÷3 divider lets an 8.4 V battery fit the range. "
                   "One count is about 2.4 mV of battery voltage — the measurement resolution.")


def _safety(v: dict[str, Any]) -> Outcome:
    manager = SafetyManager()

    def m(channel: str, value: float, unit: str) -> Measurement:
        return Measurement(channel, value, unit, 0, 0.0, MeasurementQuality.VALID, "experiment", "—", 0, "—")

    measurements = {"BATT_SOC": m("BATT_SOC", v["soc"], "%"), "BATT_V": m("BATT_V", v["voltage"], "V"),
                    "TEMP_OBC": m("TEMP_OBC", v["temp"], "°C")}
    decision = manager.check_command(CommandCode(v["code"]), {}, OperatingMode(v["mode"]), measurements)
    return Outcome(True, ("ALLOWED" if decision.allowed else "REJECTED") + f" — {decision.reason}",
                   "Compare with the limits in SafetyLimits", [
                       f"Payload needs SOC ≥ {manager.limits.payload_min_soc_percent:g} % and not SAFE mode",
                       f"Battery voltage ≥ {manager.limits.battery_min_voltage_v:g} V",
                       f"Temperature {manager.limits.payload_min_temperature_c:g} … "
                       f"{manager.limits.payload_max_temperature_c:g} °C"],
                   "The firmware keeps the final say. Even a command the ground and the twin approved can be refused "
                   "here. (Simplified educational rules — not flight-qualified protection.)")


def _propagate(v: dict[str, Any]) -> Outcome:
    params = BatteryModelParameters(capacity_wh=v["capacity"])
    soc = propagate_soc(v["soc"], v["net"], v["duration"], params)
    return Outcome(True, f"model SOC = {soc:.4f} %", "Same energy balance as the hardware, with the twin's own "
                   "parameters (which may differ from the real battery)",
                   [f"Net power {v['net']:+g} W for {v['duration']:g} s", f"Capacity {v['capacity']:g} Wh (twin's belief)"],
                   "The twin runs this between telemetry packets. If its capacity is wrong, its estimate drifts — "
                   "and the correction step pulls it back when telemetry arrives.")


def _trend(v: dict[str, Any]) -> Outcome:
    values = v["values"]
    times = [i * v["step"] for i in range(len(values))]
    slope = linear_trend(times, values)
    if slope is None:
        return Outcome(False, "No trend: need at least two samples at different times")
    return Outcome(True, f"slope = {slope:.6f} per second = {slope * 3600:.4f} per hour",
                   "Least squares: Σ(t−t̄)(v−v̄) ÷ Σ(t−t̄)²",
                   [f"{len(values)} samples, {v['step']:g} s apart", "Fit the straight line with least squared error"],
                   "Trends turn noisy samples into an engineering statement: 'the battery is losing 4 %/h'.")


def _equilibrium(v: dict[str, Any]) -> Outcome:
    params = ThermalModelParameters()
    temp = equilibrium_temperature(v["sunlit"] == "yes", v["exported"], v["dissipated"], params)
    return Outcome(True, f"equilibrium ≈ {temp:.2f} °C", "Solve Q_in = ε·σ·A·(T⁴ − T_sink⁴) for T",
                   ["Absorbed sunlight minus the electrical power taken away by the solar cells",
                    "plus heat dissipated by the electronics", "equals heat radiated to space"],
                   "Compare sunlight and eclipse: the orbit swings the satellite between two very different "
                   "equilibria, but its heat capacity smooths the swing.")


# --------------------------------------------------------------------------- registry
EXPERIMENTS: list[Experiment] = [
    Experiment("update_soc", "hardware/battery.py", "update_soc", "Battery state of charge after an interval",
               "How much does the battery charge in 30 minutes of sunlight?", [
                   Param("capacity", "Capacity", "float", 30, 1, 500, "Wh"),
                   Param("soc", "Initial SOC", "float", 80, 0, 100, "%"),
                   Param("gen", "Generated power", "float", 14, 0, 200, "W"),
                   Param("load", "Consumed power", "float", 6, 0, 200, "W"),
                   Param("duration", "Duration", "float", 1800, 0, 86400, "s"),
                   Param("eff", "Efficiency", "float", 1.0, 0.5, 1.0)], _update_soc),
    Experiment("ocv", "hardware/battery.py", "open_circuit_voltage", "Open-circuit voltage from SOC",
               "What voltage does a 50 % battery show at rest?", [Param("soc", "State of charge", "float", 50, 0, 100, "%")],
               _ocv),
    Experiment("solar", "hardware/solar_panel.py", "solar_power_physics", "Solar power from irradiance and angle",
               "How much power at 30° Sun incidence?", [
                   Param("irradiance", "Irradiance", "float", 1361, 0, 2000, "W/m²"),
                   Param("area", "Cell area", "float", 0.06, 0, 2, "m²"),
                   Param("efficiency", "Cell efficiency", "float", 0.28, 0, 0.5),
                   Param("angle", "Incidence angle", "float", 30, 0, 180, "°"),
                   Param("degradation", "Degradation", "float", 0.0, 0, 1)], _solar),
    Experiment("thermal", "hardware/thermal.py", "lumped_temperature_step", "One thermal time step",
               "How fast does the satellite cool in eclipse?", [
                   Param("temp", "Temperature", "float", 15, -100, 150, "°C"),
                   Param("heat_in", "Heat in", "float", 4, 0, 200, "W"),
                   Param("capacity", "Heat capacity", "float", 3600, 1, 100000, "J/K"),
                   Param("emissivity", "Emissivity", "float", 0.85, 0, 1),
                   Param("area", "Radiating area", "float", 0.14, 0.001, 5, "m²"),
                   Param("sink", "Sink temperature", "float", -20, -270, 100, "°C"),
                   Param("dt", "Time step", "float", 60, 0, 3600, "s")], _thermal),
    Experiment("crc", "communication/protocol.py", "crc16_ccitt", "CRC-16/CCITT checksum",
               "Does our checksum match Python's own implementation?",
               [Param("text", "Text to checksum", "text", "123456789")], _crc),
    Experiment("sequence", "communication/protocol.py", "SequenceTracker.classify", "Sequence-number tracking",
               "Which frames were lost, repeated or late?",
               [Param("sequence", "Received sequence numbers", "numbers", "1, 2, 3, 5, 5, 4, 8")], _sequence),
    Experiment("adc", "firmware/device_drivers.py", "AdcVoltageDriver.convert", "ADC counts to battery voltage",
               "What battery voltage does ADC count 3000 mean?",
               [Param("raw", "ADC count", "int", 3000, 0, 4095)], _adc),
    Experiment("safety", "firmware/safety_manager.py", "SafetyManager.check_command", "Firmware safety check",
               "Will the firmware switch the payload on?", [
                   Param("code", "Command", "choice", "PAYLOAD_ON", choices=tuple(c.value for c in CommandCode)),
                   Param("mode", "Operating mode", "choice", "NOMINAL", choices=tuple(m.value for m in OperatingMode)),
                   Param("soc", "Measured SOC", "float", 35, 0, 100, "%"),
                   Param("voltage", "Battery voltage", "float", 7.4, 0, 10, "V"),
                   Param("temp", "Temperature", "float", 20, -60, 100, "°C")], _safety),
    Experiment("propagate", "digital_twin/battery_model.py", "propagate_soc", "Twin battery model propagation",
               "What does the twin believe the SOC will be in 10 minutes?", [
                   Param("soc", "Estimated SOC", "float", 70, 0, 100, "%"),
                   Param("net", "Net power", "float", -4, -50, 50, "W"),
                   Param("duration", "Duration", "float", 600, 0, 86400, "s"),
                   Param("capacity", "Twin's capacity", "float", 30, 1, 500, "Wh")], _propagate),
    Experiment("equilibrium", "digital_twin/thermal_model.py", "equilibrium_temperature", "Thermal equilibrium",
               "Where would the temperature settle?", [
                   Param("sunlit", "In sunlight", "choice", "yes", choices=("yes", "no")),
                   Param("exported", "Solar power exported", "float", 14.6, 0, 50, "W"),
                   Param("dissipated", "Electronics dissipation", "float", 3.2, 0, 50, "W")], _equilibrium),
    Experiment("trend", "software/mission_control.py", "linear_trend", "Least-squares trend",
               "Is the battery draining, and how fast?", [
                   Param("values", "Values", "numbers", "75, 74.6, 74.3, 73.9, 73.4, 73.1"),
                   Param("step", "Seconds between samples", "float", 600, 0.001, 86400, "s")], _trend),
]


def experiments_for(module: str, function: str = "") -> list[Experiment]:
    """Experiments attached to a module (and optionally a specific function)."""
    found = [e for e in EXPERIMENTS if e.module == module]
    if function:
        exact = [e for e in found if e.function == function or e.function.split(".")[-1] == function.split(".")[-1]]
        return exact or found
    return found
