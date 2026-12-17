"""Ground station application software — the operator's view of the satellite.

Eight fundamental operations
----------------------------
``CONNECT``  establish an application session (demonstration token — *not* security)
``DETECT``   discover subsystems and telemetry channels
``READ``     read the current satellite status through the active architecture
``WRITE``    submit a validated configuration request (sampling period)
``DISPLAY``  present telemetry, health and operational information
``COLLECT``  record telemetry and events locally (memory, optional SQLite)
``ANALYSE``  deterministic statistics, trends and threshold checks
``CONTROL``  send supported commands through the correct route

Architecture dependence
-----------------------
* **Traditional:** this module decodes downlinked packets itself and sends
  commands straight to the uplink. It only knows what the last packet said.
* **Digital Twin:** this module asks the Digital Twin for observed, estimated
  and predicted state and submits command *requests* to the twin, which routes
  them to the uplink.

Every operation returns an :class:`OperationResult` explaining what happened,
which module and function did the work, the data route, the result and how
errors are handled.
"""

from __future__ import annotations

import hashlib
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Optional

from communication.icd import TELEMETRY_CHANNELS, CommandCode
from communication.link_channel import ReceivedFrame
from communication.protocol import MessageType
from config import STALE_FACTOR
from simulation.event_bus import EventBus, EventStatus, Layer
from software.command_service import CommandRecord, CommandRoute, CommandService
from software.mission_control import AlertManager, health_summary, summarize
from software.telemetry_store import TelemetryRecord, TelemetryStore

if TYPE_CHECKING:
    from digital_twin.satellite_twin import SatelliteTwin

MODULE = "software/ground_station.py"
TRADITIONAL = "TRADITIONAL"
DIGITAL_TWIN = "DIGITAL_TWIN"


@dataclass
class OperationResult:
    """Explanation of one ground-software operation (shown in the UI)."""

    operation: str
    what: str
    module: str
    function: str
    inputs: dict[str, Any]
    route: list[str]
    result: Any
    ok: bool
    error: str = ""
    error_handling: str = ""
    time_s: float = 0.0


@dataclass
class DisplayValue:
    """A value prepared for display with its provenance."""

    key: str
    label: str
    value: Optional[float]
    unit: str
    kind: str  # SIMULATED, RECEIVED, ESTIMATED, FORECAST, STALE, INVALID, UNAVAILABLE
    note: str = ""
    decimals: int = 2


@dataclass
class Session:
    """Application session (educational, not secure)."""

    connected: bool = False
    session_id: str = ""
    token: str = ""
    connected_at: Optional[float] = None
    target: str = ""
    count: int = 0


@dataclass
class DirectTelemetry:
    """Latest telemetry decoded directly by the ground software (Traditional)."""

    sequence: int
    sampled_at: float
    received_at: float
    values: dict[str, Optional[float]]
    qualities: dict[str, str]
    status: dict[str, Any] = field(default_factory=dict)


