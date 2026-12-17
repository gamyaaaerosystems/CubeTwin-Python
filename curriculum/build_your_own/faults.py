"""Chapter 12 — Introduce faults.

Inject an unexpected load and then a sensor bias; the twin detects both from
residuals between measurements and its model.  Run:  python3 faults.py
"""

from collections import deque

from drivers import SimulatedAdapter
from hardware import Satellite
from synchronization import ingest
from telemetry import TelemetryGenerator
from twin import DigitalTwin

DRIFT_THRESHOLD = 0.03  # % — average residual over the last 6 packets (slow faults)
JUMP_THRESHOLD = 0.5    # % — a single residual (sudden faults)


class BiasedAdapter(SimulatedAdapter):
    """Fault injection at the interface: the fuel gauge can be made to read too high."""

    bias_counts = 0

    def read_register(self, device: str):
        raw = super().read_register(device)
        return raw + self.bias_counts if device == "FUEL_GAUGE" and raw is not None else raw


if __name__ == "__main__":
    sat, twin = Satellite(), DigitalTwin()
    adapter = BiasedAdapter(sat)
    tm = TelemetryGenerator(adapter)
    recent = deque(maxlen=6)
    found_drift = False
    for step in range(200):
        if step == 30:
            sat.BASE_LOAD_W = 6.0  # a stuck-on heater the twin does not know about
            print(f"t={sat.time_s:.0f} s: unexpected 3 W load injected")
        if step == 120:
            adapter.bias_counts = 200  # fuel gauge now reads +2 %
            print(f"t={sat.time_s:.0f} s: fuel-gauge bias injected")
        sat.step(10)
        residual = ingest(twin, tm.housekeeping(sat.time_s))
        recent.append(residual)
        average = sum(recent) / len(recent)
        if not found_drift and len(recent) == recent.maxlen and abs(average) > DRIFT_THRESHOLD:
            print(f"t={sat.time_s:.0f} s ANOMALY (slow): mean residual {average:+.3f} % — unexpected power use?")
            found_drift = True
        if abs(residual) > JUMP_THRESHOLD:
            print(f"t={sat.time_s:.0f} s ANOMALY (jump): residual {residual:+.3f} % — sensor fault?")
            break
