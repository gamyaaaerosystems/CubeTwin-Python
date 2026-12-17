"""Safety manager — simulated onboard protection rules.

Onboard software must protect the spacecraft even when nobody on the ground is
watching. This module holds the *explicit, configurable* rules the firmware
applies:

* measurement validation (range checks against the ICD),
* command acceptance rules (e.g. no payload when the battery is low),
* autonomous actions (enter SAFE mode, switch the payload off).

**These are simplified educational rules, not flight-qualified fault
protection.** Real missions use layered fault detection, isolation and recovery
(FDIR) designed and verified with far more rigour.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from communication.icd import TELEMETRY_CHANNELS, CommandCode, OperatingMode
from firmware.device_drivers import Measurement, MeasurementQuality


@dataclass
class SafetyLimits:
    """Configurable thresholds used by the safety manager."""

    payload_min_soc_percent: float = 40.0
    safe_mode_entry_soc_percent: float = 25.0
    mode_exit_min_soc_percent: float = 30.0
    battery_min_voltage_v: float = 6.6
    payload_max_temperature_c: float = 45.0
    payload_min_temperature_c: float = -15.0


@dataclass
class SafetyDecision:
    """Result of a command safety check."""

    allowed: bool
    reason: str


@dataclass
class SafetyAction:
    """Autonomous action requested by the safety manager."""

    action: str  # "ENTER_SAFE_MODE" or "PAYLOAD_OFF"
    reason: str


class SafetyManager:
    """Applies :class:`SafetyLimits` to measurements, commands and system state."""

    def __init__(self, limits: Optional[SafetyLimits] = None) -> None:
        self.limits = limits or SafetyLimits()

    # ----------------------------------------------------------- measurements
    def validate_measurement(self, measurement: Measurement) -> Measurement:
        """Flag measurements outside the ICD range as OUT_OF_RANGE."""
        if measurement.quality is MeasurementQuality.MISSING or measurement.value is None:
            return measurement
        definition = TELEMETRY_CHANNELS.get(measurement.channel)
        if definition and not (definition.valid_min <= measurement.value <= definition.valid_max):
            measurement.quality = MeasurementQuality.OUT_OF_RANGE
        return measurement

    @staticmethod
    def best_soc(measurements: dict[str, Measurement]) -> Optional[float]:
        """Valid fuel-gauge SOC, if available."""
        m = measurements.get("BATT_SOC")
        if m and m.quality is MeasurementQuality.VALID:
            return m.value
        return None

    @staticmethod
    def valid_value(measurements: dict[str, Measurement], channel: str) -> Optional[float]:
        """Value of ``channel`` if its quality is VALID."""
        m = measurements.get(channel)
        if m and m.quality is MeasurementQuality.VALID:
            return m.value
        return None

    # --------------------------------------------------------------- commands
    def check_command(self, code: CommandCode, params: dict[str, Any], mode: OperatingMode,
                      measurements: dict[str, Measurement]) -> SafetyDecision:
        """Decide whether a validated command is safe to execute now."""
        limits = self.limits
        soc = self.best_soc(measurements)
        voltage = self.valid_value(measurements, "BATT_V")
        temperature = self.valid_value(measurements, "TEMP_OBC")
        if temperature is None:
            temperature = self.valid_value(measurements, "TEMP_BATT")
        if code is CommandCode.PAYLOAD_ON:
            if mode is OperatingMode.SAFE:
                return SafetyDecision(False, "payload not allowed in SAFE mode")
            if soc is None and voltage is None:
                return SafetyDecision(False, "battery state unknown (no valid SOC or voltage)")
            if soc is not None and soc < limits.payload_min_soc_percent:
                return SafetyDecision(False, f"SOC {soc:.1f} % below payload limit {limits.payload_min_soc_percent:.0f} %")
            if soc is None and voltage is not None and voltage < limits.battery_min_voltage_v + 0.4:
                return SafetyDecision(False, f"battery voltage {voltage:.2f} V too low (SOC unavailable)")
            if temperature is not None and not (limits.payload_min_temperature_c <= temperature <= limits.payload_max_temperature_c):
                return SafetyDecision(False, f"temperature {temperature:.1f} °C outside payload range")
        if code is CommandCode.SET_MODE and params.get("mode") in ("NOMINAL", "SCIENCE"):
            if soc is not None and soc < limits.mode_exit_min_soc_percent:
                return SafetyDecision(False, f"SOC {soc:.1f} % below {limits.mode_exit_min_soc_percent:.0f} % needed to leave SAFE")
        return SafetyDecision(True, "within safety limits")

    # ------------------------------------------------------------ autonomous
    def evaluate(self, mode: OperatingMode, payload_enabled: bool,
                 measurements: dict[str, Measurement]) -> list[SafetyAction]:
        """Return autonomous protective actions for the present state."""
        limits = self.limits
        actions: list[SafetyAction] = []
        soc = self.best_soc(measurements)
        voltage = self.valid_value(measurements, "BATT_V")
        low_energy_reason = None
        if soc is not None and soc < limits.safe_mode_entry_soc_percent:
            low_energy_reason = f"SOC {soc:.1f} % < {limits.safe_mode_entry_soc_percent:.0f} %"
        elif soc is None and voltage is not None and voltage < limits.battery_min_voltage_v:
            low_energy_reason = f"battery voltage {voltage:.2f} V < {limits.battery_min_voltage_v:.2f} V"
        if low_energy_reason and mode is not OperatingMode.SAFE:
            actions.append(SafetyAction("ENTER_SAFE_MODE", low_energy_reason))
        if payload_enabled and (low_energy_reason or mode is OperatingMode.SAFE):
            actions.append(SafetyAction("PAYLOAD_OFF", low_energy_reason or "SAFE mode"))
        temperature = self.valid_value(measurements, "TEMP_OBC")
        if payload_enabled and temperature is not None and temperature > limits.payload_max_temperature_c:
            actions.append(SafetyAction("PAYLOAD_OFF", f"over-temperature {temperature:.1f} °C"))
        return actions
