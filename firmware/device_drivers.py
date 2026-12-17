"""Device drivers — firmware code that turns raw register values into engineering units.

A device driver knows *one* device: which bus it sits on, which address or
channel, which register to read and how to convert the raw integer into volts,
amperes, watts or degrees. Everything above the drivers works in engineering
units and never needs to know about ADC counts or I²C addresses.

Every driver reads through :class:`hardware.interfaces.HardwareInterface`, so
the same driver code works with the simulator or with a physical adapter.

Example (ADC battery voltage)::

    raw = 3083 counts
    V_adc = 3083 / 4095 × 3.3 V = 2.4844 V
    V_batt = V_adc × 3 (divider) = 7.453 V
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from hardware.interfaces import (
    ADC_CH_BATT_V,
    ADC_CH_SUN,
    ADC_CH_TEMP_BATT,
    ADC_MAX_COUNT,
    ADC_REF_V,
    BATT_DIVIDER_RATIO,
    CURRENT_MONITOR_LSB_A,
    DIGITAL_TEMP_LSB_C,
    FUEL_GAUGE_LSB_PERCENT,
    I2C_BATTERY_MONITOR,
    I2C_FUEL_GAUGE,
    I2C_LOAD_MONITOR,
    I2C_OBC_TEMP,
    I2C_SOLAR_MONITOR,
    POWER_MONITOR_LSB_W,
    SPI_CS_PAYLOAD,
    TEMP_SENSOR_OFFSET_V,
    TEMP_SENSOR_V_PER_C,
    BusType,
    HardwareInterface,
)
from hardware.onboard_computer import GPIO_PAYLOAD_ENABLE, GPIO_PAYLOAD_POWER_GOOD


class MeasurementQuality(Enum):
    """Quality flag attached to every measurement."""

    VALID = "VALID"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    MISSING = "MISSING"


@dataclass
class Measurement:
    """One sensor sample in engineering units, with its provenance."""

    channel: str
    value: Optional[float]
    unit: str
    raw: Optional[int]
    sampled_at: float
    quality: MeasurementQuality
    driver: str
    bus: str
    device: int
    register: str

    def describe_source(self) -> str:
        """e.g. ``I2C 0x40 POWER`` or ``ADC ch0 DATA``."""
        if self.bus == "I2C":
            return f"I2C 0x{self.device:02X} {self.register}"
        if self.bus == "ADC":
            return f"ADC ch{self.device} {self.register}"
        return f"{self.bus} {self.device} {self.register}"


def _signed16(raw: int) -> int:
    """Interpret a 16-bit register as two's complement."""
    return raw - 0x10000 if raw & 0x8000 else raw


class DeviceDriver(ABC):
    """Base class: read one register and convert it to engineering units."""

    channel = ""
    unit = ""
    bus = BusType.ADC
    device = 0
    register = "DATA"

    @abstractmethod
    def convert(self, raw: int) -> float:
        """Convert a raw register value to engineering units."""

    def conversion_text(self, raw: int) -> str:
        """Human-readable conversion steps (shown in the firmware window)."""
        return f"{raw} → {self.convert(raw):.4f} {self.unit}"

    def read(self, hw: HardwareInterface, time_s: float) -> Measurement:
        """Read the register through the hardware interface and convert it."""
        raw = hw.read_register(self.bus, self.device, self.register)
        if raw is None:
            return Measurement(self.channel, None, self.unit, None, time_s, MeasurementQuality.MISSING,
                               type(self).__name__, self.bus.value, self.device, self.register)
        return Measurement(self.channel, self.convert(raw), self.unit, raw, time_s, MeasurementQuality.VALID,
                           type(self).__name__, self.bus.value, self.device, self.register)


class AdcVoltageDriver(DeviceDriver):
    """Battery voltage through a ÷3 resistor divider into ADC channel 0."""

    channel, unit, bus, device = "BATT_V", "V", BusType.ADC, ADC_CH_BATT_V

    def convert(self, raw: int) -> float:
        return raw / ADC_MAX_COUNT * ADC_REF_V * BATT_DIVIDER_RATIO

    def conversion_text(self, raw: int) -> str:
        v_adc = raw / ADC_MAX_COUNT * ADC_REF_V
        return (f"V_adc = {raw} / {ADC_MAX_COUNT} × {ADC_REF_V} V = {v_adc:.4f} V; "
                f"V_batt = V_adc × {BATT_DIVIDER_RATIO:g} = {self.convert(raw):.4f} V")


