"""Chapter 07 — Understand the limitations of traditional monitoring.

During loss of signal a traditional display freezes on the last packet: no
prediction, no model, no idea of the present state.  Run:  python3 traditional_monitor.py
"""

from drivers import SimulatedAdapter
from ground import GroundApp
from hardware import Satellite
from link import encode
from telemetry import TelemetryGenerator

if __name__ == "__main__":
    sat = Satellite()
    sat.time_s = 3300  # just before eclipse
    tm, app = TelemetryGenerator(SimulatedAdapter(sat)), GroundApp()
    for _ in range(6):
        sat.step(10)
        app.receive(encode(tm.housekeeping(sat.time_s)))
    for _ in range(120):  # 20 minutes of loss of signal: frames are never delivered
        sat.step(10)
    print("Ground shows: ", app.display(sat.time_s))
    print(f"Truth:         SOC {sat.battery.soc_percent:.2f} %  (in sunlight: {sat.in_sunlight})")
    print("The display is", round(app.latest["values"]["BATT_SOC"] - sat.battery.soc_percent, 2), "% wrong and does not know it.")
