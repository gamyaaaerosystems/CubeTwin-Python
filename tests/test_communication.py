"""Communication: CRC, framing, corruption, sequencing, link faults and localhost sockets."""

import binascii
import unittest

from communication.protocol import FrameError, SequenceTracker, crc16_ccitt, decode_frame, encode_frame
from experiments.framework import close, isolated_engine


class ProtocolTests(unittest.TestCase):
    def test_crc_known_vector(self):
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)
        for data in (b"", b"CubeTwin", bytes(range(256))):
            self.assertEqual(crc16_ccitt(data), binascii.crc_hqx(data, 0xFFFF))

    def _frame(self):
        engine = isolated_engine()
        engine.run_for(20)
        packet = engine.firmware.last_telemetry
        close(engine)
        return packet, encode_frame(packet)

    def test_round_trip(self):
        packet, frame = self._frame()
        self.assertEqual(decode_frame(frame).to_display_dict(), packet.to_display_dict())

    def test_every_single_bit_error_detected(self):
        _packet, frame = self._frame()
        for bit in range(16, len(frame) * 8):
            data = bytearray(frame)
            data[bit // 8] ^= 1 << (bit % 8)
            with self.assertRaises(FrameError):
                decode_frame(bytes(data))

    def test_sequence_tracker(self):
        tracker = SequenceTracker()
        verdicts = [tracker.classify(n).status.value for n in (1, 2, 4, 4, 3, 5)]
        self.assertEqual(verdicts, ["FIRST", "IN_ORDER", "GAP", "DUPLICATE", "OUT_OF_ORDER", "IN_ORDER"])


class LinkTests(unittest.TestCase):
    def test_corrupted_frames_never_accepted(self):
        engine = isolated_engine()
        engine.faults.set_link_parameter("corruption_probability", 0.5)
        engine.run_for(200)
        corrupted = [t for t in engine.downlink.traces if t.corrupted and t.fate == "DELIVERED"]
        self.assertTrue(corrupted)
        self.assertTrue(all(t.receiver_verdict in ("CORRUPTED", "INVALID") for t in corrupted))
        close(engine)

    def test_duplicates_rejected(self):
        engine = isolated_engine()
        engine.faults.set_link_parameter("duplicate_probability", 0.5)
        engine.run_for(200)
        copies = [t for t in engine.downlink.traces if t.duplicate_copy and t.fate == "DELIVERED"]
        self.assertTrue(copies)
        self.assertTrue(all(t.receiver_verdict == "DUPLICATE" for t in copies))
        close(engine)

    def test_disconnect_drops_and_gap_detected(self):
        engine = isolated_engine()
        engine.run_for(30)
        engine.faults.set_link_connected(False)
        engine.run_for(60)
        engine.faults.set_link_connected(True)
        engine.run_for(20)
        self.assertGreater(engine.downlink.stats.link_down_drops, 0)
        self.assertGreater(engine.ground_receiver.counts.get("GAP_DETECTED", 0), 0)
        close(engine)

    def test_latency_respected(self):
        engine = isolated_engine()
        engine.faults.set_link_parameter("latency_s", 4)
        engine.run_for(40)
        delivered = [t for t in engine.downlink.traces if t.fate == "DELIVERED"]
        self.assertTrue(all(t.delivered_at - t.sent_at >= 4 - 1e-9 for t in delivered))
        close(engine)


class SocketTests(unittest.TestCase):
    def test_socket_round_trip(self):
        engine = isolated_engine()
        try:
            engine.set_transport("socket")
        except OSError as exc:
            close(engine)
            self.skipTest(f"localhost sockets unavailable here: {exc}")
        engine.run_for(30)
        self.assertIn("127.0.0.1", engine.downlink.transport.description)
        self.assertGreater(engine.downlink.stats.delivered, 0)
        self.assertGreater(engine.ground_receiver.counts.get("ACCEPTED", 0), 0)
        close(engine)


if __name__ == "__main__":
    unittest.main()
