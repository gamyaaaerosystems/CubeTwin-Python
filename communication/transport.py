"""Transports — how frame bytes physically move from one software component to another.

Two learning transports are provided:

1. :class:`InProcessTransport` — a simple in-memory queue. Sender and receiver
   are objects in the same Python process. Easiest to understand and fully
   deterministic.

2. :class:`LocalSocketTransport` — a real TCP connection over the operating
   system's loopback interface (127.0.0.1). Bytes leave Python, pass through
   the OS network stack and come back. TCP is a **byte stream**: it does not
   preserve message boundaries, so each frame is prefixed with a 4-byte length
   (this is called *framing*). Both socket ends live in this process; run
   ``python3 -m communication.socket_demo`` in two terminals to cross a real
   **process boundary**.

Neither transport is radio communication. Satellite RF effects (latency, loss,
corruption...) are modelled separately in :mod:`communication.link_channel`.
"""

from __future__ import annotations

import select
import socket
import struct
from abc import ABC, abstractmethod
from collections import deque


class Transport(ABC):
    """Moves opaque frame bytes from a sender to a receiver."""

    kind = "abstract"
    description = ""
    boundary = ""

    def __init__(self) -> None:
        self.frames_sent = 0
        self.frames_received = 0
        self.bytes_sent = 0
        self.bytes_received = 0

    @abstractmethod
    def send(self, frame: bytes) -> None:
        """Hand a frame to the transport."""

    @abstractmethod
    def receive(self) -> list[bytes]:
        """Return all frames that have arrived (never blocks for long)."""

    def close(self) -> None:
        """Release resources (sockets)."""

    @property
    def in_flight(self) -> int:
        """Frames sent but not yet received."""
        return self.frames_sent - self.frames_received


class InProcessTransport(Transport):
    """In-memory FIFO queue between two objects in the same process."""

    kind = "in_process"
    description = "In-process queue (collections.deque)"
    boundary = "Function-call boundary inside one Python process; no bytes leave the process."

    def __init__(self) -> None:
        super().__init__()
        self._queue: deque[bytes] = deque()

    def send(self, frame: bytes) -> None:
        self._queue.append(bytes(frame))
        self.frames_sent += 1
        self.bytes_sent += len(frame)

    def receive(self) -> list[bytes]:
        frames = list(self._queue)
        self._queue.clear()
        self.frames_received += len(frames)
        self.bytes_received += sum(len(f) for f in frames)
        return frames


LENGTH_PREFIX = struct.Struct(">I")


class LocalSocketTransport(Transport):
    """TCP connection over 127.0.0.1 with length-prefixed framing."""

    kind = "socket"
    description = "Localhost TCP socket (127.0.0.1, length-prefixed frames)"
    boundary = (
        "Socket boundary: bytes are copied into the OS TCP/IP loopback stack and read back. "
        "Both endpoints are in this process; socket_demo.py crosses a process boundary."
    )

    def __init__(self, wait_s: float = 0.01) -> None:
        super().__init__()
        self.wait_s = wait_s
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(1)
        self.port = self._server.getsockname()[1]
        self._client = socket.create_connection(("127.0.0.1", self.port), timeout=2.0)
        self._client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._receiver, _ = self._server.accept()
        self._receiver.setblocking(False)
        self._buffer = bytearray()
        self.closed = False

    def send(self, frame: bytes) -> None:
        if self.closed:
            raise ConnectionError("socket transport is closed")
        self._client.sendall(LENGTH_PREFIX.pack(len(frame)) + frame)
        self.frames_sent += 1
        self.bytes_sent += len(frame) + LENGTH_PREFIX.size

    def _read_available(self, timeout: float) -> None:
        while True:
            ready, _, _ = select.select([self._receiver], [], [], timeout)
            if not ready:
                return
            try:
                chunk = self._receiver.recv(65536)
            except BlockingIOError:
                return
            if not chunk:
                return
            self._buffer.extend(chunk)
            self.bytes_received += len(chunk)
            timeout = 0.0

    def receive(self) -> list[bytes]:
        if self.closed:
            return []
        # Wait briefly only if we know bytes are on their way.
        self._read_available(self.wait_s if self.in_flight > 0 else 0.0)
        frames: list[bytes] = []
        while len(self._buffer) >= LENGTH_PREFIX.size:
            (length,) = LENGTH_PREFIX.unpack_from(self._buffer, 0)
            if len(self._buffer) < LENGTH_PREFIX.size + length:
                break  # partial frame: TCP delivered only part of it so far
            start = LENGTH_PREFIX.size
            frames.append(bytes(self._buffer[start:start + length]))
            del self._buffer[:start + length]
        self.frames_received += len(frames)
        return frames

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for sock in (self._client, self._receiver, self._server):
            try:
                sock.close()
            except OSError:
                pass


def create_transport(kind: str) -> Transport:
    """Factory used by the engine: ``"in_process"`` or ``"socket"``."""
    if kind == "socket":
        return LocalSocketTransport()
    return InProcessTransport()
