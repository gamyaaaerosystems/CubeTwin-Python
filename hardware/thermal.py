"""Lumped thermal node — the physical temperature of the satellite's interior.

Physical working principle
--------------------------
The whole spacecraft is treated as **one lumped thermal mass** with heat
capacity ``C`` (J/K). Its temperature changes according to energy balance:

    dT = (Q_in − Q_out) × dt / C

Heat in:
    * absorbed sunlight  ``α × A_abs × G``, minus the electrical power that the
      solar cells export (that energy leaves the cells as electricity),
    * internal dissipation: every watt of electrical power consumed by the
      electronics ends up as heat inside the spacecraft.

Heat out (radiation to space, Stefan–Boltzmann law):
    ``Q_out = ε × σ × A_rad × (T⁴ − T_sink⁴)`` with temperatures in kelvin.

Simplified cooling assumption: Earth infrared, albedo and deep space are
combined into one *effective sink temperature*. There is no conduction between
components — all internal components share the same temperature. Two
temperature sensors measure this same node, which lets software cross-check
them (analytical redundancy).
"""

from __future__ import annotations

from dataclasses import dataclass

STEFAN_BOLTZMANN = 5.670374419e-8  # W/(m²·K⁴)
KELVIN_OFFSET = 273.15


@dataclass
class ThermalStep:
    """Heat-flow breakdown of one thermal integration step."""

    heat_in_w: float
    heat_out_w: float
    net_heat_w: float
    temperature_change_k: float
    new_temperature_c: float


def lumped_temperature_step(
    temperature_c: float,
    heat_in_w: float,
    heat_capacity_j_per_k: float,
    emissivity: float,
    radiating_area_m2: float,
    sink_temperature_c: float,
    duration_s: float,
) -> ThermalStep:
    """Advance a single-node thermal model by ``duration_s`` seconds.

    Args:
        temperature_c: Node temperature before the step (°C).
        heat_in_w: Total heat input (absorbed solar + dissipation), W.
        heat_capacity_j_per_k: Thermal capacitance C = m·c (J/K), > 0.
        emissivity: Surface emissivity ε (0–1).
        radiating_area_m2: Radiating surface area (m²).
        sink_temperature_c: Effective radiative sink temperature (°C).
        duration_s: Step length (s).

    Returns:
        :class:`ThermalStep` with heat flows and the new temperature.
    """
    if heat_capacity_j_per_k <= 0:
        raise ValueError("heat capacity must be positive")
    t_k = temperature_c + KELVIN_OFFSET
    sink_k = sink_temperature_c + KELVIN_OFFSET
    heat_out = emissivity * STEFAN_BOLTZMANN * radiating_area_m2 * (t_k**4 - sink_k**4)
    net = heat_in_w - heat_out
    delta = net * duration_s / heat_capacity_j_per_k
    return ThermalStep(
        heat_in_w=heat_in_w,
        heat_out_w=heat_out,
        net_heat_w=net,
        temperature_change_k=delta,
        new_temperature_c=temperature_c + delta,
    )


@dataclass
class ThermalNode:
    """Physical lumped thermal node of the reference 3U CubeSat.

    Defaults: ~4 kg of mostly aluminium (C ≈ 3600 J/K), one 10×30 cm face plus
    deployables absorbing sunlight, 0.14 m² radiating surface.
    """

    temperature_c: float = 15.0
    heat_capacity_j_per_k: float = 3600.0
    absorptivity: float = 0.70
    absorbing_area_m2: float = 0.034
    emissivity: float = 0.85
    radiating_area_m2: float = 0.14
    heat_in_w: float = 0.0
    heat_out_w: float = 0.0

    def absorbed_solar_w(self, irradiance_w_m2: float) -> float:
        """Solar power absorbed by the exposed surfaces (W)."""
        return self.absorptivity * self.absorbing_area_m2 * irradiance_w_m2

    def step(
        self,
        irradiance_w_m2: float,
        solar_exported_w: float,
        dissipated_w: float,
        sink_temperature_c: float,
        duration_s: float,
    ) -> ThermalStep:
        """Advance the node temperature using the current heat balance."""
        heat_in = max(0.0, self.absorbed_solar_w(irradiance_w_m2) - solar_exported_w) + dissipated_w
        result = lumped_temperature_step(
            self.temperature_c,
            heat_in,
            self.heat_capacity_j_per_k,
            self.emissivity,
            self.radiating_area_m2,
            sink_temperature_c,
            duration_s,
        )
        self.temperature_c = result.new_temperature_c
        self.heat_in_w = result.heat_in_w
        self.heat_out_w = result.heat_out_w
        return result
