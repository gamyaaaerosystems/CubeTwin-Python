"""Chapter 06 — Build application software.

A ground application that displays status and sends only supported, validated
commands. The satellite side still has the final say.  Run:  python3 ground.py
"""

from drivers import SimulatedAdapter
from hardware import Satellite
from link import Receiver, encode
from telemetry import TelemetryGenerator

SUPPORTED_COMMANDS = {"PAYLOAD_ON", "PAYLOAD_OFF"}


class OnboardCommandHandler:
    """Tiny firmware command handler: validates again on board."""

    def __init__(self, satellite: Satellite) -> None:
        self.satellite = satellite

    def execute(self, command: str) -> str:
        if command == "PAYLOAD_ON":
            if self.satellite.battery.soc_percent < 40:
                return "REJECTED: SOC below 40 %"
            self.satellite.payload.on = True
            return "EXECUTED"
        if command == "PAYLOAD_OFF":
            self.satellite.payload.on = False
            return "EXECUTED"
        return "REJECTED: unknown command"


class GroundApp:
    def __init__(self) -> None:
        self.receiver = Receiver()
        self.latest = None

    def receive(self, frame: bytes) -> None:
        verdict, packet = self.receiver.accept(frame)
        if packet:
            self.latest = packet

    def display(self, now: float) -> str:
        if not self.latest:
            return "no telemetry yet"
        age = now - self.latest["sampled_at"]
        v = self.latest["values"]
        return f"SOC {v['BATT_SOC']:.2f} %  V {v['BATT_V']:.3f} V  (data age {age:.0f} s)"

    @staticmethod
    def validate(command: str) -> bool:
        return command in SUPPORTED_COMMANDS


if __name__ == "__main__":
    sat = Satellite()
    tm, app, obc = TelemetryGenerator(SimulatedAdapter(sat)), GroundApp(), OnboardCommandHandler(sat)
    for _ in range(5):
        sat.step(10)
        app.receive(encode(tm.housekeeping(sat.time_s)))
    print(app.display(sat.time_s))
    for cmd in ("PAYLOAD_ON", "SELF_DESTRUCT"):
        print(cmd, "→", obc.execute(cmd) if app.validate(cmd) else "refused by ground: not supported")
