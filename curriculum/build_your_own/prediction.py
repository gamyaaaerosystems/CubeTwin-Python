"""Chapter 11 — Introduce prediction.

Copy the twin's state and run the model forward: minimum SOC over the next
orbit and the time until a threshold is crossed.  Run:  python3 prediction.py
"""

import copy
from typing import Optional

from battery_model import propagate_soc
from twin import DigitalTwin


def forecast(twin: DigitalTwin, horizon_s: float, payload_on: Optional[bool] = None, threshold: float = 30.0):
    state = copy.deepcopy(twin.state)  # never modify the twin itself
    payload = state.payload_on if payload_on is None else payload_on
    t, soc, minimum, crossing = state.time_s, state.soc_percent, state.soc_percent, None
    while t < state.time_s + horizon_s:
        soc = propagate_soc(twin.params, soc, t, 10, payload)
        t += 10
        minimum = min(minimum, soc)
        if crossing is None and soc < threshold:
            crossing = t - state.time_s
    return minimum, soc, crossing


if __name__ == "__main__":
    twin = DigitalTwin()
    twin.state.time_s, twin.state.soc_percent, twin.state.synchronized = 3300.0, 45.0, True  # eclipse starts
    for payload in (False, True):
        low, end, crossing = forecast(twin, 5400, payload)
        print(f"payload {'on ' if payload else 'off'}: min {low:.1f} %, end {end:.1f} %, "
              f"30 % reached {'after %.0f min' % (crossing / 60) if crossing else 'never'}")
    print("twin unchanged:", twin.describe())
