"""Electrical Power System (EPS) — power generation, distribution and balance.

The EPS connects the solar array, the battery and every load on the power bus.
Each simulation step it applies the fundamental power balance:

    Net Power = Generated Power − Consumed Power

* Net > 0 → the surplus charges the battery. Anything the battery cannot
  accept (full, or above its charge limit) is dissipated by the shunt regulator.
* Net < 0 → the battery discharges to cover the deficit. If the battery cannot
  (empty or above its discharge limit) the deficit is *unmet* — a brown-out.

Hardware protection: when the battery reaches its cut-off the EPS latches an
under-voltage condition and opens the payload load switch, independently of
firmware. This models the hardware protection found on real EPS boards.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hardware.battery import Battery


@dataclass
class PowerBalance:
    """Power flows during one step (all in watts)."""

    generated_w: float
    consumed_w: float
    net_w: float
    battery_w: float
    shunted_w: float
    unmet_w: float
    solar_exported_w: float

    @property
    def charging(self) -> bool:
        """True when the battery is being charged."""
        return self.battery_w > 1e-9


def compute_power_balance(generated_w: float, consumed_w: float) -> float:
    """Return net power (W): positive means surplus, negative means deficit."""
    return generated_w - consumed_w


@dataclass
class ElectricalPowerSystem:
    """EPS board: load bookkeeping, power balance and hardware protection."""

    board_power_w: float = 0.25
    undervoltage_latched: bool = False
    energy_generated_wh: float = 0.0
    energy_consumed_wh: float = 0.0
    energy_shunted_wh: float = 0.0
    last_balance: PowerBalance = field(
        default_factory=lambda: PowerBalance(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    )

    def distribute(self, generated_w: float, loads_w: dict[str, float], battery: Battery, duration_s: float) -> PowerBalance:
        """Balance generation against loads using the battery as the buffer."""
        consumed = sum(loads_w.values())
        net = compute_power_balance(generated_w, consumed)
        step = battery.apply_power(net, duration_s)
        accepted = step.accepted_power_w
        shunted = max(0.0, net - accepted) if net > 0 else 0.0
        unmet = max(0.0, accepted - net) if net < 0 else 0.0
        solar_exported = min(generated_w, consumed + max(accepted, 0.0))
        hours = duration_s / 3600.0
        self.energy_generated_wh += generated_w * hours
        self.energy_consumed_wh += consumed * hours
        self.energy_shunted_wh += shunted * hours
        if battery.soc_percent <= battery.min_soc_percent + 1e-6 and net < 0:
            self.undervoltage_latched = True
        elif self.undervoltage_latched and battery.soc_percent > battery.min_soc_percent + 5.0:
            self.undervoltage_latched = False
        self.last_balance = PowerBalance(generated_w, consumed, net, accepted, shunted, unmet, solar_exported)
        return self.last_balance
