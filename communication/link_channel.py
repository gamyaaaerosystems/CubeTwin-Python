"""Simulated radio link — packet-level model of a satellite communication channel.

Between a satellite and a ground station, frames can be delayed, lost,
corrupted, duplicated or arrive out of order, and contact can disappear
entirely (the satellite is below the horizon). :class:`SimulatedLink` models
these effects **at packet level** with seeded randomness so experiments are
reproducible:

========================  ====================================================
Effect                    Model
========================  ====================================================
link disconnected         every frame is dropped
latency                   delivery time = send time + latency
packet loss               frame dropped with probability p_loss
corruption                one random byte XOR-flipped with probability p_corr
duplication               frame delivered twice with probability p_dup
out-of-order              frame delayed by an extra ``reorder_delay_s``
========================  ====================================================

After the channel effects, due frames pass through a :class:`Transport`
(in-process queue or localhost socket) to the receiver.

Not modelled: RF propagation, Doppler, modulation, bit-error statistics,
forward error correction or ground-station visibility geometry.
"""

from __future__ import annotations

import itertools
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from communication.protocol import Packet
from communication.transport import InProcessTransport, Transport
from simulation.event_bus import EventBus, EventStatus, Layer


@dataclass
class LinkFaults:
    """Communication conditions the student can change."""

    connected: bool = True
    latency_s: float = 0.5
    loss_probability: float = 0.0
    corruption_probability: float = 0.0
    duplicate_probability: float = 0.0
    reorder_probability: float = 0.0
    reorder_delay_s: float = 8.0

    def describe(self) -> list[str]:
        """Active impairments as short phrases."""
        items = []
        if not self.connected:
            items.append("link disconnected")
        if self.loss_probability > 0:
            items.append(f"loss {self.loss_probability:.0%}")
        if self.corruption_probability > 0:
            items.append(f"corruption {self.corruption_probability:.0%}")
        if self.duplicate_probability > 0:
            items.append(f"duplicate {self.duplicate_probability:.0%}")
        if self.reorder_probability > 0:
            items.append(f"reorder {self.reorder_probability:.0%}")
        return items


@dataclass
class PacketTrace:
    """Life story of one frame on the link (used by the Communication Explorer)."""

    trace_id: int
    direction: str
    kind: str  # TELEMETRY, COMMAND, ACK
    sequence: int
    command_id: Optional[str]
    sent_at: float
    deliver_at: Optional[float]
    frame: bytes
    packet: Packet
    fate: str = "IN_FLIGHT"  # IN_FLIGHT, DELIVERED, DROPPED, LINK_DOWN
    corrupted: bool = False
    duplicate_copy: bool = False
    reordered: bool = False
    delivered_at: Optional[float] = None
    receiver_verdict: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class LinkStatistics:
    """Counters shown in the UI."""

    sent: int = 0
    delivered: int = 0
    dropped: int = 0
    corrupted: int = 0
    duplicated: int = 0
    reordered: int = 0
    link_down_drops: int = 0
    bytes_sent: int = 0


