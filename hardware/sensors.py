"""Sensors — physical transducers that turn true quantities into measurements.

A real sensor never reports the exact physical value. It adds noise, may carry
a bias (calibration offset) and can fail in characteristic ways. This module
models those behaviours so that firmware, the Digital Twin and the ground
software must cope with imperfect data, just like a real mission.

Supported behaviours
--------------------
* nominal measurement with configurable Gaussian noise (seeded, reproducible),
* constant bias,
* ``STUCK``   — the sensor repeats its last value,
* ``INVALID`` — the sensor outputs a physically impossible value,
* ``MISSING`` — the sensor does not answer at all (e.g. an I²C NACK),
* ``NOISY``   — noise increased twenty-fold (degraded sensor).

Sensors here produce *engineering values*. Converting them into raw register
counts happens in :mod:`hardware.interfaces`, which models the ADC / I²C / GPIO
encodings the firmware has to decode.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class SensorFault(Enum):
    """Injectable sensor failure modes."""

    NONE = "Nominal"
    BIAS = "Bias offset"
    NOISY = "Excessive noise"
    STUCK = "Stuck value"
    INVALID = "Invalid (out of range)"
    MISSING = "Missing (no response)"


@dataclass(frozen=True)
class SensorSpec:
    """Datasheet-style description of one sensor channel."""

    channel: str
    name: str
    quantity: str
    unit: str
    noise_std: float
    valid_min: float
    valid_max: float
    bus: str
    part: str
    simulated: bool = True


SENSOR_SPECS: dict[str, SensorSpec] = {
    spec.channel: spec
    for spec in (
        SensorSpec("BATT_V", "Battery voltage sensor", "Battery terminal voltage", "V", 0.004, 5.5, 8.6,
                   "ADC", "Resistor divider into MCU 12-bit ADC (channel 0)"),
        SensorSpec("BATT_I", "Battery current monitor", "Battery current (+charge)", "A", 0.004, -4.0, 4.0,
                   "I2C", "Shunt current monitor @0x41 (INA-class)"),
        SensorSpec("BATT_SOC", "Battery fuel gauge", "State of charge", "%", 0.25, 0.0, 100.0,
                   "I2C", "Fuel-gauge IC @0x36 (estimates SOC on the board)"),
        SensorSpec("SOLAR_P", "Solar array power monitor", "Solar array power", "W", 0.04, 0.0, 30.0,
                   "I2C", "Power monitor @0x40 (INA-class)"),
        SensorSpec("LOAD_P", "Load bus power monitor", "Total consumed power", "W", 0.03, 0.0, 30.0,
                   "I2C", "Power monitor @0x44 (INA-class)"),
        SensorSpec("TEMP_BATT", "Battery thermistor", "Temperature at battery", "°C", 0.15, -40.0, 85.0,
                   "ADC", "Analog temperature sensor into ADC channel 1 (10 mV/°C)"),
        SensorSpec("TEMP_OBC", "OBC board temperature sensor", "Temperature at OBC board", "°C", 0.08, -40.0, 85.0,
                   "I2C", "Digital temperature sensor @0x48 (TMP117-class)"),
        SensorSpec("SUN_SENSOR", "Coarse sun sensor", "Relative illumination", "fraction", 0.01, 0.0, 1.0,
                   "ADC", "Photodiode into ADC channel 2"),
    )
}


@dataclass
class SensorReading:
    """Outcome of one physical measurement."""

    channel: str
    true_value: float
    measured_value: Optional[float]
    fault: SensorFault
    note: str = ""


@dataclass
class Sensor:
    """A physical sensor channel with noise, bias and fault behaviour."""

    spec: SensorSpec
    fault: SensorFault = SensorFault.NONE
    bias: float = 0.0
    fault_bias: float = 0.0
    noise_scale: float = 1.0
    last_value: Optional[float] = None
    sample_count: int = field(default=0)

    def measure(self, true_value: float, rng: random.Random) -> SensorReading:
        """Return what the sensor reports for ``true_value``.

        The random generator is passed in (not created here) so that the
        simulation engine controls the seed and runs are reproducible.
        """
        self.sample_count += 1
        noise_std = self.spec.noise_std * self.noise_scale
        if self.fault is SensorFault.NOISY:
            noise_std *= 20.0
        noise = rng.gauss(0.0, noise_std) if noise_std > 0 else 0.0
        value = true_value + noise + self.bias
        note = "nominal"

        if self.fault is SensorFault.BIAS:
            value += self.fault_bias
            note = f"bias {self.fault_bias:+g} {self.spec.unit}"
        elif self.fault is SensorFault.NOISY:
            note = "noise ×20"
        elif self.fault is SensorFault.STUCK:
            if self.last_value is not None:
                return SensorReading(self.spec.channel, true_value, self.last_value, self.fault, "stuck")
            note = "stuck (first sample)"
        elif self.fault is SensorFault.INVALID:
            span = self.spec.valid_max - self.spec.valid_min
            value = self.spec.valid_max + 2.0 * span
            note = "invalid output"
        elif self.fault is SensorFault.MISSING:
            return SensorReading(self.spec.channel, true_value, None, self.fault, "no response")

        self.last_value = value
        return SensorReading(self.spec.channel, true_value, value, self.fault, note)


def create_sensors() -> dict[str, Sensor]:
    """Create one :class:`Sensor` per entry of :data:`SENSOR_SPECS`."""
    return {channel: Sensor(spec) for channel, spec in SENSOR_SPECS.items()}
