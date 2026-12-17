"""Socket demo — send real CTP frames between two processes over localhost TCP.

Run in two terminals (from the project root)::

    python3 -m communication.socket_demo --role satellite --port 50555
    python3 -m communication.socket_demo --role ground --port 50555

or run both ends in one process (two threads)::

    python3 -m communication.socket_demo

What this teaches
-----------------
* A **process boundary**: the "satellite" and the "ground" are separate
  programs; the only thing they share is bytes on a socket.
* A **byte stream** has no message boundaries, so every frame is sent with a
  4-byte length prefix (framing), then validated with the CTP CRC.
* This is localhost networking, **not** satellite RF communication.
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from communication.protocol import MessageType, NodeId, Packet, decode_frame, encode_frame, hex_dump  # noqa: E402
from hardware.battery import Battery  # noqa: E402

PREFIX = struct.Struct(">I")


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("peer closed the connection")
        data.extend(chunk)
    return bytes(data)


def run_satellite(port: int, frames: int = 10, interval_s: float = 0.5, ready: threading.Event | None = None) -> None:
    """Act as the satellite: accept one ground connection and stream telemetry frames."""
    battery = Battery(capacity_wh=30.0, soc_percent=70.0)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", port))
        server.listen(1)
        print(f"[satellite] listening on 127.0.0.1:{port}")
        if ready:
            ready.set()
        conn, address = server.accept()
        with conn:
            print(f"[satellite] ground connected from {address}")
            for sequence in range(frames):
                battery.apply_power(-6.0, 60.0)  # one minute of eclipse discharge per frame
                packet = Packet(
                    MessageType.TELEMETRY, NodeId.SATELLITE, NodeId.GROUND_SEGMENT, sequence, sequence * 60.0,
                    {"BATT_SOC": round(battery.soc_percent, 2), "BATT_V": round(battery.voltage_v, 3)},
                )
                frame = encode_frame(packet)
                conn.sendall(PREFIX.pack(len(frame)) + frame)
                print(f"[satellite] sent seq {sequence}: {len(frame)} bytes")
                time.sleep(interval_s)
    print("[satellite] done")


def run_ground(port: int, frames: int = 10, show_hex: bool = False) -> None:
    """Act as the ground station: connect, read length-prefixed frames, validate them."""
    deadline = time.time() + 10.0
    while True:
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            break
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(0.2)
    with sock:
        print(f"[ground] connected to satellite at 127.0.0.1:{port}")
        for _ in range(frames):
            (length,) = PREFIX.unpack(_recv_exact(sock, PREFIX.size))
            frame = _recv_exact(sock, length)
            packet = decode_frame(frame)  # raises on CRC failure
            print(f"[ground] seq {packet.sequence} t={packet.timestamp:.0f}s payload={packet.payload}")
            if show_hex:
                print(hex_dump(frame))
    print("[ground] done")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--role", choices=("both", "satellite", "ground"), default="both")
    parser.add_argument("--port", type=int, default=50555)
    parser.add_argument("--frames", type=int, default=5)
    parser.add_argument("--hex", action="store_true", help="print a hex dump of every frame")
    args = parser.parse_args(argv)
    if args.role == "satellite":
        run_satellite(args.port, args.frames)
    elif args.role == "ground":
        run_ground(args.port, args.frames, args.hex)
    else:
        ready = threading.Event()
        thread = threading.Thread(target=run_satellite, args=(args.port, args.frames, 0.2, ready), daemon=True)
        thread.start()
        ready.wait(5.0)
        run_ground(args.port, args.frames, args.hex)
        thread.join(5.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