class SimulatedLink:
    """One direction of a satellite radio link."""

    _trace_ids = itertools.count(1)

    def __init__(
        self,
        direction: str,
        faults: Optional[LinkFaults] = None,
        rng: Optional[random.Random] = None,
        transport: Optional[Transport] = None,
        bus: Optional[EventBus] = None,
        trace_length: int = 400,
    ) -> None:
        self.direction = direction
        self.layer = Layer.DOWNLINK if direction == "DOWNLINK" else Layer.UPLINK
        self.faults = faults or LinkFaults()
        self.rng = rng or random.Random(0)
        self.transport = transport or InProcessTransport()
        self.bus = bus or EventBus()
        self.stats = LinkStatistics()
        self.traces: deque[PacketTrace] = deque(maxlen=trace_length)
        self._in_flight: list[PacketTrace] = []
        self._awaiting_transport: deque[PacketTrace] = deque()
        self._module = "communication/downlink.py" if direction == "DOWNLINK" else "communication/uplink.py"

    # ---------------------------------------------------------------- sending
    def transmit(self, frame: bytes, packet: Packet, now: float) -> PacketTrace:
        """Accept a frame for transmission at simulation time ``now``."""
        kind = packet.msg_type.name
        trace = PacketTrace(
            trace_id=next(self._trace_ids), direction=self.direction, kind=kind,
            sequence=packet.sequence, command_id=packet.command_id, sent_at=now,
            deliver_at=None, frame=frame, packet=packet,
        )
        self.stats.sent += 1
        self.stats.bytes_sent += len(frame)
        self.traces.append(trace)
        ref = packet.command_id or f"seq {packet.sequence}"
        f = self.faults
        if not f.connected:
            trace.fate = "LINK_DOWN"
            trace.notes.append("Link disconnected: frame never reached the other side.")
            self.stats.link_down_drops += 1
            self._event("FRAME_LOST", f"{kind} frame lost — link disconnected", EventStatus.ERROR, ref)
            return trace
        if self.rng.random() < f.loss_probability:
            trace.fate = "DROPPED"
            trace.notes.append(f"Random packet loss (p = {f.loss_probability:.2f}).")
            self.stats.dropped += 1
            self._event("FRAME_DROPPED", f"{kind} frame dropped by channel", EventStatus.WARNING, ref)
            return trace
        if self.rng.random() < f.corruption_probability and len(frame) > 4:
            position = self.rng.randrange(2, len(frame))
            mask = 1 << self.rng.randrange(8)
            corrupted = bytearray(frame)
            corrupted[position] ^= mask
            trace.frame = bytes(corrupted)
            trace.corrupted = True
            trace.notes.append(f"Bit flipped at byte {position} (mask 0x{mask:02X}).")
            self.stats.corrupted += 1
        delay = max(0.0, f.latency_s)
        if self.rng.random() < f.reorder_probability:
            delay += f.reorder_delay_s
            trace.reordered = True
            trace.notes.append(f"Held back {f.reorder_delay_s:.0f} s → will arrive out of order.")
            self.stats.reordered += 1
        trace.deliver_at = now + delay
        self._in_flight.append(trace)
        status = EventStatus.WARNING if trace.corrupted else EventStatus.OK
        detail = " (corrupted)" if trace.corrupted else ""
        self._event("FRAME_TRANSMITTED", f"{kind} frame {len(frame)} B transmitted{detail}", status, ref,
                    outputs=f"deliver at {trace.deliver_at:.1f} s")
        if self.rng.random() < f.duplicate_probability:
            copy = PacketTrace(
                trace_id=next(self._trace_ids), direction=self.direction, kind=kind,
                sequence=packet.sequence, command_id=packet.command_id, sent_at=now,
                deliver_at=trace.deliver_at + 0.001, frame=trace.frame, packet=packet,
                corrupted=trace.corrupted, duplicate_copy=True,
            )
            copy.notes.append("Duplicate copy created by the channel.")
            self.stats.duplicated += 1
            self.traces.append(copy)
            self._in_flight.append(copy)
        return trace

    # --------------------------------------------------------------- delivery
    def deliver_due(self, now: float) -> list[tuple[bytes, PacketTrace]]:
        """Push frames whose delivery time has come through the transport."""
        due = [t for t in self._in_flight if t.deliver_at is not None and t.deliver_at <= now + 1e-9]
        if not due:
            return self._collect_from_transport(now)
        due.sort(key=lambda t: (t.deliver_at, t.trace_id))
        self._in_flight = [t for t in self._in_flight if t not in due]
        for trace in due:
            self.transport.send(trace.frame)
            self._awaiting_transport.append(trace)
        return self._collect_from_transport(now)

    def _collect_from_transport(self, now: float) -> list[tuple[bytes, PacketTrace]]:
        """Match frames coming out of the transport with their traces (FIFO order)."""
        if not self._awaiting_transport:
            return []
        received = self.transport.receive()
        results: list[tuple[bytes, PacketTrace]] = []
        # Transports preserve order, so frames come out in the order they went in.
        for frame in received:
            if not self._awaiting_transport:
                break
            trace = self._awaiting_transport.popleft()
            trace.fate = "DELIVERED"
            trace.delivered_at = now
            self.stats.delivered += 1
            results.append((frame, trace))
        for trace in self._awaiting_transport:
            if not trace.notes or "socket buffer" not in trace.notes[-1]:
                trace.notes.append("Bytes still in the socket buffer; delivered on a later step.")
        return results

    def poll_transport(self, now: float) -> list[tuple[bytes, PacketTrace]]:
        """Collect frames that a socket transport delivered late."""
        return self._collect_from_transport(now)

    @property
    def in_flight(self) -> list[PacketTrace]:
        """Frames currently travelling on the link."""
        return list(self._in_flight)

    def set_transport(self, transport: Transport) -> None:
        """Swap the underlying transport (closing the previous one)."""
        old = self.transport
        # Frames already inside the old transport are re-sent through the new one.
        pending = list(self._awaiting_transport)
        self._awaiting_transport.clear()
        self.transport = transport
        old.close()
        for trace in pending:
            self.transport.send(trace.frame)
            self._awaiting_transport.append(trace)

    def close(self) -> None:
        """Release transport resources."""
        self.transport.close()

    def _event(self, event_type: str, summary: str, status: EventStatus, ref: str, outputs: str = "") -> None:
        self.bus.publish(self.layer, self._module, f"{type(self).__name__}.transmit", event_type, summary,
                         status, ref, outputs=outputs)


