"""Downlink — satellite → ground path for telemetry and acknowledgements.

Data flow::

    Hardware measurement → Firmware driver → Telemetry encoder → CTP frame
        → DownlinkChannel (latency, loss, corruption ...) → Transport
        → GroundSegmentReceiver (CRC, sequence checks)
        → Digital Twin (Digital Twin architecture) or Ground software (Traditional)

The *ground segment receiver* is the radio front-end of the ground station. It
validates frames before anybody uses them. Which component consumes the valid
packets is decided by the active architecture in :mod:`simulation.engine`.
"""

from __future__ import annotations

import random
from typing import Optional

from communication.link_channel import FrameReceiver, LinkFaults, SimulatedLink
from communication.transport import Transport
from simulation.event_bus import EventBus, Layer


class DownlinkChannel(SimulatedLink):
    """Satellite-to-ground radio link (packet-level simulation)."""

    def __init__(
        self,
        faults: Optional[LinkFaults] = None,
        rng: Optional[random.Random] = None,
        transport: Optional[Transport] = None,
        bus: Optional[EventBus] = None,
    ) -> None:
        super().__init__("DOWNLINK", faults, rng, transport, bus)


class GroundSegmentReceiver(FrameReceiver):
    """Ground-station front-end that validates every downlinked frame."""

    def __init__(self, bus: Optional[EventBus] = None) -> None:
        super().__init__("Ground segment receiver", Layer.DOWNLINK, "communication/downlink.py", bus)
