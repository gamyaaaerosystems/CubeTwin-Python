"""Chapter 05 — Develop communication: serialization, transport, validation.

Frames are JSON plus a CRC-16. The receiver validates the checksum and the
sequence number before trusting anything.  Run:  python3 link.py
"""

import binascii
import json
import random
from typing import Optional


def encode(packet: dict) -> bytes:
    body = json.dumps(packet, sort_keys=True).encode("utf-8")
    crc = binascii.crc_hqx(body, 0xFFFF)  # CRC-16/CCITT-FALSE from the standard library
    return body + crc.to_bytes(2, "big")


def decode(frame: bytes) -> dict:
    body, crc = frame[:-2], int.from_bytes(frame[-2:], "big")
    if binascii.crc_hqx(body, 0xFFFF) != crc:
        raise ValueError("CRC mismatch — frame corrupted")
    return json.loads(body)


class Receiver:
    def __init__(self) -> None:
        self.last_sequence: Optional[int] = None

    def accept(self, frame: bytes) -> tuple[str, Optional[dict]]:
        try:
            packet = decode(frame)
        except ValueError:
            return "CORRUPTED", None
        seq = packet["sequence"]
        if self.last_sequence is not None and seq <= self.last_sequence:
            return "DUPLICATE_OR_OLD", None
        verdict = "GAP" if self.last_sequence is not None and seq > self.last_sequence + 1 else "ACCEPTED"
        self.last_sequence = seq
        return verdict, packet


class LossyLink:
    """In-process transport that can drop or corrupt frames (seeded)."""

    def __init__(self, loss: float = 0.0, corruption: float = 0.0, seed: int = 3) -> None:
        self.loss, self.corruption, self.rng = loss, corruption, random.Random(seed)

    def send(self, frame: bytes) -> Optional[bytes]:
        if self.rng.random() < self.loss:
            return None
        if self.rng.random() < self.corruption:
            data = bytearray(frame)
            data[self.rng.randrange(len(data) - 2)] ^= 0x10
            return bytes(data)
        return frame


if __name__ == "__main__":
    rx, link = Receiver(), LossyLink(loss=0.2, corruption=0.2)
    for seq in range(1, 11):
        frame = link.send(encode({"sequence": seq, "values": {"BATT_SOC": 70 + seq / 10}}))
        print(seq, "lost" if frame is None else rx.accept(frame)[0])
