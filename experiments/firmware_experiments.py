"""Intermediate experiments: sensors, autonomous protection and the firmware's final say.

The safety rules are simplified teaching rules — not flight-qualified
spacecraft protection mechanisms.
"""

from __future__ import annotations

import math
from typing import Any

from communication.icd import CommandCode, OperatingMode
from experiments.framework import (Check, ExperimentDefinition, ExperimentResult, Parameter, close,
                                   illumination_choice, isolated_engine)
from simulation.engine import ArchitectureMode

LEVEL = "Intermediate"
SAFETY_NOTE = "Simplified educational safety rules — not flight-qualified protection."


def _voltage_residuals(scale: float, duration: float) -> tuple[list[float], list[float], float]:
    engine = isolated_engine(illumination=illumination_choice("eclipse"))
    engine.faults.set_noise_scale(scale)
    engine.ground.write("sampling_period_s", 1, 0.0)
    engine.run_for(5)
    residuals, times, last = [], [], None
    for _ in range(int(duration)):
        engine.step()
        m = engine.firmware.measurements.get("BATT_V")
        if m is None or m.value is None or m.sampled_at == last:
            continue
        last = m.sampled_at
        truth = engine.truth_at(m.sampled_at)
        if truth is not None:
            residuals.append(m.value - truth.battery_voltage_v)
            times.append(m.sampled_at)
    sigma = engine.hardware.sensors["BATT_V"].spec.noise_std
    close(engine)
    return residuals, times, sigma


def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((x - mean) ** 2 for x in values) / (len(values) - 1))


def _noise(v: dict[str, Any]) -> ExperimentResult:
    base, _times, sigma = _voltage_residuals(1.0, v["duration"])
    noisy, times, _ = _voltage_residuals(v["scale"], v["duration"])
    s_base, s_noisy = _std(base), _std(noisy)
    quant = 3.3 * 3 / 4095 / math.sqrt(12)
    expected = math.sqrt((v["scale"] * sigma) ** 2 + quant ** 2)
    return ExperimentResult(
        [("Samples", f"{len(noisy)} per run"), ("Residual σ at ×1", f"{s_base * 1000:.2f} mV"),
         (f"Residual σ at ×{v['scale']:g}", f"{s_noisy * 1000:.2f} mV"),
         ("Expected σ", f"√((k·σ_sensor)² + σ_quant²) = {expected * 1000:.2f} mV"),
         ("ADC quantisation σ", f"{quant * 1000:.2f} mV")],
        f"σ grows roughly in proportion to the noise scale (≈ {expected * 1000:.1f} mV).",
        "Every measurement = truth + noise + quantisation. Averaging several samples reduces random noise by √N "
        "— but cannot remove a bias.",
        [Check("Noise grows with the scale", v["scale"] <= 1 or s_noisy > s_base, ""),
         Check("σ within a factor of 2 of the expectation", 0.5 * expected <= s_noisy <= 2 * expected,
               f"{s_noisy * 1000:.2f} mV")],
        {"BATT_V residual (mV)": (times, [r * 1000 for r in noisy])}, "mV")


