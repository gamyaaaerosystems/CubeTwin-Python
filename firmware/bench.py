"""Firmware bench — isolated, step-by-step execution of individual firmware operations.

The Embedded Firmware window lets a student press buttons such as *Read battery
voltage* or *Validate a command*. Those operations run here, on an **isolated
copy** of the current hardware state with its own firmware instance, so they
never disturb the main simulation or its deterministic replay.

Each operation returns a :class:`BenchResult` describing the inputs, the
firmware function, the result and the execution trace — the hardware component
to highlight, the driver used, the raw register, the converted value and the
telemetry field it ends up in.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from communication.icd import CommandCode
from communication.protocol import FrameError, MessageType, NodeId, Packet, decode_frame, encode_frame, hex_dump
from firmware.embedded_controller import EmbeddedController
from hardware.interfaces import SimulatedHardwareAdapter
from simulation.event_bus import EventBus

CHANNEL_COMPONENT = {
    "BATT_V": "battery", "BATT_I": "battery", "BATT_SOC": "battery", "SOLAR_P": "solar", "LOAD_P": "eps",
    "TEMP_BATT": "temp_sensors", "TEMP_OBC": "obc", "SUN_SENSOR": "attitude",
}


@dataclass
class BenchResult:
    """Outcome of one educational firmware operation."""

    operation: str
    function: str
    inputs: dict[str, Any]
    result: Any
    trace: list[str] = field(default_factory=list)
    component: Optional[str] = None
    driver: Optional[str] = None
    ok: bool = True


class FirmwareBench:
    """A private firmware instance bound to a private copy of the hardware."""

    def __init__(self, hardware_copy: Any, time_s: float) -> None:
        self.hardware = hardware_copy
        self.time_s = time_s
        self.bus = EventBus(history=500, clock=lambda: self.time_s)
        self.adapter = SimulatedHardwareAdapter(self.hardware)
        self.transmitted: list[bytes] = []
        self.firmware = EmbeddedController(self.adapter, transmit=lambda f, p, t: self.transmitted.append(f), bus=self.bus)
        self.last_packet: Optional[Packet] = None
        self.last_frame: bytes = b""
        self.command_frame: bytes = b""
        self.command_packet: Optional[Packet] = None
        self.command_record = None
        self._command_counter = 0

    # ---------------------------------------------------------------- boot
    def initialize(self) -> BenchResult:
        self.firmware.boot(self.time_s, "bench power-on")
        trace = [f"{e.stage.label}: {e.detail}" for e in self.firmware.trace]
        return BenchResult("Initialize firmware", "EmbeddedController.boot", {"reason": "bench power-on"},
                           {"mode": self.firmware.mode.value, "drivers": list(self.firmware.drivers)}, trace, "obc")

    def _ensure_booted(self) -> None:
        if not self.firmware.booted:
            self.firmware.boot(self.time_s, "bench power-on")

    # -------------------------------------------------------------- sensors
    def read_channel(self, channel: str) -> BenchResult:
        """Read one sensor through its driver and show the full chain."""
        self._ensure_booted()
        driver = self.firmware.drivers[channel]
        measurement = driver.read(self.adapter, self.time_s)
        self.firmware.safety.validate_measurement(measurement)
        component = CHANNEL_COMPONENT.get(channel)
        trace = [
            f"1. Hardware component: {component} (physical sensor '{channel}')",
            f"2. Device driver: {type(driver).__name__} on {measurement.describe_source()}",
        ]
        if measurement.raw is None:
            trace.append("3. Register read returned no data (device did not respond)")
            value_text = "MISSING"
        else:
            trace.append(f"3. Raw register value: {measurement.raw} (0x{measurement.raw:04X})")
            trace.append(f"4. Conversion: {driver.conversion_text(measurement.raw)}")
            value_text = f"{measurement.value:.4f} {measurement.unit}"
        trace.append(f"5. Validation (SafetyManager.validate_measurement): {measurement.quality.value}")
        trace.append(f"6. Telemetry field: channels.{channel} = {{value, unit, quality, raw}}")
        return BenchResult(f"Read {channel}", f"{type(driver).__name__}.read", {"channel": channel, "bus": measurement.bus,
                           "device": measurement.device, "register": measurement.register},
                           {"value": value_text, "quality": measurement.quality.value, "raw": measurement.raw},
                           trace, component, type(driver).__name__, measurement.raw is not None)

    def read_payload_status(self) -> BenchResult:
        self._ensure_booted()
        enable = self.firmware.gpio.read_enable(self.adapter)
        power_good = self.firmware.gpio.read_power_good(self.adapter)
        status = self.firmware.spi.read_status(self.adapter)
        images = self.firmware.spi.read_image_count(self.adapter)
        trace = ["1. GPIO pin 5 (PAYLOAD_EN output latch) read back", "2. GPIO pin 6 (PAYLOAD_PG) sampled",
                 "3. SPI CS0 register STATUS read", "4. SPI CS0 register IMAGE_COUNT read",
                 "5. Telemetry fields: status.payload_enabled, status.payload_state, status.images_captured"]
        return BenchResult("Read payload status", "GpioPayloadDriver / SpiPayloadDriver", {"gpio": [5, 6], "spi_cs": 0},
                           {"enabled": enable, "power_good": power_good, "state": status, "images": images},
                           trace, "payload", "SpiPayloadDriver")

    # ------------------------------------------------------------ telemetry
    def generate_telemetry(self) -> BenchResult:
        self._ensure_booted()
        self.firmware.sample_sensors(self.time_s)
        self.firmware.validate_measurements()
        self.firmware.update_system_state(self.time_s)
        self.last_packet = self.firmware.generate_telemetry(self.time_s)
        body = self.last_packet.payload
        trace = ["1. sample_sensors(): every driver read once", "2. validate_measurements(): ICD range checks",
                 "3. update_system_state(): GPIO/SPI payload status + safety rules",
                 f"4. TelemetryEncoder.build_housekeeping(): {len(body['channels'])} channels + status",
                 f"5. Packet sequence number {self.last_packet.sequence}"]
        return BenchResult("Generate telemetry", "EmbeddedController.generate_telemetry", {"time_s": self.time_s},
                           json.dumps(body, indent=2), trace, "obc")

    def encode_telemetry(self) -> BenchResult:
        if self.last_packet is None:
            self.generate_telemetry()
        assert self.last_packet is not None
        self.last_frame = encode_frame(self.last_packet)
        trace = ["1. JSON body serialised (compact, sorted keys)", "2. 20-byte header packed (sync, version, type, ids, "
                 "sequence, timestamp, length)", "3. CRC-16/CCITT computed over header (after sync) + payload",
                 f"4. Frame length {len(self.last_frame)} bytes"]
        return BenchResult("Encode telemetry", "TelemetryEncoder.encode → protocol.encode_frame",
                           {"sequence": self.last_packet.sequence}, hex_dump(self.last_frame), trace, "transceiver")

    # ------------------------------------------------------------- commands
    def prepare_command(self, code: CommandCode, params: dict[str, Any], corrupt: bool = False) -> bytes:
        """Build an uplink command frame as the ground would."""
        self._command_counter += 1
        packet = Packet(MessageType.COMMAND, NodeId.GROUND_SEGMENT, NodeId.SATELLITE, self._command_counter, self.time_s,
                        {"command_id": f"BENCH-{self._command_counter:03d}", "code": code.value, "params": params})
        frame = bytearray(encode_frame(packet))
        if corrupt:
            frame[24] ^= 0x10
        self.command_frame = bytes(frame)
        return self.command_frame

    def decode_command(self) -> BenchResult:
        trace = ["1. Check sync marker 0x1ACF", "2. Unpack header", "3. Check length field",
                 "4. Recompute CRC-16 and compare", "5. Parse JSON payload"]
        try:
            self.command_packet = decode_frame(self.command_frame)
        except FrameError as exc:
            self.command_packet = None
            return BenchResult("Decode a command", "protocol.decode_frame", {"bytes": len(self.command_frame)},
                               f"{exc.reason}: {exc}", trace + ["→ frame rejected; no ACK can be sent"], "transceiver", ok=False)
        return BenchResult("Decode a command", "protocol.decode_frame", {"bytes": len(self.command_frame)},
                           json.dumps(self.command_packet.to_display_dict(), indent=2), trace, "transceiver")

    def validate_command(self) -> BenchResult:
        self._ensure_booted()
        if self.command_packet is None:
            decoded = self.decode_command()
            if not decoded.ok:
                return decoded
        assert self.command_packet is not None
        if not self.firmware.measurements:
            self.firmware.sample_sensors(self.time_s)
            self.firmware.validate_measurements()
        self.command_record = self.firmware.commands.validate(self.command_packet, self.firmware, self.time_s)
        record = self.command_record
        trace = ["1. Structure check (command_id, code, params)", "2. Code exists in ICD command dictionary",
                 "3. Parameter types and ranges (ICD)", "4. Duplicate command-id check",
                 "5. SafetyManager.check_command (mode, SOC, temperature)"]
        return BenchResult("Validate a command", "CommandHandler.validate", self.command_packet.payload,
                           {"accepted": record.accepted, "reason": record.reason}, trace, "obc", ok=record.accepted)

    def execute_command(self) -> BenchResult:
        if self.command_record is None:
            validated = self.validate_command()
            if not validated.ok:
                return validated
        record = self.command_record
        if not record.accepted:
            return BenchResult("Execute a command", "CommandHandler.execute", {"command_id": record.command_id},
                               f"Not executed: {record.reason}", ["Rejected commands are never executed."], "obc", ok=False)
        self.firmware.commands.execute(record, self.firmware, self.time_s)
        ack = record.ack_body()
        self.command_record = None
        trace = [f"1. {record.code} executed via firmware services/drivers", f"2. Status {record.status}",
                 "3. Acknowledgement body built (received_at, executed_at, result)",
                 "4. ACK packet would be transmitted on the downlink"]
        component = "payload" if record.code.startswith("PAYLOAD") else "obc"
        return BenchResult("Execute a command", "CommandHandler.execute", record.params, json.dumps(ack, indent=2), trace,
                           component)