class GroundStation:
    """Ground application: session, data access, recording, analysis and commanding."""

    def __init__(self, bus: Optional[EventBus] = None, store: Optional[TelemetryStore] = None,
                 history_length: int = 4000) -> None:
        self.bus = bus or EventBus()
        self.store = store or TelemetryStore()
        self.commands = CommandService()
        self.alerts = AlertManager()
        self.session = Session()
        self.architecture: Callable[[], str] = lambda: TRADITIONAL
        self.direct_route: Optional[CommandRoute] = None
        self.link_available: Callable[[], bool] = lambda: True
        self.twin: Optional["SatelliteTwin"] = None
        self.direct: Optional[DirectTelemetry] = None
        self.history: deque[tuple] = deque(maxlen=history_length)
        self.diagnostics: Optional[dict[str, Any]] = None
        self.last_operation: Optional[OperationResult] = None
        self.ack_timeout_s = 30.0
        self.now_s = 0.0
        self._last_twin_sequence: Optional[int] = None

    # ------------------------------------------------------------- plumbing
    def _event(self, event_type: str, summary: str, function: str, status: EventStatus = EventStatus.INFO,
               ref: str = "", inputs: str = "", outputs: str = "", module: str = MODULE) -> None:
        self.bus.publish(Layer.SOFTWARE, module, function, event_type, summary, status, ref, inputs, outputs)

    def _finish(self, result: OperationResult) -> OperationResult:
        result.time_s = self.now_s
        self.last_operation = result
        self._event(f"OP_{result.operation}", f"{result.operation}: {'OK' if result.ok else result.error}",
                    result.function, EventStatus.OK if result.ok else EventStatus.WARNING)
        return result

    @property
    def mode(self) -> str:
        return self.architecture()

    def attach_twin(self, twin: "SatelliteTwin") -> None:
        """Connect to the Digital Twin interface (used in Digital Twin architecture)."""
        self.twin = twin
        twin.subscribe(self._on_twin_notification)

    # ---------------------------------------------------- data from downlink
    def on_packet(self, received: ReceivedFrame, now: float) -> None:
        """Traditional architecture: consume a validated downlink packet directly."""
        self.now_s = now
        packet = received.packet
        if packet is None or not received.usable:
            return
        if packet.msg_type is MessageType.ACK:
            self._apply_ack(packet.payload, now)
            return
        if packet.msg_type is not MessageType.TELEMETRY:
            return
        body = packet.payload
        sampled_at = float(body.get("sampled_at", packet.timestamp))
        if self.direct is not None and sampled_at <= self.direct.sampled_at:
            self._event("LATE_TELEMETRY", f"Older telemetry seq {packet.sequence} not displayed", "GroundStation.on_packet",
                        EventStatus.WARNING, f"seq {packet.sequence}")
            return
        channels = body.get("channels", {})
        values = {c: (i.get("value") if i.get("quality") == "VALID" else None) for c, i in channels.items()}
        qualities = {c: i.get("quality", "VALID") for c, i in channels.items()}
        self.direct = DirectTelemetry(packet.sequence, sampled_at, now, values, qualities, dict(body.get("status", {})))
        if self.session.connected:
            self._record(packet.sequence, sampled_at, now, values, qualities, self.direct.status, "DIRECT")
        for record in self.commands.check_reconciliation(self.direct.status, sampled_at, now):
            self._event("COMMAND_RECONCILED", f"{record.code} effect confirmed by telemetry", "CommandService.check_reconciliation",
                        EventStatus.OK, record.command_id, module="software/command_service.py")

    def _record(self, sequence: int, sampled_at: float, now: float, values: dict, qualities: dict, status: dict,
                source: str) -> None:
        self.store.add(TelemetryRecord(sampled_at, now, sequence, source, dict(values), dict(qualities), dict(status)))
        self.history.append((sampled_at, values.get("BATT_V"), values.get("BATT_SOC"), values.get("TEMP_OBC"),
                             values.get("TEMP_BATT"), values.get("SOLAR_P"), values.get("LOAD_P")))
        for alert in self.alerts.evaluate(now, values):
            self.store.add_event(now, "ALERT", f"{alert.severity}: {alert.message} ({alert.channel}={alert.value})")
            self._event("ALERT_RAISED", f"{alert.severity}: {alert.message}", "AlertManager.evaluate",
                        EventStatus.WARNING if alert.severity == "CAUTION" else EventStatus.ERROR, alert.channel,
                        module="software/mission_control.py")
        self._event("DISPLAY_UPDATED", f"Dashboard state updated from {source.lower().replace('_', ' ')} seq {sequence}",
                    "GroundStation._record", EventStatus.OK, f"seq {sequence}")

    def _apply_ack(self, body: dict[str, Any], now: float) -> None:
        record = self.commands.apply_ack(body, now)
        if record is None:
            return
        if record.code == CommandCode.REQUEST_DIAGNOSTIC.value and record.outcome == "EXECUTED":
            self.diagnostics = dict(record.result)
        self.store.add_event(now, "ACK", f"{record.command_id} {record.code}: {record.outcome} {record.reason}")
        self._event("ACK_PROCESSED", f"{record.command_id} {record.code} → {record.outcome}", "CommandService.apply_ack",
                    EventStatus.OK if record.outcome == "EXECUTED" else EventStatus.WARNING, record.command_id,
                    module="software/command_service.py")

    def _on_twin_notification(self, kind: str, data: dict[str, Any]) -> None:
        if self.mode != DIGITAL_TWIN:
            return
        if kind == "ACK":
            self._apply_ack(data["body"], data["received_at"])
        elif kind == "RECONCILED":
            self.commands.mark_reconciled(data["command_id"], data["time"])

    # ------------------------------------------------------------- per step
    def update(self, now: float) -> None:
        """Stage 8 of the simulation step: pull twin data, check command timeouts."""
        self.now_s = now
        if self.mode == DIGITAL_TWIN and self.twin is not None and self.session.connected:
            obs = self.twin.sync.latest
            if obs is not None and obs.sequence != self._last_twin_sequence:
                self._last_twin_sequence = obs.sequence
                values = {c: v.value if v.valid else None for c, v in obs.values.items()}
                qualities = {c: v.quality for c, v in obs.values.items()}
                self._record(obs.sequence, obs.sampled_at, now, values, qualities, obs.status, "DIGITAL_TWIN")
        for record in self.commands.records.values():
            sent = record.stages.get("TRANSMITTED")
            if record.outcome == "PENDING" and sent is not None and now - sent > self.ack_timeout_s:
                record.outcome = "TIMEOUT"
                record.reason = f"no acknowledgement within {self.ack_timeout_s:.0f} s (lost frame or link down)"
                self._event("COMMAND_TIMEOUT", f"{record.command_id} {record.code}: no ACK", "GroundStation.update",
                            EventStatus.ERROR, record.command_id)

    # --------------------------------------------------------- data access
    def latest_observation(self) -> Optional[tuple[float, dict[str, Optional[float]], dict[str, str], dict[str, Any], int]]:
        """(sampled_at, values, qualities, status, sequence) through the active architecture."""
        if self.mode == DIGITAL_TWIN:
            if self.twin is None or self.twin.sync.latest is None:
                return None
            obs = self.twin.sync.latest
            return (obs.sampled_at, {c: v.value if v.valid else None for c, v in obs.values.items()},
                    {c: v.quality for c, v in obs.values.items()}, obs.status, obs.sequence)
        if self.direct is None:
            return None
        d = self.direct
        return d.sampled_at, d.values, d.qualities, d.status, d.sequence

    def data_age(self, now: float) -> Optional[float]:
        latest = self.latest_observation()
        return None if latest is None else max(0.0, now - latest[0])

    def is_fresh(self, now: float) -> bool:
        latest = self.latest_observation()
        if latest is None:
            return False
        period = float(latest[3].get("sampling_period_s", 5) or 5)
        return now - latest[0] <= STALE_FACTOR * period

    def current_view(self, now: float) -> list[DisplayValue]:
        """Values to display, each tagged with its provenance."""
        out: list[DisplayValue] = []
        latest = self.latest_observation()
        connected = self.session.connected
        period = float(latest[3].get("sampling_period_s", 5) or 5) if latest else 5.0
        age = None if latest is None else now - latest[0]
        for channel, definition in TELEMETRY_CHANNELS.items():
            if latest is None or not connected:
                out.append(DisplayValue(channel, definition.name, None, definition.unit, "UNAVAILABLE",
                                        "not connected" if not connected else "no telemetry yet", definition.decimals))
                continue
            value = latest[1].get(channel)
            quality = latest[2].get(channel, "MISSING")
            if quality != "VALID":
                kind, note = "INVALID", quality
            elif age is not None and age > STALE_FACTOR * period:
                kind, note = "STALE", f"last known, {age:.0f} s old"
            else:
                kind, note = "RECEIVED", f"{age:.0f} s old" if age is not None else ""
            out.append(DisplayValue(channel, definition.name, value, definition.unit, kind, note, definition.decimals))
        if self.mode == DIGITAL_TWIN and self.twin is not None and self.twin.estimate is not None and connected:
            est = self.twin.estimate
            out.append(DisplayValue("EST_SOC", "Estimated SOC (twin)", est.soc_percent, "%", "ESTIMATED",
                                    f"± {est.soc_uncertainty_percent:.1f} %; {est.basis}"))
            out.append(DisplayValue("EST_TEMP", "Estimated temperature (twin)", est.temperature_c, "°C", "ESTIMATED",
                                    f"± {est.temperature_uncertainty_c:.1f} °C"))
            out.append(DisplayValue("EST_NET", "Estimated net power (twin)", est.net_power_w, "W", "ESTIMATED", est.basis))
            prediction = self.twin.last_prediction
            if prediction is not None:
                out.append(DisplayValue("FC_MIN_SOC", "Forecast minimum SOC", prediction.min_soc, "%", "FORECAST",
                                        f"next {(prediction.times[-1] - prediction.times[0]) / 60:.0f} min"))
                ttt = prediction.time_to_threshold_s
                out.append(DisplayValue("FC_TTT", f"Time to {prediction.threshold_percent:.0f} % SOC",
                                        None if ttt is None else ttt / 60.0, "min", "FORECAST",
                                        "not reached in horizon" if ttt is None else "forecast"))
        elif self.mode == TRADITIONAL:
            out.append(DisplayValue("EST_SOC", "Estimated SOC / forecast", None, "", "UNAVAILABLE",
                                    "requires a model — switch to Digital Twin architecture"))
        return out

    # ===================================================== the 8 operations
    def connect(self, now: float) -> OperationResult:
        """CONNECT: establish an application session through the active architecture."""
        self.now_s = now
        if self.mode == DIGITAL_TWIN:
            route = ["Ground application", "Digital Twin interface (local service)"]
            target = "Digital Twin interface"
            available = self.twin is not None
        else:
            route = ["Ground application", "Ground segment receiver", "Radio link"]
            target = "Satellite via radio link"
            available = self.link_available()
        if not available:
            return self._finish(OperationResult(
                "CONNECT", "Establish an application session.", MODULE, "GroundStation.connect", {"target": target},
                route, None, False, "radio link unavailable (no contact)",
                "Session stays disconnected; retry when the link is restored."))
        self.session.count += 1
        session_id = f"S{self.session.count:03d}"
        token = hashlib.sha256(f"{session_id}:{now:.3f}:demo".encode()).hexdigest()[:16]
        self.session = Session(True, session_id, token, now, target, self.session.count)
        result = {"session_id": session_id, "demo_token": token, "target": target, "connected_at_s": round(now, 1),
                  "note": "Demonstration token only — real missions use authenticated, encrypted links."}
        return self._finish(OperationResult(
            "CONNECT", "Establish an application session.", MODULE, "GroundStation.connect", {"target": target},
            route, result, True, error_handling="If the link is down the session is refused; no data is shown."))

    def disconnect(self, now: float) -> OperationResult:
        """End the application session (simulation keeps running)."""
        self.now_s = now
        self.session.connected = False
        return self._finish(OperationResult("CONNECT", "Close the application session.", MODULE, "GroundStation.disconnect",
                                            {}, ["Ground application"], {"connected": False}, True))

    def detect(self, now: float) -> OperationResult:
        """DETECT: discover subsystems and telemetry channels."""
        self.now_s = now
        if self.mode == DIGITAL_TWIN and self.twin is not None:
            asset = self.twin.describe_asset()
            return self._finish(OperationResult(
                "DETECT", "Discover subsystem identifiers and telemetry channels.", "digital_twin/satellite_twin.py",
                "SatelliteTwin.describe_asset", {}, ["Ground application", "Digital Twin asset model"], asset, True,
                error_handling="Answered immediately from the twin's synchronized asset model; no uplink needed."))
        if not self.session.connected:
            return self._finish(OperationResult(
                "DETECT", "Discover subsystem identifiers and telemetry channels.", MODULE, "GroundStation.detect", {},
                ["Ground application"], None, False, "not connected", "Press CONNECT first."))
        record = self.control(CommandCode.REQUEST_DIAGNOSTIC, {}, now, operation="DETECT")
        known = sorted(self.direct.values) if self.direct else []
        return self._finish(OperationResult(
            "DETECT", "Discover subsystem identifiers and telemetry channels.", MODULE, "GroundStation.detect",
            {"command": "REQUEST_DIAGNOSTIC"}, ["Ground application", "Uplink", "Firmware", "Downlink (ACK)"],
            {"diagnostic_command": record.command_id, "channels_seen_in_telemetry": known,
             "note": "Full subsystem list arrives in the acknowledgement (see Command history)."},
            record.outcome not in ("INVALID", "NOT_SENT"), record.reason,
            "Traditional software must ask the satellite; the answer arrives asynchronously in the ACK."))

    def read(self, now: float) -> OperationResult:
        """READ: current satellite status through the active architecture."""
        self.now_s = now
        latest = self.latest_observation()
        if self.mode == DIGITAL_TWIN:
            route = ["Ground application", "Digital Twin interface", "Observed + estimated state"]
            module, function = "digital_twin/satellite_twin.py", "SatelliteTwin (sync.latest, estimate)"
        else:
            route = ["Ground application", "Last decoded downlink telemetry"]
            module, function = MODULE, "GroundStation.latest_observation"
        if not self.session.connected or latest is None:
            return self._finish(OperationResult("READ", "Read current satellite status.", module, function, {}, route, None,
                                                False, "not connected" if not self.session.connected else "no telemetry yet",
                                                "Nothing is invented: the UI shows 'unavailable' until data exists."))
        result = {"sequence": latest[4], "sampled_at_s": round(latest[0], 1), "age_s": round(now - latest[0], 1),
                  "values": latest[1], "status": latest[3]}
        if self.mode == DIGITAL_TWIN and self.twin and self.twin.estimate:
            est = self.twin.estimate
            result["estimate"] = {"soc_percent": round(est.soc_percent, 2), "temperature_c": round(est.temperature_c, 2),
                                  "basis": est.basis, "sync_status": self.twin.sync.status(now).value}
        return self._finish(OperationResult("READ", "Read current satellite status.", module, function, {}, route, result,
                                            True, error_handling="Stale values are labelled with their age."))

    def write(self, parameter: str, value: Any, now: float) -> OperationResult:
        """WRITE: submit a configuration request (validated before sending)."""
        self.now_s = now
        if parameter != "sampling_period_s":
            return self._finish(OperationResult("WRITE", "Submit a configuration request.", MODULE, "GroundStation.write",
                                                {parameter: value}, ["Ground application"], None, False,
                                                f"unsupported parameter '{parameter}'", "Only sampling_period_s is writable."))
        try:
            period = int(value)
        except (TypeError, ValueError):
            return self._finish(OperationResult("WRITE", "Submit a configuration request.", MODULE, "GroundStation.write",
                                                {parameter: value}, ["Ground application"], None, False,
                                                "value is not an integer", "Request rejected before transmission."))
        record = self.control(CommandCode.SET_SAMPLING, {"period_s": period}, now, operation="WRITE")
        return self._finish(OperationResult(
            "WRITE", "Submit a configuration request.", "software/command_service.py", "CommandService.submit",
            {"period_s": period}, self.route_description(), {"command_id": record.command_id, "state": record.state,
                                                             "outcome": record.outcome},
            record.outcome not in ("INVALID", "NOT_SENT"), record.reason,
            "ICD range check on the ground; firmware re-validates; telemetry confirms the new period."))

    def display(self, now: float) -> OperationResult:
        """DISPLAY: prepare telemetry, health and operational information."""
        self.now_s = now
        view = self.current_view(now)
        latest = self.latest_observation()
        values = latest[1] if latest else {}
        health = health_summary(values, self.alerts.active, self.link_available(), self.is_fresh(now) and self.session.connected)
        result = {"health": health, "values": {v.key: (None if v.value is None else round(v.value, v.decimals), v.kind)
                                               for v in view}}
        return self._finish(OperationResult("DISPLAY", "Present telemetry, health and operational information.", MODULE,
                                            "GroundStation.current_view", {}, self.route_description(), result, True,
                                            error_handling="Each value carries its provenance (received, stale, estimated…)."))

    def collect(self, enable: Optional[bool], now: float) -> OperationResult:
        """COLLECT: switch local recording on/off and report what is stored."""
        self.now_s = now
        if enable is not None:
            self.store.recording = enable
        result = {"recording": self.store.recording, "telemetry_records": len(self.store.records),
                  "events": len(self.store.events), "sqlite_rows": self.store.database_row_count()}
        return self._finish(OperationResult("COLLECT", "Record telemetry and engineering events locally.",
                                            "software/telemetry_store.py", "TelemetryStore.add", {"enable": enable},
                                            ["Ground application", "TelemetryStore (bounded memory / SQLite)"], result, True,
                                            error_handling="History is bounded so memory cannot grow without limit."))

    def analyse(self, now: float) -> OperationResult:
        """ANALYSE: deterministic statistics, trends and threshold checks."""
        self.now_s = now
        rows = list(self.history)[-360:]
        if len(rows) < 2:
            return self._finish(OperationResult("ANALYSE", "Deterministic engineering analytics.", "software/mission_control.py",
                                                "summarize", {"window": "last 360 samples"}, ["TelemetryStore"], None,
                                                False, "need at least two telemetry samples", "Collect more data first."))
        times = [r[0] for r in rows]
        trends = {}
        for index, channel in ((1, "BATT_V"), (2, "BATT_SOC"), (3, "TEMP_OBC"), (5, "SOLAR_P"), (6, "LOAD_P")):
            t = summarize(channel, times, [r[index] for r in rows], TELEMETRY_CHANNELS[channel].unit)
            trends[channel] = {"samples": t.samples, "min": _r(t.minimum), "max": _r(t.maximum), "mean": _r(t.mean),
                               "trend_per_hour": _r(t.slope_per_hour)}
        energy_wh = 0.0
        for prev, cur in zip(rows, rows[1:]):
            if prev[5] is not None and prev[6] is not None:
                energy_wh += (prev[5] - prev[6]) * (cur[0] - prev[0]) / 3600.0
        result = {"window_s": round(times[-1] - times[0], 1), "trends": trends, "net_energy_wh": round(energy_wh, 3),
                  "active_alerts": [f"{a.severity}: {a.message}" for a in self.alerts.active.values()]}
        if self.mode == DIGITAL_TWIN and self.twin and self.twin.last_prediction:
            p = self.twin.last_prediction
            result["twin_forecast"] = {"min_soc": round(p.min_soc, 2), "energy_deficit_wh": round(p.energy_deficit_wh, 2),
                                       "time_to_threshold_min": None if p.time_to_threshold_s is None
                                       else round(p.time_to_threshold_s / 60, 1)}
        return self._finish(OperationResult("ANALYSE", "Deterministic engineering analytics.", "software/mission_control.py",
                                            "summarize / linear_trend", {"window": f"{len(rows)} samples"},
                                            self.route_description(), result, True,
                                            error_handling="Missing samples are skipped; trends need ≥ 2 points."))

    def control(self, code: CommandCode, params: dict[str, Any], now: float, operation: str = "CONTROL") -> CommandRecord:
        """CONTROL: send a supported command through the active route."""
        self.now_s = now
        route, name = self._route()
        record = self.commands.submit(code, params, route, name, now)
        self.store.add_event(now, "COMMAND", f"{record.command_id} {record.code} {params} → {record.state}/{record.outcome}")
        status = EventStatus.INFO if record.outcome == "PENDING" else EventStatus.WARNING
        self._event("COMMAND_REQUESTED", f"{record.code} requested via {name}: {record.state}"
                    + (f" ({record.reason})" if record.reason else ""), "CommandService.submit", status,
                    record.command_id, inputs=str(params), module="software/command_service.py")
        if operation == "CONTROL":
            self._finish(OperationResult(
                "CONTROL", "Send a supported satellite command.", "software/command_service.py", "CommandService.submit",
                {"code": code.value, **params}, self.route_description(),
                {"command_id": record.command_id, "state": record.state, "outcome": record.outcome,
                 "advisory": record.advisory}, record.outcome not in ("INVALID", "NOT_SENT"), record.reason,
                "Transmission is not execution: watch the ACK and the reconciliation stage."))
        return record

    def _route(self) -> tuple[CommandRoute, str]:
        if not self.session.connected:
            return (lambda *a: (False, "")), "no session"
        if self.mode == DIGITAL_TWIN and self.twin is not None:
            twin = self.twin

            def via_twin(code: CommandCode, params: dict, command_id: str, now: float) -> tuple[bool, str]:
                record = twin.submit_command(code, params, command_id, now)
                return record.transmitted, record.advisory

            return via_twin, "Digital Twin → uplink"
        if self.direct_route is None:
            return (lambda *a: (False, "")), "no uplink"
        return self.direct_route, "direct uplink"

    def route_description(self) -> list[str]:
        if self.mode == DIGITAL_TWIN:
            return ["Ground application", "Digital Twin", "Uplink / Downlink", "Firmware", "Hardware"]
        return ["Ground application", "Uplink / Downlink", "Firmware", "Hardware"]

    def reset(self) -> None:
        """Forget runtime state (simulation reset)."""
        self.store.clear()
        self.commands = CommandService()
        self.alerts.clear()
        self.direct = None
        self.history.clear()
        self.diagnostics = None
        self.last_operation = None
        self._last_twin_sequence = None


def _r(value: Optional[float], digits: int = 4) -> Optional[float]:
    return None if value is None else round(value, digits)
