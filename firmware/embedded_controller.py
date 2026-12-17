"""Embedded controller — the main loop of the (emulated) satellite flight software.

Execution sequence (each stage is visible in the Embedded Firmware window)::

    Boot → Initialize Drivers → Initialize Hardware Interfaces
    → Read Sensors → Validate Measurements → Update System State
    → Generate Telemetry → Transmit Packet
    → Receive Command → Validate Command → Execute Command → Send Acknowledgement

The controller only reaches hardware through :class:`HardwareInterface` and
only reaches the ground through a *transmit* callable (the radio). It never
sees simulator ground truth directly.

**Important:** this is Python code that *emulates embedded firmware concepts*
— scheduling, drivers, telemetry, command handling, safety and watchdog. It is
not flight-qualified microcontroller firmware: there are no interrupts, no
real-time guarantees and no memory constraints.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional

from communication.icd import OperatingMode
from communication.link_channel import PacketTrace
from communication.protocol import MessageType, Packet
from communication.uplink import OnboardCommandReceiver
from firmware.command_handler import CommandExecution, CommandHandler
from firmware.device_drivers import (
    GpioPayloadDriver,
    Measurement,
    MeasurementQuality,
    SpiPayloadDriver,
    create_sensor_drivers,
)
from firmware.safety_manager import SafetyLimits, SafetyManager
from firmware.telemetry_encoder import TelemetryEncoder
from hardware.interfaces import HardwareInterface
from simulation.event_bus import EventBus, EventStatus, Layer

FIRMWARE_VERSION = "CTFW 1.0 (educational emulation)"
MODULE = "firmware/embedded_controller.py"


class FirmwareStage(Enum):
    """Stages of the firmware execution sequence."""

    BOOT = ("Boot", "EmbeddedController.boot")
    INIT_DRIVERS = ("Initialize Drivers", "EmbeddedController.boot")
    INIT_INTERFACES = ("Initialize Hardware Interfaces", "EmbeddedController.boot")
    READ_SENSORS = ("Read Sensors", "EmbeddedController.sample_sensors")
    VALIDATE = ("Validate Measurements", "EmbeddedController.validate_measurements")
    UPDATE_STATE = ("Update System State", "EmbeddedController.update_system_state")
    GENERATE_TELEMETRY = ("Generate Telemetry", "EmbeddedController.generate_telemetry")
    TRANSMIT = ("Transmit Packet", "EmbeddedController.transmit_packet")
    RECEIVE_COMMAND = ("Receive Command", "EmbeddedController.receive_command_frames")
    VALIDATE_COMMAND = ("Validate Command", "CommandHandler.validate")
    EXECUTE_COMMAND = ("Execute Command", "CommandHandler.execute")
    SEND_ACK = ("Send Acknowledgement", "EmbeddedController.send_acknowledgement")
    IDLE = ("Idle (waiting for next cycle)", "EmbeddedController.tick")
    HUNG = ("HUNG — not kicking watchdog", "EmbeddedController.tick")

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def function(self) -> str:
        return self.value[1]


FIRMWARE_SEQUENCE = [s for s in FirmwareStage if s not in (FirmwareStage.IDLE, FirmwareStage.HUNG)]


@dataclass(frozen=True)
class TraceEntry:
    """One firmware execution trace line."""

    time_s: float
    stage: FirmwareStage
    detail: str


Transmitter = Callable[[bytes, Packet, float], Any]


class EmbeddedController:
    """Emulated flight software running on the onboard computer."""

    def __init__(
        self,
        hardware: HardwareInterface,
        transmit: Optional[Transmitter] = None,
        bus: Optional[EventBus] = None,
        safety_limits: Optional[SafetyLimits] = None,
        sampling_period_s: int = 5,
    ) -> None:
        self.hw = hardware
        self.transmit_fn = transmit
        self.bus = bus or EventBus()
        self.drivers = create_sensor_drivers()
        self.gpio = GpioPayloadDriver()
        self.spi = SpiPayloadDriver()
        self.safety = SafetyManager(safety_limits)
        self.commands = CommandHandler(self.safety)
        self.encoder = TelemetryEncoder()
        self.receiver = OnboardCommandReceiver(self.bus)
        self.mode = OperatingMode.BOOT
        self.sampling_period_s = sampling_period_s
        self.measurements: dict[str, Measurement] = {}
        self.conversions: dict[str, str] = {}
        self.payload_enabled = False
        self.payload_status = "OFF"
        self.payload_images = 0
        self.booted = False
        self.hung = False
        self.boot_count = 0
        self.boot_time_s = 0.0
        self.now_s = 0.0
        self.next_sample_at = 0.0
        self.immediate_telemetry = False
        self.stage = FirmwareStage.BOOT
        self.trace: deque[TraceEntry] = deque(maxlen=300)
        self.safe_mode_reason = ""
        self.last_command_id = ""
        self.last_reset_reason = "power-on"
        self.telemetry_sent = 0
        self.last_telemetry: Optional[Packet] = None
        self.last_frame: bytes = b""

    # --------------------------------------------------------------- helpers
    def _stage(self, stage: FirmwareStage, detail: str) -> None:
        self.stage = stage
        self.trace.append(TraceEntry(self.now_s, stage, detail))

    def _event(self, event_type: str, summary: str, function: str, status: EventStatus = EventStatus.INFO,
               ref: str = "", inputs: str = "", outputs: str = "", module: str = MODULE) -> None:
        self.bus.publish(Layer.FIRMWARE, module, function, event_type, summary, status, ref, inputs, outputs)

    # ------------------------------------------------------------------ boot
    def boot(self, now: float, reason: str = "power-on", initial_mode: OperatingMode = OperatingMode.NOMINAL) -> None:
        """Boot sequence: initialise drivers and interfaces, then enter ``initial_mode``."""
        self.now_s = now
        self.boot_count += 1
        self.boot_time_s = now
        self.hung = False
        self.mode = OperatingMode.BOOT
        self.last_reset_reason = reason
        self._stage(FirmwareStage.BOOT, f"Boot #{self.boot_count} ({reason}); {FIRMWARE_VERSION}")
        self._event("FIRMWARE_BOOT", f"Firmware boot #{self.boot_count} ({reason})", "EmbeddedController.boot")
        self._stage(FirmwareStage.INIT_DRIVERS, f"{len(self.drivers)} sensor drivers + GPIO + SPI drivers created")
        self._event("DRIVERS_INITIALIZED", f"{len(self.drivers)} sensor drivers initialised", "EmbeddedController.boot",
                    module="firmware/device_drivers.py")
        # Safe default: payload switch off after every boot.
        self.gpio.set_enable(self.hw, False)
        self.payload_enabled = False
        self._stage(FirmwareStage.INIT_INTERFACES, f"Hardware interface: {self.hw.describe()}; payload switch forced OFF")
        self._event("INTERFACES_INITIALIZED", f"Hardware interface ready: {self.hw.describe()}", "EmbeddedController.boot",
                    EventStatus.OK)
        self.booted = True
        self.set_mode(initial_mode, f"boot ({reason})")
        if initial_mode is OperatingMode.SAFE:
            self.safe_mode_reason = reason
        self.next_sample_at = now
        self._stage(FirmwareStage.IDLE, "Boot complete")

    def handle_watchdog_reset(self, now: float) -> None:
        """Called after the OBC hardware watchdog forced a reset."""
        self._event("WATCHDOG_RESET", "Hardware watchdog expired → processor reset", "EmbeddedController.handle_watchdog_reset",
                    EventStatus.ERROR)
        self.boot(now, "watchdog reset", OperatingMode.SAFE)

    # ------------------------------------------------------------- main loop
    def tick(self, now: float) -> None:
        """One scheduler pass: kick the watchdog and run due housekeeping."""
        self.now_s = now
        if not self.booted:
            return
        if self.hung:
            if self.stage is not FirmwareStage.HUNG:
                self._stage(FirmwareStage.HUNG, "Main loop stuck — watchdog is no longer kicked")
                self._event("FIRMWARE_HUNG", "Main loop stuck; watchdog not kicked", "EmbeddedController.tick", EventStatus.ERROR)
            return
        kick = getattr(self.hw, "kick_watchdog", None)
        if kick:
            kick()
        if now + 1e-9 >= self.next_sample_at or self.immediate_telemetry:
            self.run_housekeeping_cycle(now)

    def run_housekeeping_cycle(self, now: float) -> Packet:
        """Read sensors → validate → update state → generate → transmit."""
        self.sample_sensors(now)
        self.validate_measurements()
        self.update_system_state(now)
        packet = self.generate_telemetry(now)
        self.transmit_packet(packet, now)
        self.immediate_telemetry = False
        self.next_sample_at = now + self.sampling_period_s
        self._stage(FirmwareStage.IDLE, f"Next sample at {self.next_sample_at:.1f} s")
        return packet

    def sample_sensors(self, now: float) -> dict[str, Measurement]:
        """Read every sensor driver once."""
        self._stage(FirmwareStage.READ_SENSORS, f"Reading {len(self.drivers)} sensor registers")
        measurements = {}
        for channel, driver in self.drivers.items():
            m = driver.read(self.hw, now)
            measurements[channel] = m
            if m.raw is None:
                self.conversions[channel] = "no response from device"
                self._event("SENSOR_MISSING", f"{channel}: {m.describe_source()} did not respond",
                            f"{driver.__class__.__name__}.read", EventStatus.WARNING, module="firmware/device_drivers.py")
            else:
                self.conversions[channel] = driver.conversion_text(m.raw)
                self._event("SENSOR_SAMPLED", f"{channel} = {m.value:.3f} {m.unit} (raw {m.raw})",
                            f"{driver.__class__.__name__}.read", EventStatus.INFO, inputs=m.describe_source(),
                            outputs=f"{m.value:.4f} {m.unit}", module="firmware/device_drivers.py")
        self.measurements = measurements
        return measurements

    def validate_measurements(self) -> dict[str, Measurement]:
        """Range-check every measurement with the safety manager."""
        bad = []
        for m in self.measurements.values():
            self.safety.validate_measurement(m)
            if m.quality is not MeasurementQuality.VALID:
                bad.append(f"{m.channel}:{m.quality.value}")
        detail = "all measurements valid" if not bad else "flagged " + ", ".join(bad)
        self._stage(FirmwareStage.VALIDATE, detail)
        self._event("MEASUREMENTS_VALIDATED", f"Validation: {detail}", "SafetyManager.validate_measurement",
                    EventStatus.WARNING if bad else EventStatus.OK, module="firmware/safety_manager.py")
        return self.measurements

    def update_system_state(self, now: float) -> None:
        """Refresh payload status and apply autonomous safety actions."""
        enable = self.gpio.read_enable(self.hw)
        self.payload_enabled = bool(enable)
        self.payload_status = self.spi.read_status(self.hw) or "UNKNOWN"
        images = self.spi.read_image_count(self.hw)
        self.payload_images = images if images is not None else self.payload_images
        for action in self.safety.evaluate(self.mode, self.payload_enabled, self.measurements):
            if action.action == "ENTER_SAFE_MODE":
                self.safe_mode_reason = action.reason
                self.set_mode(OperatingMode.SAFE, f"safety: {action.reason}")
            elif action.action == "PAYLOAD_OFF":
                self.set_payload_power(False, f"safety: {action.reason}")
        self._stage(FirmwareStage.UPDATE_STATE,
                    f"mode {self.mode.value}, payload {'ON' if self.payload_enabled else 'OFF'} ({self.payload_status})")

    def status(self) -> dict[str, Any]:
        """Firmware status fields included in every telemetry packet."""
        return {
            "mode": self.mode.value,
            "payload_enabled": self.payload_enabled,
            "payload_state": self.payload_status,
            "images_captured": self.payload_images,
            "sampling_period_s": self.sampling_period_s,
            "uptime_s": round(self.now_s - self.boot_time_s, 1),
            "boot_count": self.boot_count,
            "last_reset_reason": self.last_reset_reason,
            "safe_mode_reason": self.safe_mode_reason,
            "last_command_id": self.last_command_id,
            "firmware_version": FIRMWARE_VERSION,
        }

    def generate_telemetry(self, now: float) -> Packet:
        """Build a housekeeping telemetry packet."""
        body = self.encoder.build_housekeeping(self.measurements, self.status(), now)
        packet = self.encoder.next_packet(MessageType.TELEMETRY, body, now)
        self._stage(FirmwareStage.GENERATE_TELEMETRY, f"Telemetry seq {packet.sequence}: {len(body['channels'])} channels")
        self._event("TELEMETRY_GENERATED", f"Telemetry packet seq {packet.sequence} built",
                    "TelemetryEncoder.build_housekeeping", ref=f"seq {packet.sequence}", module="firmware/telemetry_encoder.py")
        self.last_telemetry = packet
        return packet

    def transmit_packet(self, packet: Packet, now: float) -> bytes:
        """Encode a packet and hand the bytes to the radio."""
        frame = self.encoder.encode(packet)
        self.last_frame = frame
        self._stage(FirmwareStage.TRANSMIT, f"{packet.msg_type.name} seq {packet.sequence}: {len(frame)} bytes → radio")
        self._event("PACKET_ENCODED", f"{packet.msg_type.name} seq {packet.sequence} encoded ({len(frame)} bytes, CRC appended)",
                    "TelemetryEncoder.encode", ref=f"seq {packet.sequence}", module="firmware/telemetry_encoder.py")
        if packet.msg_type is MessageType.TELEMETRY:
            self.telemetry_sent += 1
        if self.transmit_fn is not None:
            self.transmit_fn(frame, packet, now)
        return frame

    # -------------------------------------------------------------- commands
    def receive_command_frames(self, frames: list[tuple[bytes, Optional[PacketTrace]]], now: float) -> list[CommandExecution]:
        """Validate uplinked frames and handle every usable command."""
        self.now_s = now
        executions = []
        for frame, trace in frames:
            if self.hung or not self.booted:
                if trace is not None:
                    trace.notes.append("Firmware hung: frame arrived but was never processed.")
                continue
            self._stage(FirmwareStage.RECEIVE_COMMAND, f"Frame {len(frame)} bytes from radio")
            received = self.receiver.receive(frame, trace, now)
            if not received.usable or received.packet is None:
                continue
            if received.packet.msg_type is not MessageType.COMMAND:
                continue
            executions.append(self.handle_command(received.packet, now))
        return executions

    def handle_command(self, packet: Packet, now: float) -> CommandExecution:
        """Validate → execute → acknowledge one command packet."""
        record = self.commands.validate(packet, self, now)
        ref = record.command_id
        if record.accepted:
            self._stage(FirmwareStage.VALIDATE_COMMAND, f"{record.code} accepted: {record.reason}")
            self._event("COMMAND_ACCEPTED", f"{record.code} accepted", "CommandHandler.validate", EventStatus.OK, ref,
                        inputs=str(record.params), module="firmware/command_handler.py")
            self.commands.execute(record, self, now)
            self._stage(FirmwareStage.EXECUTE_COMMAND, f"{record.code} → {record.status}")
            self._event("COMMAND_EXECUTED", f"{record.code} executed ({record.status})", "CommandHandler.execute",
                        EventStatus.OK if record.status == "EXECUTED" else EventStatus.ERROR, ref,
                        module="firmware/command_handler.py")
        else:
            self._stage(FirmwareStage.VALIDATE_COMMAND, f"{record.code or '?'} REJECTED: {record.reason}")
            self._event("COMMAND_REJECTED", f"{record.code or 'command'} rejected: {record.reason}", "CommandHandler.validate",
                        EventStatus.WARNING, ref, module="firmware/command_handler.py")
        self.last_command_id = record.command_id
        self.send_acknowledgement(record, now)
        return record

    def send_acknowledgement(self, record: CommandExecution, now: float) -> Packet:
        """Transmit an ACK reporting the command decision and execution."""
        packet = self.encoder.next_packet(MessageType.ACK, record.ack_body(), now)
        self._stage(FirmwareStage.SEND_ACK, f"ACK {record.command_id}: {record.status}")
        self._event("ACK_SENT", f"Acknowledgement for {record.command_id}: {record.status}",
                    "EmbeddedController.send_acknowledgement", ref=record.command_id)
        self.transmit_packet(packet, now)
        return packet

    # -------------------------------------------------------------- services
    def set_payload_power(self, on: bool, reason: str) -> bool:
        """Drive the payload load switch through the GPIO driver."""
        ok = self.gpio.set_enable(self.hw, on)
        if ok:
            self.payload_enabled = on
            self._event("PAYLOAD_SWITCH", f"Payload switch {'ON' if on else 'OFF'} ({reason})", "GpioPayloadDriver.set_enable",
                        EventStatus.OK, module="firmware/device_drivers.py")
        return ok

    def set_mode(self, mode: OperatingMode, reason: str) -> None:
        """Change operating mode; leaving SAFE clears the safe-mode reason."""
        if mode is self.mode:
            return
        previous = self.mode
        self.mode = mode
        if mode is not OperatingMode.SAFE:
            self.safe_mode_reason = ""
        status = EventStatus.WARNING if mode is OperatingMode.SAFE else EventStatus.OK
        self._event("MODE_CHANGED", f"Mode {previous.value} → {mode.value} ({reason})", "EmbeddedController.set_mode", status)

    def request_immediate_telemetry(self) -> None:
        """Make the next scheduler pass sample and transmit immediately."""
        self.immediate_telemetry = True

    def diagnostic_report(self) -> dict[str, Any]:
        """Health information returned by REQUEST_DIAGNOSTIC."""
        report = self.commands.describe_dictionary()
        report.update({
            "firmware_version": FIRMWARE_VERSION,
            "boot_count": self.boot_count,
            "last_reset_reason": self.last_reset_reason,
            "uptime_s": round(self.now_s - self.boot_time_s, 1),
            "telemetry_sent": self.telemetry_sent,
            "sensor_status": {c: m.quality.value for c, m in self.measurements.items()},
            "hardware_interface": self.hw.describe(),
        })
        return report
