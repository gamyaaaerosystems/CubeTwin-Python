"""Command handler — onboard validation and execution of telecommands.

The firmware is the **final authority** on what the satellite does. Even if the
ground software and the Digital Twin both checked a command, the firmware
checks again, because only the firmware knows the satellite's state *right
now*. The checks, in order:

1. Structure: ``command_id``, ``code`` and ``params`` present.
2. Known command: the code exists in the ICD command dictionary.
3. Parameters: types and ranges match the ICD.
4. Duplicates: a command identifier is executed at most once.
5. Safety: :class:`firmware.safety_manager.SafetyManager` rules.

Only then is the command executed, and an acknowledgement (ACK) reports the
decision, the reason and the times of reception and execution.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from communication.icd import COMMAND_DICTIONARY, SUBSYSTEMS, TELEMETRY_CHANNELS, CommandCode, OperatingMode, validate_command_parameters
from communication.protocol import Packet
from firmware.safety_manager import SafetyManager

if TYPE_CHECKING:
    from firmware.embedded_controller import EmbeddedController


@dataclass
class CommandExecution:
    """Onboard record of one received command."""

    command_id: str
    code: str
    params: dict[str, Any]
    received_at: float
    accepted: bool = False
    reason: str = ""
    executed_at: Optional[float] = None
    status: str = "RECEIVED"  # RECEIVED → REJECTED | EXECUTED | FAILED
    result: dict[str, Any] = field(default_factory=dict)

    def ack_body(self) -> dict[str, Any]:
        """Body of the acknowledgement packet."""
        return {
            "kind": "ACK",
            "command_id": self.command_id,
            "code": self.code,
            "status": self.status,
            "reason": self.reason,
            "received_at": round(self.received_at, 3),
            "executed_at": None if self.executed_at is None else round(self.executed_at, 3),
            "result": self.result,
        }


class CommandHandler:
    """Validates and executes commands decoded from uplink frames."""

    def __init__(self, safety: SafetyManager, memory: int = 256) -> None:
        self.safety = safety
        self._executed_ids: deque[str] = deque(maxlen=memory)
        self.history: deque[CommandExecution] = deque(maxlen=100)

    # ------------------------------------------------------------- validation
    def validate(self, packet: Packet, controller: "EmbeddedController", now: float) -> CommandExecution:
        """Run all onboard checks; returns the execution record with a decision."""
        payload = packet.payload
        command_id = str(payload.get("command_id", "")) or f"anon-{packet.sequence}"
        code_text = str(payload.get("code", ""))
        params = payload.get("params", {})
        record = CommandExecution(command_id, code_text, params if isinstance(params, dict) else {}, now)
        self.history.append(record)

        def reject(reason: str) -> CommandExecution:
            record.status, record.reason, record.accepted = "REJECTED", reason, False
            return record

        if "command_id" not in payload or "code" not in payload:
            return reject("malformed command: command_id and code are required")
        if not isinstance(params, dict):
            return reject("malformed command: params must be an object")
        try:
            code = CommandCode(code_text)
        except ValueError:
            return reject(f"unsupported command '{code_text}'")
        errors = validate_command_parameters(code, params)
        if errors:
            return reject("invalid parameters: " + "; ".join(errors))
        if command_id in self._executed_ids:
            return reject("duplicate command identifier — already executed, not repeated")
        decision = self.safety.check_command(code, params, controller.mode, controller.measurements)
        if not decision.allowed:
            return reject(f"safety rule: {decision.reason}")
        record.accepted = True
        record.reason = decision.reason
        return record

    # -------------------------------------------------------------- execution
    def execute(self, record: CommandExecution, controller: "EmbeddedController", now: float) -> CommandExecution:
        """Perform an accepted command through firmware services and drivers."""
        if not record.accepted:
            return record
        code = CommandCode(record.code)
        result: dict[str, Any] = {}
        ok = True
        if code is CommandCode.PAYLOAD_ON:
            ok = controller.set_payload_power(True, f"command {record.command_id}")
        elif code is CommandCode.PAYLOAD_OFF:
            ok = controller.set_payload_power(False, f"command {record.command_id}")
        elif code is CommandCode.SET_MODE:
            controller.set_mode(OperatingMode(record.params["mode"]), f"command {record.command_id}")
        elif code is CommandCode.SET_SAMPLING:
            controller.sampling_period_s = int(record.params["period_s"])
            result["sampling_period_s"] = controller.sampling_period_s
        elif code is CommandCode.REQUEST_TELEMETRY:
            controller.request_immediate_telemetry()
            result["telemetry"] = "scheduled for immediate transmission"
        elif code is CommandCode.REQUEST_DIAGNOSTIC:
            result = controller.diagnostic_report()
        record.executed_at = now
        record.status = "EXECUTED" if ok else "FAILED"
        if not ok:
            record.reason = "hardware did not acknowledge the register write"
        record.result = result
        self._executed_ids.append(record.command_id)
        return record

    @staticmethod
    def describe_dictionary() -> dict[str, Any]:
        """Subsystems, telemetry channels and commands (used in diagnostics)."""
        return {
            "subsystems": SUBSYSTEMS,
            "channels": {k: {"unit": v.unit, "subsystem": v.subsystem} for k, v in TELEMETRY_CHANNELS.items()},
            "commands": [c.value for c in COMMAND_DICTIONARY],
        }
