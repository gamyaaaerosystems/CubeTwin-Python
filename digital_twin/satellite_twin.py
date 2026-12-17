"""Satellite Digital Twin — the virtual representation and intelligence layer.

Position in the Digital Twin architecture::

    Hardware ↔ Firmware ↔ Uplink/Downlink ↔ [ Satellite Digital Twin ] ↔ Application software

Responsibilities
----------------
* **Synchronise** an *observed state* from validated telemetry (never from the
  simulator's hardware object — the twin has no reference to it).
* **Estimate** the current state continuously with independent physics models
  (battery energy, lumped thermal), correcting the estimate whenever telemetry
  arrives: ``estimate ← model + K × (measurement − model)``.
* **Track freshness** and keep estimating — with growing uncertainty — when
  telemetry stops (communication loss), then **reconcile** when it returns.
* **Predict** future behaviour and run isolated **what-if** analyses.
* **Detect anomalies** by comparing observations with expectations.
* **Route command requests** from application software to the uplink and
  follow them until their effect is visible in telemetry.

What it is *not*: the twin never replaces onboard firmware, the radio or
safety-critical control. The firmware still validates every command.
"""

from __future__ import annotations

import copy
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Optional

from communication.icd import SUBSYSTEMS, TELEMETRY_CHANNELS, CommandCode, expected_status_after
from communication.link_channel import ReceivedFrame
from communication.protocol import MessageType
from digital_twin.anomaly_detection import Anomaly, AnomalyDetector
from digital_twin.battery_model import expected_terminal_voltage, propagate_soc, soc_from_ocv
from digital_twin.prediction import (
    PredictionResult,
    PredictionScenario,
    PredictionValidator,
    TwinInitialState,
    TwinModelParameters,
    predict,
)
from digital_twin.state_synchronization import Freshness, ObservedState, StateSynchronizer, SyncStatus
from digital_twin.thermal_model import propagate_temperature
from simulation.event_bus import EventBus, EventStatus, Layer

MODULE = "digital_twin/satellite_twin.py"

# Command sender provided by the communication layer: (code, params, command_id, now) -> transmitted?
UplinkSender = Callable[[CommandCode, dict, str, float], bool]


@dataclass
class EstimatedState:
    """The twin's continuously propagated best estimate of the satellite."""

    time_s: float
    soc_percent: float
    temperature_c: float
    battery_voltage_v: float
    generation_w: float
    consumption_w: float
    net_power_w: float
    sunlit: bool
    payload_state: str
    payload_enabled: bool
    mode: str
    basis: str
    soc_uncertainty_percent: float = 0.5
    temperature_uncertainty_c: float = 0.5


@dataclass
class TwinCommandRecord:
    """Twin-side tracking of a routed command."""

    command_id: str
    code: str
    params: dict[str, Any]
    requested_at: float
    transmitted: bool
    advisory: str = ""
    ack_status: str = ""
    ack_reason: str = ""
    acknowledged_at: Optional[float] = None
    executed_at: Optional[float] = None
    reconciled_at: Optional[float] = None
    expected: dict[str, Any] = field(default_factory=dict)


@dataclass
class Reconciliation:
    """Comparison made when telemetry returns after a communication gap."""

    time_s: float
    gap_s: float
    model_soc: float
    observed_soc: Optional[float]
    model_temperature: float
    observed_temperature: Optional[float]

    @property
    def soc_error(self) -> Optional[float]:
        return None if self.observed_soc is None else self.observed_soc - self.model_soc


TwinListener = Callable[[str, dict[str, Any]], None]


