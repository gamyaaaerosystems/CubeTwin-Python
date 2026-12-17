"""Digital Twin battery model — an *independent* energy model of the battery.

The Digital Twin must not read the simulator's battery object. It owns its own
mathematical model with its own parameters, exactly as a real Digital Twin
team would build a model from datasheets and calibrate it with telemetry:

    Energy change (Wh) = P_net (W) × Δt (s) / 3600
    SOC change (%)     = Energy change / Capacity × 100

The model also maps SOC ↔ open-circuit voltage so the twin can estimate the
battery voltage it *expects* to see and compare it with telemetry.

Because the parameters can differ from the "real" battery (for example a wrong
capacity), students can see model error grow and learn why **model
calibration** matters.
"""

from __future__ import annotations

from dataclasses import dataclass

# Twin's own copy of the datasheet OCV curve (deliberately not imported from hardware).
TWIN_OCV_CURVE: tuple[tuple[float, float], ...] = (
    (0.0, 6.00), (5.0, 6.60), (10.0, 6.90), (20.0, 7.20), (40.0, 7.42),
    (60.0, 7.62), (80.0, 7.92), (90.0, 8.10), (100.0, 8.40),
)


@dataclass
class BatteryModelParameters:
    """Battery parameters assumed by the Digital Twin."""

    capacity_wh: float = 30.0
    charge_efficiency: float = 0.95
    discharge_efficiency: float = 0.95
    min_soc_percent: float = 3.0
    max_soc_percent: float = 100.0
    max_charge_power_w: float = 20.0
    max_discharge_power_w: float = 25.0
    internal_resistance_ohm: float = 0.12


def propagate_soc(soc_percent: float, net_power_w: float, duration_s: float, params: BatteryModelParameters) -> float:
    """Advance SOC by ``duration_s`` at constant net bus power.

    Positive net power charges (limited by the charge power limit and the
    charge efficiency); negative net power discharges (limited by the discharge
    limit; efficiency means more energy leaves the cells than reaches the bus).
    """
    if params.capacity_wh <= 0:
        raise ValueError("capacity must be positive")
    power = max(-params.max_discharge_power_w, min(params.max_charge_power_w, net_power_w))
    hours = duration_s / 3600.0
    if power >= 0:
        energy_wh = power * hours * params.charge_efficiency
    else:
        energy_wh = power * hours / params.discharge_efficiency
    soc = soc_percent + energy_wh / params.capacity_wh * 100.0
    return max(params.min_soc_percent, min(params.max_soc_percent, soc))


def ocv_from_soc(soc_percent: float) -> float:
    """Open-circuit voltage (V) the twin expects at a given SOC."""
    soc = max(0.0, min(100.0, soc_percent))
    for (s0, v0), (s1, v1) in zip(TWIN_OCV_CURVE, TWIN_OCV_CURVE[1:]):
        if soc <= s1:
            return v0 + (soc - s0) / (s1 - s0) * (v1 - v0)
    return TWIN_OCV_CURVE[-1][1]


def soc_from_ocv(voltage_v: float) -> float:
    """Inverse lookup: SOC (%) that corresponds to an open-circuit voltage."""
    if voltage_v <= TWIN_OCV_CURVE[0][1]:
        return 0.0
    for (s0, v0), (s1, v1) in zip(TWIN_OCV_CURVE, TWIN_OCV_CURVE[1:]):
        if voltage_v <= v1:
            return s0 + (voltage_v - v0) / (v1 - v0) * (s1 - s0)
    return 100.0


def expected_terminal_voltage(soc_percent: float, battery_power_w: float, params: BatteryModelParameters) -> float:
    """Expected terminal voltage: V ≈ V_ocv + (P / V_ocv) × R (first-order)."""
    ocv = ocv_from_soc(soc_percent)
    return ocv + (battery_power_w / ocv) * params.internal_resistance_ohm


def hours_to_threshold(soc_percent: float, threshold_percent: float, net_power_w: float,
                       params: BatteryModelParameters) -> float | None:
    """Hours until SOC falls to ``threshold_percent`` at constant deficit (None if never)."""
    if net_power_w >= 0 or soc_percent <= threshold_percent:
        return None if net_power_w >= 0 else 0.0
    usable_wh = (soc_percent - threshold_percent) / 100.0 * params.capacity_wh
    drain_w = -net_power_w / params.discharge_efficiency
    return usable_wh / drain_w
