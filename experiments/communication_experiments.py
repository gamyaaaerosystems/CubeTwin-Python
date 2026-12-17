"""Intermediate experiments: uplink, downlink and an imperfect radio link.

All runs use private engines. Link faults are applied with the same
:class:`FaultInjector` the main workspace uses, so the behaviour is identical.
"""

from __future__ import annotations

from typing import Any, Optional

from communication.icd import CommandCode
from communication.protocol import HEADER_SIZE, crc16_ccitt, decode_frame, describe_frame_layout
from experiments.framework import Check, ExperimentDefinition, ExperimentResult, Parameter, close, isolated_engine
from simulation.engine import SimulationEngine

LEVEL = "Intermediate"
NOT_CCSDS = "CubeTwin Teaching Protocol — simplified, not CCSDS."


def _send_and_wait(engine: SimulationEngine, code: CommandCode, params: dict, wait_s: float):
    record = engine.ground.control(code, params, engine.time_s)
    engine.run_for(wait_s)
    return record


def _stage_text(record) -> str:
    if not record.stages:
        return "—"
    t0 = min(record.stages.values())
    return " → ".join(f"{stage} +{t - t0:.0f}s" for stage, t in record.stages.items())


def _verdicts(engine: SimulationEngine) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(engine.ground_receiver.counts.items())) or "—"


