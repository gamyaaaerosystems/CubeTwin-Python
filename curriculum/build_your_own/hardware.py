"""Chapter 02 — Create a Python hardware model.

Plain classes with one ``step(dt)`` method each. This is the "physical"
satellite of your own twin: it is the truth that nothing else may read
directly.  Run:  python3 hardware.py
"""

import random
from dataclasses import dataclass


@dataclass
class Battery:
    capacity_wh: float = 30.0
    soc_percent: float = 75.0

    def apply_power(self, net_power_w: float, dt_s: float) -> None:
        """Positive power charges, negative discharges (energy bookkeeping)."""
        energy_wh = net_power_w * dt_s / 3600
        self.soc_percent = min(100.0, max(0.0, self.soc_percent + energy_wh / self.capacity_wh * 100))

    @property
    def voltage_v(self) -> float:
        return 6.6 + 1.8 * self.soc_percent / 100  # simple linear 2S Li-ion approximation


@dataclass
class SolarPanel:
    rated_power_w: float = 14.0

    def power(self, in_sunlight: bool) -> float:
        return self.rated_power_w if in_sunlight else 0.0


@dataclass
class Payload:
    power_w: float = 5.0
    on: bool = False

    def load(self) -> float:
        return self.power_w if self.on else 0.0


class Sensor:
    """Adds Gaussian noise to a true value (seeded, so runs repeat)."""

    def __init__(self, noise_std: float, seed: int = 1) -> None:
        self.noise_std = noise_std
        self.rng = random.Random(seed)

    def measure(self, true_value: float) -> float:
        return true_value + self.rng.gauss(0.0, self.noise_std)


class Satellite:
    BASE_LOAD_W = 3.0
    ORBIT_S, ECLIPSE_S = 5400, 2100

    def __init__(self) -> None:
        self.time_s = 0.0
        self.battery = Battery()
        self.panel = SolarPanel()
        self.payload = Payload()

    @property
    def in_sunlight(self) -> bool:
        return (self.time_s % self.ORBIT_S) < self.ORBIT_S - self.ECLIPSE_S

    def step(self, dt_s: float = 10.0) -> None:
        net = self.panel.power(self.in_sunlight) - self.BASE_LOAD_W - self.payload.load()
        self.battery.apply_power(net, dt_s)
        self.time_s += dt_s


if __name__ == "__main__":
    sat = Satellite()
    for _ in range(4000 // 10):
        sat.step(10)
    print(f"t={sat.time_s:.0f} s  sunlight={sat.in_sunlight}  SOC={sat.battery.soc_percent:.2f} %  "
          f"V={sat.battery.voltage_v:.3f} V")
