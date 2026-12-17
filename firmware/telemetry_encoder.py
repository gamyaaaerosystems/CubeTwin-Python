"""Telemetry encoder — packs measurements and status into downlink frames.

Telemetry is the satellite's report about itself. The encoder:

1. takes validated measurements (engineering units + quality flags) and the
   firmware status (mode, payload, sampling period, uptime ...),
2. builds a structured, timestamped JSON body,
3. wraps it into a CTP packet with the next downlink sequence number, and
4. serialises it to bytes with a CRC (:func:`communication.protocol.encode_frame`).

The downlink sequence counter is kept in "retained memory" so it survives a
firmware reset; otherwise the ground would see the counter jump backwards and
misclassify fresh packets as out-of-order.
"""

from __future__ import annotations

from typing import Any

from communication.protocol import MessageType, NodeId, Packet, encode_frame
from firmware.device_drivers import Measurement

TELEMETRY_KIND = "HOUSEKEEPING"


class TelemetryEncoder:
    """Builds telemetry and acknowledgement packets for the downlink."""

    def __init__(self) -> None:
        self.sequence = 0
        self.frames_encoded = 0

    @staticmethod
    def build_housekeeping(measurements: dict[str, Measurement], status: dict[str, Any], sampled_at: float) -> dict[str, Any]:
        """Create the JSON-ready telemetry body."""
        channels = {}
        for channel, m in measurements.items():
            channels[channel] = {
                "value": None if m.value is None else round(m.value, 4),
                "unit": m.unit,
                "quality": m.quality.value,
                "raw": m.raw,
            }
        return {"kind": TELEMETRY_KIND, "sampled_at": round(sampled_at, 3), "channels": channels, "status": dict(status)}

    def next_packet(self, msg_type: MessageType, body: dict[str, Any], timestamp: float) -> Packet:
        """Wrap a body into a packet with the next sequence number."""
        packet = Packet(msg_type, int(NodeId.SATELLITE), int(NodeId.GROUND_SEGMENT), self.sequence, timestamp, body)
        self.sequence += 1
        return packet

    def encode(self, packet: Packet) -> bytes:
        """Serialise a packet to frame bytes (header + JSON + CRC)."""
        self.frames_encoded += 1
        return encode_frame(packet)
