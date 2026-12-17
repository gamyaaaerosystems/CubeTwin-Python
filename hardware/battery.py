"""Battery pack — energy storage of the simulated 3U CubeSat (simulator ground truth).

Physical working principle
--------------------------
A lithium-ion cell stores energy chemically. For system-level engineering we
track the *energy* in the pack rather than its electrochemistry:

    Energy change (Wh)  = Net power (W) × Time (h)
    SOC change (%)      = Energy change (Wh) / Capacity (Wh) × 100

Charging stores slightly less energy than is delivered (charge efficiency) and
discharging removes slightly more energy than reaches the loads (discharge
efficiency). Time is converted from seconds to hours because capacity is in
watt-hours.

The terminal voltage comes from an open-circuit-voltage (OCV) curve of a 2-cell
series (2S) Li-ion pack plus an internal-resistance drop:

    V_terminal = V_ocv(SOC) + I × R_internal     (I > 0 while charging)

Limitations
-----------
This is an *energy accounting* model, not an electrochemical model: no
temperature dependence, ageing, hysteresis or rate-dependent capacity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

# State of charge (%) → open-circuit voltage (V) for a 2S Li-ion pack.
OCV_TABLE_2S: tuple[tuple[float, float], ...] = (
    (0.0, 6.00),
    (5.0, 6.60),
    (10.0, 6.90),
    (20.0, 7.20),
    (40.0, 7.42),
    (60.0, 7.62),
    (80.0, 7.92),
    (90.0, 8.10),
    (100.0, 8.40),
)


def open_circuit_voltage(soc_percent: float, table: Sequence[tuple[float, float]] = OCV_TABLE_2S) -> float:
    """Return the open-circuit voltage (V) for a state of charge (%).

    Linear interpolation between the points of ``table``; values outside
    0–100 % are clamped.

    Example:
        >>> round(open_circuit_voltage(50.0), 3)
        7.52
    """
    soc = max(table[0][0], min(table[-1][0], soc_percent))
    for (s0, v0), (s1, v1) in zip(table, table[1:]):
        if soc <= s1:
            fraction = (soc - s0) / (s1 - s0) if s1 > s0 else 0.0
            return v0 + fraction * (v1 - v0)
    return table[-1][1]


@dataclass
class SocUpdate:
    """Result of one state-of-charge calculation, with the working shown."""

    initial_soc_percent: float
    new_soc_percent: float
    net_power_w: float
    stored_energy_change_wh: float
    duration_h: float
    limited_by: Optional[str]
    steps: list[str] = field(default_factory=list)


def update_soc(
    capacity_wh: float,
    initial_soc_percent: float,
    generated_power_w: float,
    consumed_power_w: float,
    duration_s: float,
    charge_efficiency: float = 1.0,
    discharge_efficiency: float = 1.0,
    min_soc_percent: float = 0.0,
    max_soc_percent: float = 100.0,
) -> SocUpdate:
    """Calculate the new battery state of charge after a constant-power interval.

    Args:
        capacity_wh: Usable battery capacity in watt-hours (must be > 0).
        initial_soc_percent: State of charge before the interval (%).
        generated_power_w: Power delivered to the bus by the solar array (W).
        consumed_power_w: Power drawn from the bus by all loads (W).
        duration_s: Interval length in seconds (must be ≥ 0).
        charge_efficiency: Fraction of charging energy actually stored (0–1].
        discharge_efficiency: Fraction of discharged energy reaching loads (0–1].
        min_soc_percent: Lower SOC limit (protection cut-off).
        max_soc_percent: Upper SOC limit (full charge).

    Returns:
        :class:`SocUpdate` with the new SOC, the energy change and the steps.

    Raises:
        ValueError: if capacity, duration or efficiencies are not physical.

    Example (ideal, no losses):
        15 Wh pack at 80 %, 5 W generated, 3 W consumed, 1 hour →
        net +2 W × 1 h = +2 Wh → +13.33 % → 93.33 %.
    """
    if capacity_wh <= 0:
        raise ValueError("capacity_wh must be positive")
    if duration_s < 0:
        raise ValueError("duration_s must not be negative")
    if not (0 < charge_efficiency <= 1 and 0 < discharge_efficiency <= 1):
        raise ValueError("efficiencies must be in (0, 1]")

    net_power_w = generated_power_w - consumed_power_w
    duration_h = duration_s / 3600.0
    if net_power_w >= 0:
        stored_wh = net_power_w * duration_h * charge_efficiency
        efficiency_note = f"× charge efficiency {charge_efficiency:.2f}"
    else:
        stored_wh = net_power_w * duration_h / discharge_efficiency
        efficiency_note = f"÷ discharge efficiency {discharge_efficiency:.2f}"
    delta_soc = stored_wh / capacity_wh * 100.0
    unclamped = initial_soc_percent + delta_soc
    new_soc = max(min_soc_percent, min(max_soc_percent, unclamped))
    limited_by = None
    if unclamped > max_soc_percent:
        limited_by = "maximum SOC"
    elif unclamped < min_soc_percent:
        limited_by = "minimum SOC"

    steps = [
        f"Net power = {generated_power_w:.3f} W − {consumed_power_w:.3f} W = {net_power_w:+.3f} W",
        f"Duration = {duration_s:.1f} s ÷ 3600 = {duration_h:.6f} h",
        f"Stored energy change = {net_power_w:+.3f} W × {duration_h:.6f} h {efficiency_note} = {stored_wh:+.6f} Wh",
        f"SOC change = {stored_wh:+.6f} Wh ÷ {capacity_wh:.3f} Wh × 100 = {delta_soc:+.4f} %",
        f"New SOC = {initial_soc_percent:.4f} % {delta_soc:+.4f} % = {unclamped:.4f} %",
    ]
    if limited_by:
        steps.append(f"Clamped by {limited_by} → {new_soc:.4f} %")
    return SocUpdate(
        initial_soc_percent=initial_soc_percent,
        new_soc_percent=new_soc,
        net_power_w=net_power_w,
        stored_energy_change_wh=stored_wh,
        duration_h=duration_h,
        limited_by=limited_by,
        steps=steps,
    )


def terminal_voltage(ocv_v: float, power_w: float, resistance_ohm: float) -> float:
    """Solve V = V_ocv + I·R with I = P / V for the terminal voltage.

    ``power_w`` is positive while charging and negative while discharging.
    Rearranging gives V² − V_ocv·V − P·R = 0, whose physical root is
    V = (V_ocv + √(V_ocv² + 4·P·R)) / 2.
    """
    discriminant = ocv_v * ocv_v + 4.0 * power_w * resistance_ohm
    if discriminant <= 0:  # unrealistic over-discharge request; collapse voltage
        return ocv_v / 2.0
    return (ocv_v + math.sqrt(discriminant)) / 2.0


@dataclass
class BatteryStep:
    """What happened to the battery during one simulation step."""

    requested_power_w: float
    accepted_power_w: float
    limited_by: Optional[str]


@dataclass
class Battery:
    """2S Li-ion battery pack (physical state = simulator ground truth).

    Sign convention: battery power and current are **positive while charging**
    and negative while discharging.
    """

    capacity_wh: float = 30.0
    soc_percent: float = 72.0
    charge_efficiency: float = 0.95
    discharge_efficiency: float = 0.95
    min_soc_percent: float = 3.0       # protection-circuit cut-off
    max_soc_percent: float = 100.0
    max_charge_power_w: float = 20.0
    max_discharge_power_w: float = 25.0
    internal_resistance_ohm: float = 0.12
    voltage_v: float = 0.0
    current_a: float = 0.0
    power_w: float = 0.0
    energy_charged_wh: float = 0.0
    energy_discharged_wh: float = 0.0

    def __post_init__(self) -> None:
        self.voltage_v = open_circuit_voltage(self.soc_percent)

    @property
    def ocv_v(self) -> float:
        """Open-circuit voltage at the present SOC."""
        return open_circuit_voltage(self.soc_percent)

    @property
    def stored_energy_wh(self) -> float:
        """Energy currently stored in the pack (Wh)."""
        return self.capacity_wh * self.soc_percent / 100.0

    def apply_power(self, power_w: float, duration_s: float) -> BatteryStep:
        """Charge (power > 0) or discharge (power < 0) the pack for ``duration_s``.

        Charge/discharge power limits and SOC limits are enforced. Returns the
        power the battery actually accepted so the EPS can account for any
        excess (shunted) or unmet (brown-out) power.
        """
        requested = power_w
        limited_by = None
        if power_w > self.max_charge_power_w:
            power_w, limited_by = self.max_charge_power_w, "charge power limit"
        if power_w < -self.max_discharge_power_w:
            power_w, limited_by = -self.max_discharge_power_w, "discharge power limit"
        if power_w > 0 and self.soc_percent >= self.max_soc_percent - 1e-9:
            power_w, limited_by = 0.0, "battery full"
        if power_w < 0 and self.soc_percent <= self.min_soc_percent + 1e-9:
            power_w, limited_by = 0.0, "battery empty (protection cut-off)"

        result = update_soc(
            capacity_wh=self.capacity_wh,
            initial_soc_percent=self.soc_percent,
            generated_power_w=max(power_w, 0.0),
            consumed_power_w=max(-power_w, 0.0),
            duration_s=duration_s,
            charge_efficiency=self.charge_efficiency,
            discharge_efficiency=self.discharge_efficiency,
            min_soc_percent=self.min_soc_percent,
            max_soc_percent=self.max_soc_percent,
        )
        if result.limited_by and duration_s > 0:
            # Only part of the step's energy fitted; scale the accepted power.
            achieved_soc = result.new_soc_percent - self.soc_percent
            wanted_soc = (result.stored_energy_change_wh / self.capacity_wh) * 100.0
            if abs(wanted_soc) > 1e-12:
                power_w *= max(0.0, achieved_soc / wanted_soc)
            limited_by = limited_by or result.limited_by
        self.soc_percent = result.new_soc_percent
        hours = duration_s / 3600.0
        if power_w >= 0:
            self.energy_charged_wh += power_w * hours
        else:
            self.energy_discharged_wh += -power_w * hours
        self.power_w = power_w
        self.voltage_v = terminal_voltage(self.ocv_v, power_w, self.internal_resistance_ohm)
        self.current_a = power_w / self.voltage_v if self.voltage_v > 0 else 0.0
        return BatteryStep(requested_power_w=requested, accepted_power_w=power_w, limited_by=limited_by)
