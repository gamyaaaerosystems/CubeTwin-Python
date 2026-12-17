"""CubeTwin Teaching Protocol (CTP) — a simplified, educational packet protocol.

**This is not CCSDS.** Real spacecraft use standards such as CCSDS Space Packet
and TM/TC transfer frames. CTP keeps the same *ideas* — sync marker, header,
sequence counter, length field, payload and CRC — in a form a student can read
in one sitting.

Frame layout (big-endian)::

    offset size field
    0      2    sync marker 0x1A 0xCF
    2      1    protocol version (1)
    3      1    message type (1 TELEMETRY, 2 COMMAND, 3 ACK)
    4      1    source node id
    5      1    destination node id
    6      4    sequence number (unsigned 32-bit)
    10     8    timestamp, simulation seconds (IEEE-754 double)
    18     2    payload length N (bytes)
    20     N    payload: UTF-8 JSON object
    20+N   2    CRC-16/CCITT-FALSE over bytes 2 … 19+N

The receiver validates sync, version, length and CRC, then classifies the
sequence number (new, duplicate, out-of-order, gap) with
:class:`SequenceTracker`.
"""

from __future__ import annotations

import json
import struct
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Any, Optional

PROTOCOL_NAME = "CubeTwin Teaching Protocol (CTP)"
PROTOCOL_VERSION = 1
SYNC_MARKER = b"\x1a\xcf"
HEADER_FORMAT = ">2sBBBBIdH"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 20 bytes
CRC_SIZE = 2
MAX_PAYLOAD = 4096


class MessageType(IntEnum):
    """CTP message types."""

    TELEMETRY = 1
    COMMAND = 2
    ACK = 3


class NodeId(IntEnum):
    """Addresses of the nodes that exchange frames."""

    SATELLITE = 0x01
    GROUND_SEGMENT = 0x10
    DIGITAL_TWIN = 0x20
    APPLICATION = 0x30


NODE_NAMES = {
    NodeId.SATELLITE: "Satellite firmware",
    NodeId.GROUND_SEGMENT: "Ground segment",
    NodeId.DIGITAL_TWIN: "Digital Twin",
    NodeId.APPLICATION: "Ground application",
}


@dataclass
class Packet:
    """Decoded CTP packet."""

    msg_type: MessageType
    source: int
    destination: int
    sequence: int
    timestamp: float
    payload: dict[str, Any] = field(default_factory=dict)
    version: int = PROTOCOL_VERSION

    @property
    def command_id(self) -> Optional[str]:
        """Command identifier carried by COMMAND and ACK packets."""
        value = self.payload.get("command_id")
        return str(value) if value is not None else None

    def to_display_dict(self) -> dict[str, Any]:
        """Readable representation for the packet inspector."""
        return {
            "protocol": PROTOCOL_NAME,
            "version": self.version,
            "message_type": MessageType(self.msg_type).name,
            "source": _node_label(self.source),
            "destination": _node_label(self.destination),
            "sequence": self.sequence,
            "timestamp_s": round(self.timestamp, 3),
            "command_id": self.command_id,
            "payload": self.payload,
        }


def _node_label(node: int) -> str:
    try:
        return f"{NODE_NAMES[NodeId(node)]} (0x{node:02X})"
    except ValueError:
        return f"Unknown node (0x{node:02X})"


class FrameError(Exception):
    """Base class of all frame validation failures."""

    reason = "INVALID"


class SyncError(FrameError):
    """Frame does not start with the sync marker."""

    reason = "BAD_SYNC"


class VersionError(FrameError):
    """Unsupported protocol version."""

    reason = "BAD_VERSION"


class LengthError(FrameError):
    """Frame shorter or longer than its length field says."""

    reason = "BAD_LENGTH"


class ChecksumError(FrameError):
    """CRC mismatch — the frame was corrupted in transit."""

    reason = "CRC_MISMATCH"


class PayloadError(FrameError):
    """Payload is not a valid UTF-8 JSON object or message type is unknown."""

    reason = "BAD_PAYLOAD"


