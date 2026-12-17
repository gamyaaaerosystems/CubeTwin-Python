"""Chapter 08 — Introduce a Digital Twin.

The twin is an *independent* virtual representation: its own state, its own
parameters (which may be wrong!) and no access to the hardware objects.
Run:  python3 twin.py
"""

from dataclasses import dataclass, field


@dataclass
class TwinParameters:
    """What the twin *believes* about the satellite (from datasheets and tests)."""

    capacity_wh: float = 30.0
    solar_power_w: float = 14.0
    base_load_w: float = 3.0
    payload_power_w: float = 5.0
    orbit_s: float = 5400.0
    eclipse_s: float = 2100.0


@dataclass
class TwinState:
    time_s: float = 0.0
    soc_percent: float = 50.0  # unknown until the first telemetry arrives
    payload_on: bool = False
    synchronized: bool = False


@dataclass
class DigitalTwin:
    params: TwinParameters = field(default_factory=TwinParameters)
    state: TwinState = field(default_factory=TwinState)

    def describe(self) -> str:
        s = self.state
        return (f"twin @ t={s.time_s:.0f} s: SOC {s.soc_percent:.2f} %, payload {'on' if s.payload_on else 'off'}, "
                f"{'synchronized' if s.synchronized else 'NOT synchronized (design model only)'}")


if __name__ == "__main__":
    twin = DigitalTwin()
    print(twin.describe())
    print("The twin owns a copy of the state. It cannot read the battery object — only telemetry.")