# --------------------------------------------------------------------------- runners
def _uplink(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(20)
    record = _send_and_wait(engine, CommandCode.SET_SAMPLING, {"period_s": int(v["period"])}, 40)
    onboard = engine.firmware.sampling_period_s
    stages = list(record.stages)
    close(engine)
    expected = ["REQUESTED", "VALIDATED", "TRANSMITTED", "RECEIVED", "ACCEPTED", "EXECUTED", "ACKNOWLEDGED", "RECONCILED"]
    return ExperimentResult(
        [("Command", f"SET_SAMPLING period_s={int(v['period'])}"), ("Route", record.route),
         ("Lifecycle", _stage_text(record)), ("Outcome", f"{record.outcome} {record.reason}"),
         ("On-board sampling period", f"{onboard:g} s")],
        "All eight lifecycle stages, ending with RECONCILED once telemetry shows the new period.",
        "A command is only 'done' when telemetry confirms its effect — an acknowledgement says the satellite "
        "executed it, reconciliation proves the state actually changed.",
        [Check("All eight stages reached", stages == expected, " → ".join(stages)),
         Check("Effect visible on board", abs(onboard - v["period"]) < 1e-6, f"{onboard:g} s")])


def _downlink(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(v["duration"])
    trace = next(t for t in reversed(engine.downlink.traces) if t.kind == "TELEMETRY" and t.fate == "DELIVERED")
    frame = trace.frame
    layout = describe_frame_layout(frame)
    received_crc = int.from_bytes(frame[-2:], "big")
    computed = crc16_ccitt(frame[2:-2])
    packet = decode_frame(frame)
    close(engine)
    return ExperimentResult(
        [("Trace", f"#{trace.trace_id} seq {trace.sequence} · sent {trace.sent_at:.1f} s · delivered "
                   f"{trace.delivered_at:.1f} s"), ("Receiver verdict", str(trace.receiver_verdict)),
         ("Frame", f"{len(frame)} bytes: {HEADER_SIZE}-byte header + {len(frame) - HEADER_SIZE - 2}-byte JSON + 2-byte CRC"),
         ("Header fields", "; ".join(f"{name} @{offset}+{size} = {hexa}" for name, offset, size, hexa in layout[:9])),
         ("CRC received / computed", f"0x{received_crc:04X} / 0x{computed:04X}"),
         ("Decoded type", f"{packet.to_display_dict()['message_type']} from {packet.to_display_dict()['source']}")],
        "A valid frame: sync word 0x1ACF, CRC received = CRC computed, verdict ACCEPTED.",
        "The receiver trusts nothing: it checks the sync word, version, length, CRC and sequence number before "
        "handing the packet to the application.",
        [Check("CRC matches", received_crc == computed, f"0x{received_crc:04X}"),
         Check("Sync word", frame[:2] == b"\x1a\xcf", frame[:2].hex()),
         Check("Receiver accepted", trace.receiver_verdict in ("ACCEPTED", "GAP_DETECTED"), str(trace.receiver_verdict))])


def _acks(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.faults.set_link_parameter("latency_s", v["latency"])
    engine.run_for(20)
    record = _send_and_wait(engine, CommandCode.REQUEST_DIAGNOSTIC, {}, 30 + 2 * v["latency"])
    acks = [t for t in engine.downlink.traces if t.kind == "ACK" and t.command_id == record.command_id]
    sent, acked = record.stages.get("TRANSMITTED"), record.stages.get("ACKNOWLEDGED")
    close(engine)
    rtt = (acked - sent) if sent is not None and acked is not None else None
    return ExperimentResult(
        [("Command ID", record.command_id), ("Acknowledgements on the downlink", str(len(acks))),
         ("Ack command ID", acks[0].command_id if acks else "—"),
         ("Round trip", f"{rtt:.1f} s" if rtt is not None else "no acknowledgement"), ("Outcome", record.outcome)],
        f"One ACK carrying the same command ID, round trip ≥ 2 × latency = {2 * v['latency']:g} s.",
        "The command ID ties an acknowledgement to its command. Without it, a late ACK could be mistaken for the "
        "answer to a newer command.",
        [Check("ACK matches the command ID", bool(acks) and acks[0].command_id == record.command_id, ""),
         Check("Round trip ≥ 2 × latency", rtt is not None and rtt >= 2 * v["latency"] - 1e-6, f"{rtt}")])


def _link_fault_run(parameter: str, probability: float, duration: float, seed: int = 42) -> SimulationEngine:
    engine = isolated_engine(seed=seed)
    engine.ground.write("sampling_period_s", 1, 0.0)
    engine.run_for(10)
    engine.faults.set_link_parameter(parameter, probability)
    engine.run_for(duration)
    return engine


def _corruption(v: dict[str, Any]) -> ExperimentResult:
    engine = _link_fault_run("corruption_probability", v["probability"], v["duration"])
    stats = engine.downlink.stats
    traces = list(engine.downlink.traces)
    corrupted = [t for t in traces if t.corrupted and t.fate == "DELIVERED"]
    leaked = [t for t in corrupted if t.receiver_verdict not in ("CORRUPTED", "INVALID")]
    rejected = engine.ground_receiver.counts.get("CORRUPTED", 0) + engine.ground_receiver.counts.get("INVALID", 0)
    close(engine)
    expected = v["probability"] * stats.sent
    return ExperimentResult(
        [("Frames sent", str(stats.sent)), ("Corrupted on the link", str(stats.corrupted)),
         ("Rejected by the receiver", str(rejected)), ("Receiver verdicts", _verdicts(engine)),
         ("Corrupted frames that got through", str(len(leaked)))],
        f"About {expected:.0f} corrupted frames ({v['probability']:.0%} of {stats.sent}); every one rejected.",
        "A CRC-16 detects every single-bit error and almost all multi-bit errors. Rejected frames are lost data — "
        "the twin keeps estimating with its models until the next good frame arrives.",
        [Check("Every corrupted frame rejected", not leaked, f"{len(leaked)} leaked"),
         Check("Corruption rate plausible", v["probability"] == 0 or stats.corrupted > 0, f"{stats.corrupted}")])


def _duplicates(v: dict[str, Any]) -> ExperimentResult:
    engine = _link_fault_run("duplicate_probability", v["probability"], v["duration"])
    traces = list(engine.downlink.traces)
    copies = [t for t in traces if t.duplicate_copy and t.fate == "DELIVERED"]
    applied = [t for t in copies if t.receiver_verdict not in ("DUPLICATE", "CORRUPTED", "INVALID")]
    tracker = engine.ground_receiver.tracker
    close(engine)
    return ExperimentResult(
        [("Duplicate copies delivered", str(len(copies))), ("Classified as DUPLICATE", str(tracker.duplicates)),
         ("Receiver verdicts", _verdicts(engine)), ("Duplicates applied as new data", str(len(applied)))],
        "Every duplicate copy is recognised by its sequence number and ignored.",
        "Radios and retransmission schemes can deliver the same frame twice. Applying it twice would, for "
        "example, double-count energy or repeat a command — so receivers track sequence numbers.",
        [Check("No duplicate applied", not applied, f"{len(applied)}"),
         Check("Duplicates counted", v["probability"] == 0 or tracker.duplicates > 0, str(tracker.duplicates))])


def _latency(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.faults.set_link_parameter("latency_s", v["latency"])
    engine.run_for(30 + v["latency"] * 2)
    delivered = [t for t in engine.downlink.traces if t.kind == "TELEMETRY" and t.fate == "DELIVERED"]
    delays = [t.delivered_at - t.sent_at for t in delivered]
    age = engine.ground.data_age(engine.time_s)
    close(engine)
    mean = sum(delays) / len(delays) if delays else None
    return ExperimentResult(
        [("One-way delay (mean)", f"{mean:.2f} s" if mean is not None else "—"),
         ("Data age at the ground now", f"{age:.1f} s" if age is not None else "—"),
         ("Frames delivered", str(len(delivered)))],
        f"Every frame arrives ≈ {v['latency']:g} s after it was sent; data on the ground is always at least that old.",
        "Telemetry describes the past. With long delays, decisions based only on the last packet can be wrong — "
        "one reason Digital Twins propagate the state to 'now'.",
        [Check("Delay ≥ configured latency", bool(delays) and min(delays) >= v["latency"] - 1e-6,
               f"min {min(delays) if delays else 0:.2f} s"),
         Check("Ground data age ≥ latency", age is not None and age >= v["latency"] - 1e-6, f"{age}")])


def _disconnect(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(60)
    engine.faults.set_link_connected(False)
    engine.run_for(v["outage"])
    status_during = engine.twin.sync.status(engine.time_s).value
    fresh_during = engine.twin.sync.freshness(engine.time_s).value
    engine.faults.set_link_connected(True)
    engine.run_for(30)
    stats = engine.downlink.stats
    gaps = engine.ground_receiver.counts.get("GAP_DETECTED", 0)
    reconciliations = list(engine.twin.reconciliations)
    status_after = engine.twin.sync.status(engine.time_s).value
    close(engine)
    rec = reconciliations[-1] if reconciliations else None
    return ExperimentResult(
        [("Frames lost while disconnected", str(stats.link_down_drops)), ("Twin status during the outage", status_during),
         ("Freshness during the outage", fresh_during), ("Gap detections after reconnect", str(gaps)),
         ("Twin status after", status_after),
         ("Reconciliation", f"gap {rec.gap_s:.0f} s · SOC error {rec.soc_error:+.3f} %" if rec and rec.soc_error is not None
          else "—")],
        "Frames are lost, the twin reports stale telemetry and keeps estimating, then a gap is detected and the "
        "state is reconciled on reconnection.",
        "Loss of signal is normal for satellites — ground stations only see them for minutes per pass. "
        "The sequence-number gap tells the ground exactly how many frames were missed.",
        [Check("Frames dropped while down", stats.link_down_drops > 0, str(stats.link_down_drops)),
         Check("Gap detected on reconnect", gaps > 0, str(gaps)),
         Check("Twin resynchronized", status_after.startswith("Synchronized"), status_after)])


# --------------------------------------------------------------------------- definitions
def _definition(key: str, title: str, objective: str, background: str, prerequisites: list[str], files: list[str],
                parameters: list[Parameter], procedure: list[str], expected: str, equations: list[str],
                sources: list[tuple[str, str]], modifications: list[str], verification: list[str],
                runner, modules: Optional[list[str]] = None) -> ExperimentDefinition:
    return ExperimentDefinition(key, LEVEL, title, objective, background, prerequisites,
                                modules or ["Communication", "Firmware", "Software"], files, parameters, procedure,
                                expected, equations, sources, modifications, verification,
                                [NOT_CCSDS, "Link faults are random but seeded (repeatable)."], runner)


EXPERIMENTS = [
    _definition("uplink", "Send an uplink command",
                "Send a real command and follow it through all eight lifecycle stages.",
                "Ground software validates a command, encodes it into a frame and transmits it. Firmware decodes, "
                "safety-checks, executes and acknowledges it; telemetry then confirms the effect.",
                ["Generate telemetry"], ["software/command_service.py", "firmware/command_handler.py"],
                [Parameter("period", "New sampling period", 2, 1, 60, "s")],
                ["Choose a period", "Send SET_SAMPLING", "Read the timestamps of each lifecycle stage"],
                "REQUESTED → … → RECONCILED, and the period applied on board.", ["t_ack − t_tx ≥ 2 × latency"],
                [("software/ground_station.py", "GroundStation.control"), ("firmware/command_handler.py", "CommandHandler.execute")],
                ["Send a period outside 1–60 s from the Software window — where is it stopped?"],
                ["All stages reached", "Effect visible"], _uplink),
    _definition("downlink", "Receive a downlink packet",
                "Dissect one received telemetry frame: header, JSON payload and CRC.",
                "Each frame has a 20-byte header (sync word, version, type, source, destination, sequence, timestamp, "
                "length), a JSON payload and a CRC over everything after the sync word.",
                ["Encode and decode JSON"], ["communication/protocol.py", "communication/link_channel.py"],
                [Parameter("duration", "Run for", 30.0, 10, 600, "s")],
                ["Run", "Read the header fields", "Compare received and computed CRC"],
                "CRC match and an ACCEPTED verdict.", ["CRC over bytes 2 … n−3"],
                [("communication/protocol.py", "decode_frame"), ("communication/link_channel.py", "")],
                ["Change the header format string and see which tests fail"], ["CRC matches", "Sync word", "Accepted"],
                _downlink, ["Communication"]),
    _definition("acks", "Validate command acknowledgements",
                "Match an acknowledgement to its command and measure the round trip.",
                "Firmware answers each command with an ACK carrying the command ID and outcome.",
                ["Send an uplink command"], ["firmware/embedded_controller.py", "software/command_service.py"],
                [Parameter("latency", "One-way latency", 2.0, 0, 20, "s")],
                ["Set a latency", "Send REQUEST_DIAGNOSTIC", "Compare the ACK's command ID and timing"],
                "ACK with the same ID after ≥ 2 × latency.", ["RTT = t_ack − t_tx ≥ 2·latency"],
                [("software/command_service.py", "CommandService.apply_ack"),
                 ("firmware/embedded_controller.py", "EmbeddedController.send_acknowledgement")],
                ["Drop ACKs with high loss — how does the ground notice?"], ["ACK matches", "Round trip"], _acks),
    _definition("corruption", "Introduce packet corruption",
                "Corrupt frames on the link and prove the receiver rejects every one.",
                "Bit errors happen on radio links. The CRC detects them; the frame is discarded rather than trusted.",
                ["Receive a downlink packet"], ["communication/link_channel.py", "communication/protocol.py"],
                [Parameter("probability", "Corruption probability", 0.2, 0, 1), Parameter("duration", "Duration", 120.0, 30, 1200, "s")],
                ["Set a probability", "Run with 1 s sampling", "Count corrupted and rejected frames"],
                "≈ probability × frames corrupted; none accepted.", ["E[corrupted] = p × N"],
                [("communication/link_channel.py", ""), ("communication/protocol.py", "crc16_ccitt")],
                ["Set probability 1.0 — what does the twin do?"], ["None leaked", "Rate plausible"], _corruption, ["Communication"]),
    _definition("duplicates", "Detect duplicate telemetry",
                "Deliver duplicate frames and see the sequence tracker reject them.",
                "Receivers remember the highest sequence number seen. A repeat is a duplicate, an older one is out of order.",
                ["Receive a downlink packet"], ["communication/protocol.py"],
                [Parameter("probability", "Duplicate probability", 0.3, 0, 1), Parameter("duration", "Duration", 120.0, 30, 1200, "s")],
                ["Set a probability", "Run", "Compare copies delivered with DUPLICATE verdicts"],
                "Every copy classified DUPLICATE.", ["duplicate ⇔ seq already seen"],
                [("communication/protocol.py", "SequenceTracker.classify")], ["Add reordering as well"],
                ["None applied", "Duplicates counted"], _duplicates, ["Communication"]),
    _definition("latency", "Introduce communication latency",
                "Delay every frame and see how old the ground's data becomes.",
                "Propagation and queuing delays mean telemetry always describes the past.",
                ["Receive a downlink packet"], ["communication/link_channel.py", "software/ground_station.py"],
                [Parameter("latency", "One-way latency", 5.0, 0, 60, "s")],
                ["Set a latency", "Run", "Compare delay and data age"], "Delay ≈ latency; data age ≥ latency.",
                ["age = t_now − t_sampled"], [("software/ground_station.py", "GroundStation.data_age")],
                ["Combine latency with a 60 s sampling period"], ["Delay ≥ latency", "Age ≥ latency"], _latency),
    _definition("disconnect", "Disconnect and reconnect communication",
                "Interrupt the link, watch the twin go stale, then reconnect and reconcile.",
                "During loss of signal frames are dropped. On reconnection the ground detects the sequence gap and the "
                "twin compares its estimate with fresh telemetry.",
                ["Introduce communication latency"], ["simulation/fault_injection.py", "digital_twin/satellite_twin.py"],
                [Parameter("outage", "Outage", 300.0, 30, 3600, "s")],
                ["Run 60 s", "Disconnect for the outage", "Reconnect for 30 s"],
                "Drops, STALE status, gap detected, reconciliation.", ["missing = seq_new − seq_last − 1"],
                [("simulation/fault_injection.py", "FaultInjector.set_link_connected"),
                 ("digital_twin/satellite_twin.py", "SatelliteTwin.ingest")],
                ["Make the outage longer than an orbit"], ["Dropped", "Gap detected", "Resynchronized"], _disconnect),
]
