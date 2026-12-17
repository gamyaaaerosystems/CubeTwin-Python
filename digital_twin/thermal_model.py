"""Digital Twin thermal model — independent lumped-capacitance model.

Same physics as the simulated hardware, written separately with the twin's own
parameters (which a real team would estimate from the design and then
*calibrate* against flight temperatures):

    Q_in  = α·A_abs·G − P_solar_exported + P_dissipated
    Q_out = ε·σ·A_rad·(T⁴ − T_sink⁴)
    T(t+Δt) = T(t) + (Q_in − Q_out)·Δt / C

Limitations: one node, constant optical properties, constant sink temperature,
no conduction paths, no heaters.
"""

from __future__ import annotations

from dataclasses import dataclass

SIGMA = 5.670374419e-8
K0 = 273.15


@dataclass
class ThermalModelParameters:
    """Thermal parameters assumed by the Digital Twin."""

    heat_capacity_j_per_k: float = 3600.0
    absorptivity: float = 0.70
    absorbing_area_m2: float = 0.034
    emissivity: float = 0.85
    radiating_area_m2: float = 0.14
    sink_temperature_c: float = -20.0
    irradiance_w_m2: float = 1361.0


def heat_balance(temperature_c: float, sunlit: bool, solar_exported_w: float, dissipated_w: float,
                 params: ThermalModelParameters) -> tuple[float, float]:
    """Return (heat_in_w, heat_out_w) for the present state."""
    absorbed = params.absorptivity * params.absorbing_area_m2 * params.irradiance_w_m2 if sunlit else 0.0
    heat_in = max(0.0, absorbed - solar_exported_w) + dissipated_w
    t_k = temperature_c + K0
    sink_k = params.sink_temperature_c + K0
    heat_out = params.emissivity * SIGMA * params.radiating_area_m2 * (t_k**4 - sink_k**4)
    return heat_in, heat_out


def propagate_temperature(temperature_c: float, sunlit: bool, solar_exported_w: float, dissipated_w: float,
                          duration_s: float, params: ThermalModelParameters) -> float:
    """Advance the twin's temperature estimate by ``duration_s`` seconds."""
    heat_in, heat_out = heat_balance(temperature_c, sunlit, solar_exported_w, dissipated_w, params)
    return temperature_c + (heat_in - heat_out) * duration_s / params.heat_capacity_j_per_k


def equilibrium_temperature(sunlit: bool, solar_exported_w: float, dissipated_w: float,
                            params: ThermalModelParameters) -> float:
    """Steady-state temperature where heat in equals heat out (°C)."""
    absorbed = params.absorptivity * params.absorbing_area_m2 * params.irradiance_w_m2 if sunlit else 0.0
    heat_in = max(0.0, absorbed - solar_exported_w) + dissipated_w
    sink_k = params.sink_temperature_c + K0
    t4 = heat_in / (params.emissivity * SIGMA * params.radiating_area_m2) + sink_k**4
    return t4 ** 0.25 - K0
