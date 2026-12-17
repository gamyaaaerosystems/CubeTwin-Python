"""Chapter 10 — Synchronize physical and virtual states.

Between packets the twin propagates its model; when a packet arrives it
corrects towards the measurement (a simple observer with gain K) and records
how old the data is.  Run:  python3 synchronization.py
"""

from battery_model import propagate_soc
from twin import DigitalTwin

GAIN = 0.5


def advance(twin: DigitalTwin, now: float) -> None:
    s = twin.state
    while s.time_s + 1e-9 < now:
        dt = min(10.0, now - s.time_s)
        s.soc_percent = propagate_soc(twin.params, s.soc_percent, s.time_s, dt, s.payload_on)
        s.time_s += dt


def ingest(twin: DigitalTwin, packet: dict) -> float:
    """Apply one telemetry packet. Returns the residual (measured − model)."""
    advance(twin, packet["sampled_at"])
    measured = packet["values"]["BATT_SOC"]
    if not twin.state.synchronized:
        twin.state.soc_percent, twin.state.synchronized = measured, True
        return 0.0
    residual = measured - twin.state.soc_percent
    twin.state.soc_percent += GAIN * residual
    return residual


def data_age(packet: dict, now: float) -> float:
    return now - packet["sampled_at"]


if __name__ == "__main__":
    from drivers import SimulatedAdapter
    from hardware import Satellite
    from telemetry import TelemetryGenerator

    sat, twin = Satellite(), DigitalTwin()
    tm = TelemetryGenerator(SimulatedAdapter(sat))
    for _ in range(30):
        sat.step(10)
        residual = ingest(twin, tm.housekeeping(sat.time_s))
    print(twin.describe())
    print(f"truth SOC {sat.battery.soc_percent:.3f} %, last residual {residual:+.4f} %")
