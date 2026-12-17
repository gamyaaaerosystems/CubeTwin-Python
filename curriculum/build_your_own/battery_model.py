"""Chapter 09 — Develop a mathematical model.

Energy balance:  dE/dt = P_solar − P_load ;  SOC = E / C × 100.
Run:  python3 battery_model.py
"""

from twin import TwinParameters


def in_sunlight(params: TwinParameters, time_s: float) -> bool:
    return (time_s % params.orbit_s) < params.orbit_s - params.eclipse_s


def net_power(params: TwinParameters, time_s: float, payload_on: bool) -> float:
    generation = params.solar_power_w if in_sunlight(params, time_s) else 0.0
    load = params.base_load_w + (params.payload_power_w if payload_on else 0.0)
    return generation - load


def propagate_soc(params: TwinParameters, soc: float, time_s: float, dt_s: float, payload_on: bool) -> float:
    """One explicit-Euler step of the energy balance."""
    soc += net_power(params, time_s, payload_on) * dt_s / 3600 / params.capacity_wh * 100
    return min(100.0, max(0.0, soc))


if __name__ == "__main__":
    p = TwinParameters()
    soc, t = 75.0, 3300.0  # start of eclipse
    while t < 5400:
        soc = propagate_soc(p, soc, t, 10, payload_on=False)
        t += 10
    hand = 75.0 - p.base_load_w * 2100 / 3600 / p.capacity_wh * 100
    print(f"model after eclipse: {soc:.3f} %   hand calculation: {hand:.3f} %")