class AdcTemperatureDriver(DeviceDriver):
    """Analog temperature sensor (0.5 V at 0 °C, 10 mV/°C) on ADC channel 1."""

    channel, unit, bus, device = "TEMP_BATT", "°C", BusType.ADC, ADC_CH_TEMP_BATT

    def convert(self, raw: int) -> float:
        volts = raw / ADC_MAX_COUNT * ADC_REF_V
        return (volts - TEMP_SENSOR_OFFSET_V) / TEMP_SENSOR_V_PER_C

    def conversion_text(self, raw: int) -> str:
        volts = raw / ADC_MAX_COUNT * ADC_REF_V
        return f"V = {raw}/{ADC_MAX_COUNT} × 3.3 V = {volts:.4f} V; T = (V − 0.5 V) / 0.01 V/°C = {self.convert(raw):.2f} °C"


class AdcSunSensorDriver(DeviceDriver):
    """Coarse sun sensor photodiode on ADC channel 2 (0 = dark, 1 = full Sun)."""

    channel, unit, bus, device = "SUN_SENSOR", "fraction", BusType.ADC, ADC_CH_SUN

    def convert(self, raw: int) -> float:
        return raw / ADC_MAX_COUNT


class I2cFuelGaugeDriver(DeviceDriver):
    """Battery fuel gauge at I²C 0x36, SOC register (1/256 % per count)."""

    channel, unit, bus, device, register = "BATT_SOC", "%", BusType.I2C, I2C_FUEL_GAUGE, "SOC"

    def convert(self, raw: int) -> float:
        return raw * FUEL_GAUGE_LSB_PERCENT


class I2cPowerMonitorDriver(DeviceDriver):
    """Power monitor POWER register (2 mW per count)."""

    unit, bus, register = "W", BusType.I2C, "POWER"

    def __init__(self, channel: str, address: int) -> None:
        self.channel = channel
        self.device = address

    def convert(self, raw: int) -> float:
        return raw * POWER_MONITOR_LSB_W


class I2cCurrentDriver(DeviceDriver):
    """Battery current monitor at I²C 0x41, signed CURRENT register (1 mA per count)."""

    channel, unit, bus, device, register = "BATT_I", "A", BusType.I2C, I2C_BATTERY_MONITOR, "CURRENT"

    def convert(self, raw: int) -> float:
        return _signed16(raw) * CURRENT_MONITOR_LSB_A


class I2cTemperatureDriver(DeviceDriver):
    """Digital temperature sensor at I²C 0x48 (7.8125 m°C per count, signed)."""

    channel, unit, bus, device, register = "TEMP_OBC", "°C", BusType.I2C, I2C_OBC_TEMP, "TEMP"

    def convert(self, raw: int) -> float:
        return _signed16(raw) * DIGITAL_TEMP_LSB_C


class GpioPayloadDriver:
    """Payload load-switch control (GPIO 5 output) and power-good input (GPIO 6)."""

    def set_enable(self, hw: HardwareInterface, on: bool) -> bool:
        """Drive the enable pin; returns True if the write was acknowledged."""
        return hw.write_register(BusType.GPIO, GPIO_PAYLOAD_ENABLE, "OUT", 1 if on else 0)

    def read_enable(self, hw: HardwareInterface) -> Optional[bool]:
        """Read back the enable latch."""
        raw = hw.read_register(BusType.GPIO, GPIO_PAYLOAD_ENABLE, "OUT")
        return None if raw is None else bool(raw)

    def read_power_good(self, hw: HardwareInterface) -> Optional[bool]:
        """Read the payload power-good line."""
        raw = hw.read_register(BusType.GPIO, GPIO_PAYLOAD_POWER_GOOD, "IN")
        return None if raw is None else bool(raw)


PAYLOAD_STATUS_NAMES = {0: "OFF", 1: "WARMING_UP", 2: "ACTIVE", 3: "FAULT"}


class SpiPayloadDriver:
    """Payload controller registers over SPI chip-select 0."""

    def read_status(self, hw: HardwareInterface) -> Optional[str]:
        """Payload state name from the STATUS register."""
        raw = hw.read_register(BusType.SPI, SPI_CS_PAYLOAD, "STATUS")
        return None if raw is None else PAYLOAD_STATUS_NAMES.get(raw, f"UNKNOWN({raw})")

    def read_image_count(self, hw: HardwareInterface) -> Optional[int]:
        """Images captured since power-up of the counter."""
        return hw.read_register(BusType.SPI, SPI_CS_PAYLOAD, "IMAGE_COUNT")


def create_sensor_drivers() -> dict[str, DeviceDriver]:
    """All sensor drivers of the reference design, keyed by telemetry channel."""
    drivers: list[DeviceDriver] = [
        AdcVoltageDriver(),
        I2cCurrentDriver(),
        I2cFuelGaugeDriver(),
        I2cPowerMonitorDriver("SOLAR_P", I2C_SOLAR_MONITOR),
        I2cPowerMonitorDriver("LOAD_P", I2C_LOAD_MONITOR),
        AdcTemperatureDriver(),
        I2cTemperatureDriver(),
        AdcSunSensorDriver(),
    ]
    return {driver.channel: driver for driver in drivers}