def crc16_ccitt(data: bytes, initial: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (polynomial 0x1021, initial 0xFFFF), bit by bit.

    A cyclic redundancy check treats the bytes as a long binary polynomial and
    keeps the remainder of dividing it by a generator polynomial. Any single
    flipped bit (and every burst error up to 16 bits) changes the remainder.

    Standard check value: ``crc16_ccitt(b"123456789") == 0x29B1``.
    """
    crc = initial
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(packet: Packet) -> bytes:
    """Serialise a :class:`Packet` into CTP frame bytes."""
    body = json.dumps(packet.payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(body) > MAX_PAYLOAD:
        raise PayloadError(f"payload too large ({len(body)} bytes > {MAX_PAYLOAD})")
    header = struct.pack(
        HEADER_FORMAT,
        SYNC_MARKER,
        packet.version,
        int(packet.msg_type),
        int(packet.source),
        int(packet.destination),
        packet.sequence & 0xFFFFFFFF,
        float(packet.timestamp),
        len(body),
    )
    protected = header[2:] + body
    return header + body + struct.pack(">H", crc16_ccitt(protected))


def decode_frame(frame: bytes) -> Packet:
    """Validate and deserialise CTP frame bytes.

    Raises:
        SyncError, VersionError, LengthError, ChecksumError, PayloadError.
    """
    if len(frame) < HEADER_SIZE + CRC_SIZE:
        raise LengthError(f"frame too short ({len(frame)} bytes)")
    if frame[:2] != SYNC_MARKER:
        raise SyncError(f"expected sync 1ACF, got {frame[:2].hex().upper()}")
    _, version, msg_type, source, destination, sequence, timestamp, length = struct.unpack(
        HEADER_FORMAT, frame[:HEADER_SIZE]
    )
    if len(frame) != HEADER_SIZE + length + CRC_SIZE:
        raise LengthError(f"length field says {length} payload bytes; frame holds {len(frame) - HEADER_SIZE - CRC_SIZE}")
    (received_crc,) = struct.unpack(">H", frame[-CRC_SIZE:])
    computed_crc = crc16_ccitt(frame[2:-CRC_SIZE])
    if received_crc != computed_crc:
        raise ChecksumError(f"CRC received 0x{received_crc:04X} ≠ computed 0x{computed_crc:04X}")
    if version != PROTOCOL_VERSION:
        raise VersionError(f"unsupported version {version}")
    try:
        message_type = MessageType(msg_type)
    except ValueError as exc:
        raise PayloadError(f"unknown message type {msg_type}") from exc
    try:
        payload = json.loads(frame[HEADER_SIZE:HEADER_SIZE + length].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"payload is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    return Packet(message_type, source, destination, sequence, timestamp, payload, version)


def hex_dump(data: bytes, width: int = 16) -> str:
    """Classic offset / hex / ASCII dump of a byte string."""
    lines = []
    for offset in range(0, len(data), width):
        chunk = data[offset:offset + width]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{offset:04X}  {hex_part:<{width * 3}} {text}")
    return "\n".join(lines)


def describe_frame_layout(frame: bytes) -> list[tuple[str, int, int, str]]:
    """List (field, offset, size, hex) rows describing the frame structure."""
    if len(frame) < HEADER_SIZE + CRC_SIZE:
        return [("raw bytes", 0, len(frame), frame.hex(" ").upper())]
    length = struct.unpack(">H", frame[18:20])[0]
    layout = [
        ("sync marker", 0, 2), ("version", 2, 1), ("message type", 3, 1), ("source", 4, 1),
        ("destination", 5, 1), ("sequence", 6, 4), ("timestamp", 10, 8), ("payload length", 18, 2),
        ("payload (JSON)", 20, min(length, max(0, len(frame) - 22))), ("CRC-16", len(frame) - 2, 2),
    ]
    rows = []
    for name, offset, size in layout:
        chunk = frame[offset:offset + size]
        shown = chunk[:12].hex(" ").upper() + (" …" if size > 12 else "")
        rows.append((name, offset, size, shown))
    return rows


class SequenceStatus(Enum):
    """Classification of a received sequence number."""

    FIRST = "FIRST"
    IN_ORDER = "IN_ORDER"
    GAP = "GAP"
    DUPLICATE = "DUPLICATE"
    OUT_OF_ORDER = "OUT_OF_ORDER"


@dataclass
class SequenceResult:
    """Outcome of :meth:`SequenceTracker.classify`."""

    status: SequenceStatus
    missing: int = 0


class SequenceTracker:
    """Detects duplicates, out-of-order packets and gaps from sequence numbers."""

    def __init__(self, window: int = 512) -> None:
        self.highest: Optional[int] = None
        self._seen: deque[int] = deque(maxlen=window)
        self._seen_set: set[int] = set()
        self.duplicates = 0
        self.out_of_order = 0
        self.missing_total = 0

    def _remember(self, sequence: int) -> None:
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(sequence)
        self._seen_set.add(sequence)

    def classify(self, sequence: int) -> SequenceResult:
        """Classify ``sequence`` and remember it."""
        if sequence in self._seen_set:
            self.duplicates += 1
            return SequenceResult(SequenceStatus.DUPLICATE)
        self._remember(sequence)
        if self.highest is None:
            self.highest = sequence
            return SequenceResult(SequenceStatus.FIRST)
        if sequence < self.highest:
            self.out_of_order += 1
            self.missing_total = max(0, self.missing_total - 1)  # a "missing" packet arrived late
            return SequenceResult(SequenceStatus.OUT_OF_ORDER)
        missing = sequence - self.highest - 1
        self.highest = sequence
        if missing > 0:
            self.missing_total += missing
            return SequenceResult(SequenceStatus.GAP, missing)
        return SequenceResult(SequenceStatus.IN_ORDER)

    def reset(self) -> None:
        """Forget all history (e.g. after a firmware reboot resets counters)."""
        self.__init__(self._seen.maxlen or 512)
