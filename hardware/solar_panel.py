"""Solar array — converts sunlight into electrical power (simulator ground truth).

Physical working principle
--------------------------
Photovoltaic cells convert a fraction of the incident solar power into
electricity. The first-principles relationship is

    P = G × A × η × cos(θ) × (1 − degradation)

* ``G``  solar irradiance (W/m²), about 1361 W/m² above the atmosphere,
* ``A``  illuminated cell area (m²),
* ``η``  conversion efficiency (≈ 0.28–0.30 for triple-junction GaAs cells),
* ``θ``  angle between the Sun direction and the panel normal,
* degradation: radiation damage, contamination or an injected fault.

Beginner mode replaces this with a *rated-power* model:
``P = P_rated × (G / 1361)`` in sunlight and 0 in eclipse.

Limitations: no cell temperature coefficient, no maximum-power-point tracking
losses, no per-panel geometry or self-shadowing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

REFERENCE_IRRADIANCE_W_M2 = 1361.0


class SolarModelMode(Enum):
    """Which solar generation model to use."""

    PHYSICS = "Physics (G·A·η·cosθ)"
    RATED = "Rated power (beginner)"


def solar_power_physics(
    irradiance_w_m2: float,
    cell_area_m2: float,
    efficiency: float,
    incidence_angle_deg: float,
    degradation_fraction: float = 0.0,
) -> float:
    """Electrical power (W) from irradiance, area, efficiency and Sun angle.

    Args:
        irradiance_w_m2: Incident solar irradiance (W/m²); 0 in eclipse.
        cell_area_m2: Illuminated cell area (m²).
        efficiency: Conversion efficiency, 0–1.
        incidence_angle_deg: Sun angle from the panel normal (degrees).
        degradation_fraction: Fractional power loss, 0–1.

    Returns:
        Generated electrical power in watts (never negative).

    Raises:
        ValueError: for negative area or efficiency outside 0–1.
    """
    if cell_area_m2 < 0 or not 0.0 <= efficiency <= 1.0:
        raise ValueError("area must be ≥ 0 and efficiency within 0–1")
    cos_theta = max(0.0, math.cos(math.radians(incidence_angle_deg)))
    degradation = min(1.0, max(0.0, degradation_fraction))
    return max(0.0, irradiance_w_m2 * cell_area_m2 * efficiency * cos_theta * (1.0 - degradation))


def solar_power_rated(rated_power_w: float, irradiance_w_m2: float, degradation_fraction: float = 0.0) -> float:
    """Beginner rated-power model: scale the rated power by relative irradiance."""
    degradation = min(1.0, max(0.0, degradation_fraction))
    return max(0.0, rated_power_w * irradiance_w_m2 / REFERENCE_IRRADIANCE_W_M2 * (1.0 - degradation))


@dataclass
class SolarArray:
    """Body-mounted plus deployable solar array of the reference 3U CubeSat.

    The default area and efficiency give ≈ 14.6 W at 1361 W/m² and 30°.
    """

    cell_area_m2: float = 0.042
    efficiency: float = 0.295
    rated_power_w: float = 14.6
    mode: SolarModelMode = SolarModelMode.PHYSICS
    degradation_fraction: float = 0.0
    power_w: float = 0.0

    def generate(self, irradiance_w_m2: float, incidence_angle_deg: float) -> float:
        """Update and return the electrical power available from the array (W)."""
        if self.mode is SolarModelMode.RATED:
            self.power_w = solar_power_rated(self.rated_power_w, irradiance_w_m2, self.degradation_fraction)
        else:
            self.power_w = solar_power_physics(
                irradiance_w_m2,
                self.cell_area_m2,
                self.efficiency,
                incidence_angle_deg,
                self.degradation_fraction,
            )
        return self.power_w
