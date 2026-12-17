"""Chapter 15 — Extend the architecture.

Add a thermal subsystem to the hardware *and* a matching model to the twin,
then compare them — the same pattern scales to any new subsystem.
Run:  python3 thermal_subsystem.py
"""

from dataclasses import dataclass

from hardware import Satellite

SIGMA = 5.670374419e-8


@dataclass
class ThermalNode:
    """Lumped thermal model: C dT/dt = Q_in − ε σ A (T⁴ − T_sink⁴)."""

    temperature_c: float = 15.0
    heat_capacity_j_k: float = 4000.0
    emissivity: float = 0.8
    area_m2: float = 0.12
    absorbed_sun_w: float = 22.0

    def step(self, in_sunlight: bool, dissipated_w: float, dt_s: float) -> None:
        t_k = self.temperature_c + 273.15
        q_in = (self.absorbed_sun_w if in_sunlight else 0.0) + dissipated_w
        q_out = self.emissivity * SIGMA * self.area_m2 * (t_k ** 4 - 3.0 ** 4)
        self.temperature_c += (q_in - q_out) * dt_s / self.heat_capacity_j_k


if __name__ == "__main__":
    sat = Satellite()
    hardware_node = ThermalNode()
    twin_node = ThermalNode(heat_capacity_j_k=3600.0)  # the twin's belief differs slightly
    worst = 0.0
    for _ in range(5400 // 10):
        sun = sat.in_sunlight
        hardware_node.step(sun, sat.BASE_LOAD_W, 10)
        twin_node.step(sun, 3.0, 10)
        sat.step(10)
        worst = max(worst, abs(hardware_node.temperature_c - twin_node.temperature_c))
    print(f"after one orbit: hardware {hardware_node.temperature_c:.2f} °C, twin {twin_node.temperature_c:.2f} °C, "
          f"worst difference {worst:.2f} K")