class SatelliteTwin:
    """Digital Twin of the reference 3U CubeSat."""

    def __init__(
        self,
        params: Optional[TwinModelParameters] = None,
        uplink_sender: Optional[UplinkSender] = None,
        bus: Optional[EventBus] = None,
        history_length: int = 4000,
    ) -> None:
        self.params = params or TwinModelParameters()
        self.uplink_sender = uplink_sender
        self.bus = bus or EventBus()
        self.sync = StateSynchronizer()
        self.detector = AnomalyDetector()
        self.validator = PredictionValidator()
        self.scenario = PredictionScenario()
        self.soc_gain = 0.7
        self.temperature_gain = 0.7
        self.uncertainty_growth_soc_per_hour = 2.0
        self.uncertainty_growth_temp_per_hour = 3.0
        self.estimate: Optional[EstimatedState] = None
        self.last_prediction: Optional[PredictionResult] = None
        self.prediction_interval_s = 30.0
        self._last_prediction_time: Optional[float] = None
        self.history: deque[tuple] = deque(maxlen=history_length)
        self._estimate_trace: deque[tuple[float, float, float]] = deque(maxlen=900)
        self.commands: dict[str, TwinCommandRecord] = {}
        self.reconciliations: deque[Reconciliation] = deque(maxlen=20)
        self.listeners: list[TwinListener] = []
        self.in_data_path = False
        self._last_status: Optional[SyncStatus] = None
        self.telemetry_ingested = 0
        self.now_s = 0.0

    # ------------------------------------------------------------- utilities
    def _event(self, event_type: str, summary: str, function: str, status: EventStatus = EventStatus.INFO,
               ref: str = "", inputs: str = "", outputs: str = "", module: str = MODULE) -> None:
        self.bus.publish(Layer.TWIN, module, function, event_type, summary, status, ref, inputs, outputs)

    def subscribe(self, listener: TwinListener) -> None:
        """Register a callback for ACK / RECONCILED / ANOMALY notifications."""
        self.listeners.append(listener)

    def _notify(self, kind: str, data: dict[str, Any]) -> None:
        for listener in list(self.listeners):
            listener(kind, data)

    def _model_at(self, time_s: float) -> Optional[tuple[float, float]]:
        """Model estimate (SOC, temperature) at or just before ``time_s``."""
        best = None
        for t, soc, temp in reversed(self._estimate_trace):
            if t <= time_s + 1e-9:
                best = (soc, temp)
                break
        return best

    # ---------------------------------------------------------------- ingest
    def ingest(self, received: ReceivedFrame, now: float) -> None:
        """Consume one validated downlink packet (telemetry or acknowledgement)."""
        self.now_s = now
        packet = received.packet
        if packet is None or not received.usable:
            return
        if packet.msg_type is MessageType.ACK:
            self._handle_ack(packet.payload, now)
        elif packet.msg_type is MessageType.TELEMETRY:
            self._handle_telemetry(received, now)

    def _handle_telemetry(self, received: ReceivedFrame, now: float) -> None:
        packet = received.packet
        assert packet is not None
        model_prior = self._model_at(float(packet.payload.get("sampled_at", packet.timestamp)))
        result = self.sync.apply(packet, now, received.verdict)
        if not result.applied or result.state is None:
            self._event("LATE_TELEMETRY", f"Telemetry seq {packet.sequence} older than current state — history only",
                        "StateSynchronizer.apply", EventStatus.WARNING, f"seq {packet.sequence}",
                        module="digital_twin/state_synchronization.py")
            return
        self.telemetry_ingested += 1
        obs = result.state
        self._event("TWIN_SYNCHRONIZED", f"Observed state synchronized from seq {obs.sequence} ({result.reason})",
                    "StateSynchronizer.apply", EventStatus.OK, f"seq {obs.sequence}",
                    outputs=obs.quality_summary, module="digital_twin/state_synchronization.py")
        if self.estimate is None:
            self._initialise_estimate(obs, now)
        else:
            self._correct_estimate(obs, model_prior, now)
        if result.recovered_after_s is not None and model_prior is not None:
            rec = Reconciliation(now, result.recovered_after_s, model_prior[0], obs.value("BATT_SOC"), model_prior[1],
                                 self._observed_temperature(obs))
            self.reconciliations.append(rec)
            err = "n/a" if rec.soc_error is None else f"{rec.soc_error:+.2f} %"
            self._event("STATE_RECONCILED", f"Telemetry restored after {rec.gap_s:.0f} s; model-vs-observed SOC error {err}",
                        "SatelliteTwin._handle_telemetry", EventStatus.OK)
        expected_load = self.params.expected_load_w(str(obs.status.get("payload_state", "OFF")))
        raised, resolved = self.detector.evaluate(
            now, obs, expected_load,
            None if model_prior is None else model_prior[0],
            None if model_prior is None else model_prior[1],
        )
        self._report_anomalies(raised, resolved)
        for record in self.validator.validate(obs.sampled_at, obs.value("BATT_SOC"), self._observed_temperature(obs)):
            err = record.soc_error
            self._event("PREDICTION_VALIDATED",
                        f"Prediction made at {record.made_at:.0f} s validated at {record.matched_time:.0f} s: "
                        f"SOC error {err:+.3f} %" if err is not None else "Prediction validated (SOC unavailable)",
                        "PredictionValidator.validate", EventStatus.OK, module="digital_twin/prediction.py")
        self._check_command_reconciliation(obs, now)

    @staticmethod
    def _observed_temperature(obs: ObservedState) -> Optional[float]:
        values = [v for v in (obs.value("TEMP_OBC"), obs.value("TEMP_BATT")) if v is not None]
        return sum(values) / len(values) if values else None

    def _initialise_estimate(self, obs: ObservedState, now: float) -> None:
        soc = obs.value("BATT_SOC")
        basis = "fuel gauge"
        if soc is None and obs.value("BATT_V") is not None:
            soc = soc_from_ocv(obs.value("BATT_V"))
            basis = "voltage lookup"
        temperature = self._observed_temperature(obs)
        self.estimate = EstimatedState(
            time_s=now, soc_percent=soc if soc is not None else 50.0,
            temperature_c=temperature if temperature is not None else 15.0,
            battery_voltage_v=obs.value("BATT_V") or 0.0, generation_w=obs.value("SOLAR_P") or 0.0,
            consumption_w=obs.value("LOAD_P") or self.params.base_consumption_w, net_power_w=0.0,
            sunlit=(obs.value("SUN_SENSOR") or 0.0) > 0.5,
            payload_state=str(obs.status.get("payload_state", "OFF")),
            payload_enabled=bool(obs.status.get("payload_enabled", False)),
            mode=str(obs.status.get("mode", "?")), basis=f"initialised from telemetry ({basis})",
            soc_uncertainty_percent=1.0 if basis == "fuel gauge" else 8.0,
        )
        self._event("TWIN_INITIALISED", f"Estimate initialised: SOC {self.estimate.soc_percent:.1f} % ({basis})",
                    "SatelliteTwin._initialise_estimate", EventStatus.OK)

    def _correct_estimate(self, obs: ObservedState, model_prior: Optional[tuple[float, float]], now: float) -> None:
        est = self.estimate
        assert est is not None
        soc = obs.value("BATT_SOC")
        if soc is not None:
            innovation = soc - (model_prior[0] if model_prior else est.soc_percent)
            est.soc_percent += self.soc_gain * innovation
            est.soc_uncertainty_percent = max(0.3, est.soc_uncertainty_percent * (1 - self.soc_gain) + 0.3)
        temperature = self._observed_temperature(obs)
        if temperature is not None:
            innovation = temperature - (model_prior[1] if model_prior else est.temperature_c)
            est.temperature_c += self.temperature_gain * innovation
            est.temperature_uncertainty_c = max(0.2, est.temperature_uncertainty_c * (1 - self.temperature_gain) + 0.2)
        est.payload_state = str(obs.status.get("payload_state", est.payload_state))
        est.payload_enabled = bool(obs.status.get("payload_enabled", est.payload_enabled))
        est.mode = str(obs.status.get("mode", est.mode))

    # --------------------------------------------------------------- advance
    def advance(self, now: float, dt: float) -> None:
        """Propagate the estimate by one simulation step and refresh predictions."""
        self.now_s = now
        status = self.sync.status(now)
        if status is not self._last_status:
            self._on_status_change(status, now)
        self.sync.note_time(now)
        est = self.estimate
        if est is None:
            return
        obs = self.sync.latest
        fresh = self.sync.freshness(now) in (Freshness.FRESH, Freshness.AGING)
        sun_obs = obs.value("SUN_SENSOR") if (obs and fresh) else None
        sunlit = sun_obs > 0.5 if sun_obs is not None else self.params.sunlit_by_schedule(now)
        solar_obs = obs.value("SOLAR_P") if (obs and fresh) else None
        load_obs = obs.value("LOAD_P") if (obs and fresh) else None
        generation = solar_obs if solar_obs is not None else (self.params.solar_generation_w if sunlit else 0.0)
        consumption = load_obs if load_obs is not None else self.params.expected_load_w(est.payload_state)
        net = generation - consumption
        battery = self.params.battery
        charge_w = min(max(net, 0.0), battery.max_charge_power_w) if est.soc_percent < battery.max_soc_percent else 0.0
        exported = min(generation, consumption + charge_w)
        est.soc_percent = propagate_soc(est.soc_percent, net, dt, battery)
        est.temperature_c = propagate_temperature(est.temperature_c, sunlit, exported, consumption, dt, self.params.thermal)
        est.battery_voltage_v = expected_terminal_voltage(est.soc_percent, max(-battery.max_discharge_power_w, min(charge_w, net)), battery)
        est.generation_w, est.consumption_w, est.net_power_w, est.sunlit = generation, consumption, net, sunlit
        est.time_s = now
        if fresh:
            est.basis = "telemetry-driven (measured power + physics models)"
        else:
            est.basis = "model-only (telemetry stale: schedule + load model)"
            est.soc_uncertainty_percent += self.uncertainty_growth_soc_per_hour * dt / 3600.0
            est.temperature_uncertainty_c += self.uncertainty_growth_temp_per_hour * dt / 3600.0
        self._estimate_trace.append((now, est.soc_percent, est.temperature_c))
        if self._last_prediction_time is None or now - self._last_prediction_time >= self.prediction_interval_s:
            self.last_prediction = self.predict()
            self._last_prediction_time = now
        if self.validator.due(now):
            short = replace(self.scenario, horizon_s=self.validator.horizon_s + self.validator.tolerance_s + 30.0,
                            step_s=10.0, payload_on=None, additional_load_w=0.0)
            self.validator.store(predict(self.initial_state(), self.params, short))
        self.validator.expire_old(now)
        obs_soc = obs.value("BATT_SOC") if obs else None
        obs_temp = self._observed_temperature(obs) if obs else None
        self.history.append((now, obs_soc, est.soc_percent, obs_temp, est.temperature_c,
                             est.soc_uncertainty_percent, obs.sampled_at if obs else None))

    def _on_status_change(self, status: SyncStatus, now: float) -> None:
        previous = self._last_status
        self._last_status = status
        if previous is None and status is SyncStatus.NOT_SYNCHRONIZED:
            return
        level = {SyncStatus.SYNCHRONIZED: EventStatus.OK, SyncStatus.DEGRADED: EventStatus.WARNING,
                 SyncStatus.STALE: EventStatus.ERROR}.get(status, EventStatus.INFO)
        self._event("SYNC_STATUS", f"Synchronization status → {status.value}", "StateSynchronizer.status", level,
                    module="digital_twin/state_synchronization.py")
        raised, resolved = self.detector.evaluate_freshness(now, status is SyncStatus.STALE, self.sync.age(now))
        self._report_anomalies(raised, resolved)

    def _report_anomalies(self, raised: list[Anomaly], resolved: list[Anomaly]) -> None:
        for anomaly in raised:
            self._event("ANOMALY_DETECTED", f"{anomaly.title}", "AnomalyDetector.evaluate",
                        EventStatus.ERROR if anomaly.severity == "CRITICAL" else EventStatus.WARNING,
                        ref=anomaly.channel, module="digital_twin/anomaly_detection.py")
            self._notify("ANOMALY", {"title": anomaly.title, "severity": anomaly.severity, "channel": anomaly.channel})
        for anomaly in resolved:
            self._event("ANOMALY_CLEARED", f"{anomaly.title} — cleared", "AnomalyDetector.evaluate", EventStatus.OK,
                        ref=anomaly.channel, module="digital_twin/anomaly_detection.py")

    # ------------------------------------------------------------ prediction
    def initial_state(self) -> TwinInitialState:
        """Current estimate packaged as the starting point of a prediction."""
        est = self.estimate
        if est is None:
            raise RuntimeError("twin not synchronized yet")
        return TwinInitialState(est.time_s, est.soc_percent, est.temperature_c,
                                est.payload_state in ("ACTIVE", "WARMING_UP") or est.payload_enabled, est.sunlit)

    def predict(self, scenario: Optional[PredictionScenario] = None) -> Optional[PredictionResult]:
        """Forecast from the current estimate (None before first synchronization)."""
        if self.estimate is None:
            return None
        return predict(self.initial_state(), self.params, scenario or self.scenario)

    def what_if(self, params: TwinModelParameters, scenario: PredictionScenario,
                initial_soc_percent: Optional[float] = None, initial_temperature_c: Optional[float] = None) -> PredictionResult:
        """Isolated what-if analysis: copies everything, changes nothing.

        Neither the twin's own state nor the physical satellite is modified.
        Works even before synchronization if an initial SOC is supplied.
        """
        params_copy = copy.deepcopy(params)
        if self.estimate is not None:
            start = copy.copy(self.initial_state())
        else:
            start = TwinInitialState(self.now_s, 70.0, 15.0, False, params_copy.sunlit_by_schedule(self.now_s))
        if initial_soc_percent is not None:
            start.soc_percent = initial_soc_percent
        if initial_temperature_c is not None:
            start.temperature_c = initial_temperature_c
        return predict(start, params_copy, copy.deepcopy(scenario))

    # ---------------------------------------------------------------- views
    def describe_asset(self) -> dict[str, Any]:
        """Subsystems and channels known from the ICD plus synchronized telemetry."""
        obs = self.sync.latest
        seen = sorted(obs.values) if obs else []
        return {
            "subsystems": SUBSYSTEMS,
            "channels": {c: {"unit": d.unit, "subsystem": d.subsystem, "seen_in_telemetry": c in seen}
                         for c, d in TELEMETRY_CHANNELS.items()},
            "firmware_version": obs.status.get("firmware_version") if obs else None,
            "observed_sequence": obs.sequence if obs else None,
            "freshness": self.sync.freshness(self.now_s).value,
        }

    # -------------------------------------------------------------- commands
    def submit_command(self, code: CommandCode, params: dict[str, Any], command_id: str, now: float) -> TwinCommandRecord:
        """Route an application command request to the uplink, with model-based advice."""
        advisory = self._advise(code)
        record = TwinCommandRecord(command_id, code.value, dict(params), now, False, advisory,
                                   expected=expected_status_after(code, params))
        self.commands[command_id] = record
        self._event("COMMAND_ROUTED", f"{code.value} request routed to uplink" + (f" — advisory: {advisory}" if advisory else ""),
                    "SatelliteTwin.submit_command", EventStatus.WARNING if advisory else EventStatus.INFO, command_id,
                    inputs=str(params))
        if self.uplink_sender is not None:
            record.transmitted = self.uplink_sender(code, params, command_id, now)
        return record

    def _advise(self, code: CommandCode) -> str:
        """Model-based advice (never a veto: the firmware decides)."""
        if code is not CommandCode.PAYLOAD_ON or self.estimate is None:
            return ""
        what_if = self.what_if(self.params, replace(self.scenario, payload_on=True))
        if what_if.min_soc < self.scenario.soc_threshold_percent:
            return f"predicted minimum SOC {what_if.min_soc:.1f} % with payload ON"
        return ""

    def _handle_ack(self, body: dict[str, Any], now: float) -> None:
        cid = str(body.get("command_id"))
        record = self.commands.get(cid)
        if record is not None:
            record.ack_status = str(body.get("status"))
            record.ack_reason = str(body.get("reason", ""))
            record.acknowledged_at = now
            record.executed_at = body.get("executed_at")
            if record.ack_status != "EXECUTED" or not record.expected:
                record.reconciled_at = now if record.ack_status == "EXECUTED" else None
        status = EventStatus.OK if body.get("status") == "EXECUTED" else EventStatus.WARNING
        self._event("ACK_RECEIVED", f"ACK {cid}: {body.get('status')} — {body.get('reason', '')}",
                    "SatelliteTwin._handle_ack", status, cid)
        self._notify("ACK", {"body": body, "received_at": now})
        if record is not None and record.reconciled_at is not None and record.ack_status == "EXECUTED":
            self._notify("RECONCILED", {"command_id": cid, "time": now})

    def _check_command_reconciliation(self, obs: ObservedState, now: float) -> None:
        for record in self.commands.values():
            if record.reconciled_at is not None or record.ack_status != "EXECUTED" or record.executed_at is None:
                continue
            if obs.sampled_at < float(record.executed_at):
                continue
            if all(obs.status.get(k) == v for k, v in record.expected.items()):
                record.reconciled_at = now
                self._event("COMMAND_RECONCILED", f"{record.code} effect confirmed in telemetry seq {obs.sequence}",
                            "SatelliteTwin._check_command_reconciliation", EventStatus.OK, record.command_id)
                self._notify("RECONCILED", {"command_id": record.command_id, "time": now})

    # ----------------------------------------------------------------- reset
    def reset(self) -> None:
        """Forget everything learned from telemetry (keeps parameters)."""
        self.sync.reset()
        self.detector.reset()
        self.validator.reset()
        self.estimate = None
        self.last_prediction = None
        self._last_prediction_time = None
        self.history.clear()
        self._estimate_trace.clear()
        self.commands.clear()
        self.reconciliations.clear()
        self._last_status = None
        self.telemetry_ingested = 0

