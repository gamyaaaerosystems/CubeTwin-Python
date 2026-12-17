"""Uplink — ground → satellite path for telecommands.

Data flow::

    User command → Application software → (Digital Twin, if enabled)
        → build_command_packet() → CTP frame → UplinkChannel
        → OnboardCommandReceiver (CRC, sequence) → Firmware command handler
        → hardware action → acknowledgement on the downlink

Sending a command is **not** proof that it executed. The ground only knows a
command took effect after the firmware's acknowledgement *and* subsequent
telemetry confirm the new state (see :mod:`software.command_service`).
"""

from __future__ import annotations

import random
from typing import Any, Optional

from communication.icd import CommandCode
from communication.link_channel import FrameReceiver, LinkFaults, SimulatedLink
from communication.protocol import MessageType, NodeId, Packet
from communication.transport import Transport
from simulation.event_bus import EventBus, Layer


class UplinkChannel(SimulatedLink):
    """Ground-to-satellite radio link (packet-level simulation)."""

    def __init__(
        self,
        faults: Optional[LinkFaults] = None,
        rng: Optional[random.Random] = None,
        transport: Optional[Transport] = None,
        bus: Optional[EventBus] = None,
    ) -> None:
        super().__init__("UPLINK", faults, rng, transport, bus)


class OnboardCommandReceiver(FrameReceiver):
    """Satellite radio front-end that validates every uplinked frame."""

    def __init__(self, bus: Optional[EventBus] = None) -> None:
        super().__init__("Onboard receiver", Layer.UPLINK, "communication/uplink.py", bus)


def build_command_packet(
    code: CommandCode,
    params: dict[str, Any],
    command_id: str,
    sequence: int,
    timestamp: float,
    source: NodeId = NodeId.GROUND_SEGMENT,
) -> Packet:
    """Create a COMMAND packet addressed to the satellite."""
    return Packet(
        msg_type=MessageType.COMMAND,
        source=int(source),
        destination=int(NodeId.SATELLITE),
        sequence=sequence,
        timestamp=timestamp,
        payload={"command_id": command_id, "code": code.value, "params": dict(params)},
    )