@dataclass
class ReceivedFrame:
    """A frame after receiver-side validation.

    ``verdict`` is one of: ACCEPTED, GAP_DETECTED (accepted, earlier frames
    missing), OUT_OF_ORDER (valid but older than the newest), DUPLICATE,
    CORRUPTED (CRC failure) or INVALID (other framing error).
    """

    frame: bytes
    trace: Optional[PacketTrace]
    received_at: float
    verdict: str
    packet: Optional[Packet] = None
    error: str = ""
    missing: int = 0

    @property
    def usable(self) -> bool:
        """True when the packet decoded and is not a duplicate."""
        return self.packet is not None and self.verdict in ("ACCEPTED", "GAP_DETECTED", "OUT_OF_ORDER")


class FrameReceiver:
    """Receiver front-end: decode, CRC check and sequence classification."""

    def __init__(self, name: str, layer: Layer, module: str, bus: Optional[EventBus] = None) -> None:
        from communication.protocol import SequenceTracker  # local import keeps module graph simple

        self.name = name
        self.layer = layer
        self.module = module
        self.bus = bus or EventBus()
        self.tracker = SequenceTracker()
        self.counts: dict[str, int] = {}

    def receive(self, frame: bytes, trace: Optional[PacketTrace], now: float) -> ReceivedFrame:
        """Validate one frame and return a :class:`ReceivedFrame`."""
        from communication.protocol import FrameError, SequenceStatus, decode_frame

        try:
            packet = decode_frame(frame)
        except FrameError as exc:
            verdict = "CORRUPTED" if exc.reason == "CRC_MISMATCH" else "INVALID"
            result = ReceivedFrame(frame, trace, now, verdict, None, f"{exc.reason}: {exc}")
            self._finish(result, EventStatus.ERROR, f"Frame rejected — {exc.reason}", "?")
            return result
        seq = self.tracker.classify(packet.sequence)
        ref = packet.command_id or f"seq {packet.sequence}"
        if seq.status is SequenceStatus.DUPLICATE:
            result = ReceivedFrame(frame, trace, now, "DUPLICATE", packet, "sequence already received")
            self._finish(result, EventStatus.WARNING, f"Duplicate {packet.msg_type.name} seq {packet.sequence} ignored", ref)
        elif seq.status is SequenceStatus.OUT_OF_ORDER:
            result = ReceivedFrame(frame, trace, now, "OUT_OF_ORDER", packet, "older than newest received")
            self._finish(result, EventStatus.WARNING, f"Out-of-order {packet.msg_type.name} seq {packet.sequence}", ref)
        elif seq.status is SequenceStatus.GAP:
            result = ReceivedFrame(frame, trace, now, "GAP_DETECTED", packet, missing=seq.missing)
            self._finish(result, EventStatus.WARNING,
                         f"{packet.msg_type.name} seq {packet.sequence} valid; {seq.missing} earlier frame(s) missing", ref)
        else:
            result = ReceivedFrame(frame, trace, now, "ACCEPTED", packet)
            self._finish(result, EventStatus.OK, f"{packet.msg_type.name} seq {packet.sequence} valid (CRC OK)", ref)
        return result

    def _finish(self, result: ReceivedFrame, status: EventStatus, summary: str, ref: str) -> None:
        self.counts[result.verdict] = self.counts.get(result.verdict, 0) + 1
        if result.trace is not None:
            result.trace.receiver_verdict = result.verdict
        self.bus.publish(self.layer, self.module, f"{type(self).__name__}.receive", "FRAME_RECEIVED",
                         f"{self.name}: {summary}", status, ref)
