"""Chapter 13 — Validate the Digital Twin.

Store predictions, then compare them with measurements that arrive later.
Run:  python3 validation.py
"""

import math

from drivers import SimulatedAdapter
from hardware import Satellite
from prediction import forecast
from synchronization import ingest
from telemetry import TelemetryGenerator
from twin import DigitalTwin

if __name__ == "__main__":
    sat, twin = Satellite(), DigitalTwin()
    tm = TelemetryGenerator(SimulatedAdapter(sat))
    pending, errors = [], []
    for step in range(600):
        sat.step(10)
        packet = tm.housekeeping(sat.time_s)
        ingest(twin, packet)
        for made_for, predicted in [p for p in pending if p[0] <= sat.time_s]:
            errors.append(packet["values"]["BATT_SOC"] - predicted)
            pending.remove((made_for, predicted))
        if step % 30 == 0:
            _low, end, _ = forecast(twin, 300)
            pending.append((sat.time_s + 300, end))
    rms = math.sqrt(sum(e * e for e in errors) / len(errors))
    print(f"{len(errors)} predictions validated, RMS error {rms:.3f} %, worst {max(map(abs, errors)):.3f} %")
