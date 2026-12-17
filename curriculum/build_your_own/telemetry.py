"""Chapter 04 — Implement telemetry.

Telemetry = timestamped, numbered, structured measurements.
Run:  python3 telemetry.py
"""

import json

from drivers import FuelGaugeDriver, SimulatedAdapter, VoltageDriver
from hardware import Satellite


class TelemetryGenerator:
    def __init__(self, hw) -> None:
        self.hw = hw
        self.sequence = 0
        self.voltage, self.fuel = VoltageDriver(), FuelGaugeDriver()

    def housekeeping(self, time_s: float) -> dict:
        self.sequence += 1
        return {"type": "HK", "sequence": self.sequence, "sampled_at": time_s,
                "values": {"BATT_V": self.voltage.read(self.hw), "BATT_SOC": self.fuel.read(self.hw)}}


if __name__ == "__main__":
    sat = Satellite()
    tm = TelemetryGenerator(SimulatedAdapter(sat))
    for _ in range(3):
        sat.step(10)
        print(json.dumps(tm.housekeeping(sat.time_s)))
