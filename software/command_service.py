"""Command service — the ground application's command lifecycle manager (CONTROL).

Every command follows an explicit lifecycle::

    Requested → Validated → Transmitted → Received → Accepted / Rejected
              → Executed → Acknowledged → State Reconciled

* **Requested/Validated** happen on the ground (ICD parameter checks).
* **Transmitted** means the frame left the ground — *not* that it arrived.
* **Received / Accepted / Executed** are reported by the firmware inside the
  acknowledgement (with onboard timestamps).
* **Acknowledged** is when the ground receives that ACK.
* **State Reconciled** is when later telemetry shows the expected effect.

The route depends on the architecture: directly to the uplink (Traditional) or
through the Digital Twin (Digital Twin architecture). Either way the firmware
keeps the final decision.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from communication.icd import COMMAND_DICTIONARY, CommandCode, expected_status_after, validate_command_parameters

LIFECYCLE = ("REQUESTED", "VALIDATED", "TRANSMITTED", "RECEIVED", "ACCEPTED", "EXECUTED", "ACKNOWLEDGED", "RECONCILED")


@dataclass
class CommandRecord:
    """Ground-side lifecycle of one command."""

    command_id: str
    code: str
    params: dict[str, Any]
    route: str
    stages: dict[str, float] = field(default_factory=dict)
    state: str = "REQUESTED"
    outcome: str = "PENDING"  # PENDING, EXECUTED, REJECTED, FAILED, INVALID, NOT_SENT
    reason: str = ""
    expected: dict[str, Any] = field(default_factory=dict)
    advisory: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    def mark(self, stage: str, time_s: float) -> None:
        self.stages.setdefault(stage, time_s)
        self.state = stage


# A route takes (code, params, command_id, now) and returns (transmitted, advisory_text).
CommandRoute = Callable[[CommandCode, dict, str, float], tuple[bool, str]]


class CommandService:
    """Creates command identifiers, validates requests and tracks their lifecycle."""

    def __init__(self, max_records: int = 200) -> None:
        self.records: "OrderedDict[str, CommandRecord]" = OrderedDict()
        self.max_records = max_records
        self._counter = 0

    def new_command_id(self) -> str:
        self._counter += 1
        return f"CMD-{self._counter:04d}"

    def submit(self, code: CommandCode, params: dict[str, Any], route: CommandRoute, route_name: str,
               now: float, command_id: Optional[str] = None) -> CommandRecord:
        """Validate a request and send it through ``route``."""
        record = CommandRecord(command_id or self.new_command_id(), code.value, dict(params), route_name,
                               expected=expected_status_after(code, params))
        record.mark("REQUESTED", now)
        self._store(record)
        errors = validate_command_parameters(code, params)
        if errors:
            record.outcome, record.reason = "INVALID", "; ".join(errors)
            return record
        record.mark("VALIDATED", now)
        transmitted, advisory = route(code, params, record.command_id, now)
        record.advisory = advisory
        if transmitted:
            record.mark("TRANSMITTED", now)
        else:
            record.outcome, record.reason = "NOT_SENT", "route unavailable (link or session down)"
        return record

    def _store(self, record: CommandRecord) -> None:
        self.records[record.command_id] = record
        while len(self.records) > self.max_records:
            self.records.popitem(last=False)

    def apply_ack(self, body: dict[str, Any], received_at: float) -> Optional[CommandRecord]:
        """Update a record from an acknowledgement body."""
        record = self.records.get(str(body.get("command_id")))
        if record is None:
            return None
        received = body.get("received_at")
        if received is not None:
            record.mark("RECEIVED", float(received))
        status = body.get("status")
        record.reason = str(body.get("reason", ""))
        record.result = dict(body.get("result") or {})
        if status == "EXECUTED":
            record.mark("ACCEPTED", float(received or received_at))
            record.mark("EXECUTED", float(body.get("executed_at") or received_at))
            record.outcome = "EXECUTED"
        elif status == "FAILED":
            record.mark("ACCEPTED", float(received or received_at))
            record.outcome = "FAILED"
        else:
            record.outcome = "REJECTED"
        record.mark("ACKNOWLEDGED", received_at)
        if record.outcome == "EXECUTED" and not record.expected:
            record.mark("RECONCILED", received_at)
        return record

    def check_reconciliation(self, status: dict[str, Any], sampled_at: float, now: float) -> list[CommandRecord]:
        """Mark executed commands whose expected effect is visible in telemetry."""
        done = []
        for record in self.records.values():
            if record.outcome != "EXECUTED" or "RECONCILED" in record.stages:
                continue
            executed = record.stages.get("EXECUTED")
            if executed is None or sampled_at < executed:
                continue
            if all(status.get(k) == v for k, v in record.expected.items()):
                record.mark("RECONCILED", now)
                done.append(record)
        return done

    def mark_reconciled(self, command_id: str, now: float) -> None:
        """Reconciliation reported by the Digital Twin."""
        record = self.records.get(command_id)
        if record and "RECONCILED" not in record.stages and record.outcome == "EXECUTED":
            record.mark("RECONCILED", now)

    def history(self) -> list[CommandRecord]:
        return list(self.records.values())

    @staticmethod
    def dictionary() -> list[tuple[str, str, str]]:
        """(code, title, description) for the UI."""
        return [(d.code.value, d.title, d.description) for d in COMMAND_DICTIONARY.values()]