def _low_battery(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(soc=v["soc"], illumination=illumination_choice("eclipse"))
    engine.faults.set_additional_load(v["extra"])
    transition = None
    for _ in range(int(v["duration"])):
        engine.step()
        if transition is None and engine.firmware.mode is OperatingMode.SAFE:
            m = engine.firmware.measurements.get("BATT_SOC")
            transition = (engine.time_s, m.value if m else None, engine.firmware.safe_mode_reason)
    record = engine.ground.control(CommandCode.PAYLOAD_ON, {}, engine.time_s)
    engine.run_for(20)
    final = engine.truth_history[-1]
    limit = engine.firmware.safety.limits.safe_mode_entry_soc_percent
    close(engine)
    return ExperimentResult(
        [("Safe mode entered", f"t = {transition[0]:.0f} s at measured SOC {transition[1]:.2f} % — {transition[2]}"
          if transition else "no"), ("Final SOC", f"{final.battery_soc_percent:.2f} %"),
         ("PAYLOAD_ON afterwards", f"{record.outcome} — {record.reason}"), ("Mode", engine.firmware.mode.value)],
        f"Firmware enters SAFE mode on its own when SOC falls below {limit:g} %, and refuses the payload.",
        "Satellites cannot wait for the ground: on-board software must protect the battery autonomously, because "
        "the next ground contact may be hours away.",
        [Check(f"SAFE mode entered below {limit:g} %", transition is not None and (transition[1] or 100) < limit + 0.5, ""),
         Check("Payload refused in SAFE mode", record.outcome == "REJECTED", record.outcome)])


def _rejection(v: dict[str, Any]) -> ExperimentResult:
    architecture = ArchitectureMode.TRADITIONAL if v["architecture"] == "traditional" else ArchitectureMode.DIGITAL_TWIN
    engine = isolated_engine(soc=v["soc"], architecture=architecture)
    engine.run_for(20)
    code = CommandCode(v["command"])
    params = {"mode": "SCIENCE"} if code is CommandCode.SET_MODE else {}
    record = engine.ground.control(code, params, engine.time_s)
    engine.run_for(20)
    onboard = [c for c in engine.firmware.commands.history if c.command_id == record.command_id]
    final = engine.truth_history[-1]
    close(engine)
    first = onboard[0] if onboard else None
    return ExperimentResult(
        [("Route", record.route), ("Twin advisory", record.advisory or "—"),
         ("Firmware decision", f"{first.status} — {first.reason}" if first else "not received"),
         ("Ground outcome", f"{record.outcome} — {record.reason}"), ("Payload powered", str(final.payload_powered))],
        "PAYLOAD_ON below 40 % SOC is rejected by the firmware in both architectures — even when the ground or "
        "the twin forwarded it.",
        "The Digital Twin can warn, but the firmware keeps final command validation. Safety-critical checks run "
        "where the measurements are freshest: on board.",
        [Check("Firmware received and judged the command", first is not None, ""),
         Check("Rejected commands change nothing", record.outcome != "REJECTED" or not final.payload_powered
               or code is not CommandCode.PAYLOAD_ON, "")])


EXPERIMENTS = [
    ExperimentDefinition(
        "noise", LEVEL, "Introduce sensor noise",
        "Measure how sensor noise and ADC quantisation spread the measurements around the truth.",
        "Each simulated sensor adds Gaussian noise; the ADC then rounds to whole counts.",
        ["Read battery voltage"], ["Hardware", "Firmware"], ["hardware/sensors.py", "firmware/device_drivers.py"],
        [Parameter("scale", "Noise scale", 5.0, 0, 50), Parameter("duration", "Samples", 200, 30, 1500)],
        ["Pick a noise scale", "Run two isolated engines (×1 and ×k)", "Compare the residual spread"],
        "σ ≈ √((k·σ)² + σ_q²).", ["σ_total² = σ_sensor² + σ_quant²", "σ_quant = LSB/√12"],
        [("hardware/sensors.py", "Sensor.measure"), ("simulation/fault_injection.py", "FaultInjector.set_noise_scale")],
        ["Average 4 samples in the driver — what happens to σ?"], ["Noise grows", "σ plausible"],
        ["Gaussian white noise only."], _noise),
    ExperimentDefinition(
        "low_battery", LEVEL, "Introduce low-battery conditions",
        "Drain the battery in eclipse and watch the firmware protect itself.",
        "Below the safe-mode threshold the firmware switches off non-essential loads and refuses risky commands.",
        ["Calculate battery SOC", "Activate a simulated payload"], ["Firmware", "Hardware"],
        ["firmware/safety_manager.py", "firmware/embedded_controller.py"],
        [Parameter("soc", "Initial SOC", 28.0, 5, 60, "%"), Parameter("extra", "Extra load", 6.0, 0, 20, "W"),
         Parameter("duration", "Duration", 900, 60, 5000, "s")],
        ["Start low in eclipse with an extra load", "Run until the firmware reacts", "Try PAYLOAD_ON"],
        "SAFE mode below 25 %; payload refused.", ["t_safe ≈ (SOC₀ − 25 %)·C / (100·P_load)"],
        [("firmware/safety_manager.py", "SafetyManager.evaluate"), ("firmware/embedded_controller.py", "EmbeddedController.update_system_state")],
        ["Change safe_mode_entry_soc_percent"], ["SAFE mode entered", "Payload refused"], [SAFETY_NOTE], _low_battery),
    ExperimentDefinition(
        "rejection", LEVEL, "Observe firmware command rejection",
        "Send a command the firmware must refuse, in either architecture.",
        "Ground and twin may approve a command, but the firmware validates it again with the latest measurements.",
        ["Send an uplink command"], ["Firmware", "Digital Twin", "Software"],
        ["firmware/command_handler.py", "firmware/safety_manager.py"],
        [Parameter("command", "Command", "PAYLOAD_ON", choices=("PAYLOAD_ON", "SET_MODE")),
         Parameter("soc", "Battery SOC", 35.0, 0, 100, "%"),
         Parameter("architecture", "Architecture", "digital_twin", choices=("digital_twin", "traditional"))],
        ["Choose a low SOC", "Send PAYLOAD_ON (or SET_MODE SCIENCE)", "Read who decided and why"],
        "REJECTED by the firmware, reason quoted in the acknowledgement.", ["allowed ⇔ SOC ≥ 40 % ∧ mode ≠ SAFE ∧ …"],
        [("firmware/safety_manager.py", "SafetyManager.check_command"), ("firmware/command_handler.py", "CommandHandler.execute")],
        ["Try SOC 45 %", "Compare the twin's advisory in Digital Twin mode"], ["Judged on board", "No side effects"],
        [SAFETY_NOTE], _rejection),
]
