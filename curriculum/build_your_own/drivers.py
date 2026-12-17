"""Chapter 03 — Develop embedded firmware abstractions.

Firmware never touches Python objects of the hardware model. It reads raw
register values through an interface, and drivers convert counts to units.
Run:  python3 drivers.py
"""

from abc import ABC, abstractmethod
from typing import Optional

from hardware import Satellite, Sensor

ADC_BITS, ADC_REF_V, DIVIDER = 12, 3.3, 3.0
ADC_MAX = (1 << ADC_BITS) - 1


class HardwareInterface(ABC):
    """The only door between firmware and hardware (hardware abstraction layer)."""

    @abstractmethod
    def read_register(self, device: str) -> Optional[int]:
        """Raw counts, or None if the device does not answer."""


class SimulatedAdapter(HardwareInterface):
    def __init__(self, satellite: Satellite) -> None:
        self.satellite = satellite
        self.voltage_sensor = Sensor(noise_std=0.004, seed=7)

    def read_register(self, device: str) -> Optional[int]:
        if device == "ADC0":  # battery voltage through a ÷3 divider
            volts = self.voltage_sensor.measure(self.satellite.battery.voltage_v) / DIVIDER
            return max(0, min(ADC_MAX, round(volts / ADC_REF_V * ADC_MAX)))
        if device == "FUEL_GAUGE":
            return round(self.satellite.battery.soc_percent * 100)  # 0.01 % per count
        return None


class VoltageDriver:
    def read(self, hw: HardwareInterface) -> Optional[float]:
        raw = hw.read_register("ADC0")
        return None if raw is None else raw / ADC_MAX * ADC_REF_V * DIVIDER


class FuelGaugeDriver:
    def read(self, hw: HardwareInterface) -> Optional[float]:
        raw = hw.read_register("FUEL_GAUGE")
        return None if raw is None else raw / 100


if __name__ == "__main__":
    sat = Satellite()
    hw = SimulatedAdapter(sat)
    print(f"true voltage {sat.battery.voltage_v:.4f} V, measured {VoltageDriver().read(hw):.4f} V")
    print(f"true SOC {sat.battery.soc_percent:.2f} %, measured {FuelGaugeDriver().read(hw):.2f} %")
