"""Anomaly detection — deterministic, explainable fault detection rules.

Each rule compares **what was observed** with **what was expected** and raises
an anomaly when the difference (the *residual*) exceeds an explicit threshold:

==========================  ===============================================================
Rule                        Evidence
==========================  ===============================================================
Invalid sensor              telemetry quality flag OUT_OF_RANGE or MISSING
Redundant sensor mismatch   two temperature sensors on the same thermal node disagree
Stuck sensor                value frozen for N samples while a physically related
                            channel changed (analytical redundancy)
Abnormal power consumption  measured load − expected load (from mode/payload) > threshold,
                            persisting for several samples
Model divergence            observed SOC/temperature − twin model prediction > threshold
Stale telemetry             no fresh telemetry within the stale threshold
==========================  ===============================================================

No machine learning is used on purpose: every alarm can be traced to an
equation and a threshold a student can change.
"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass
from typing import Optional

from digital_twin.state_synchronization import ObservedState


@dataclass
class AnomalyThresholds:
    """Detection thresholds (all editable)."""

    load_residual_w: float = 1.0
    soc_residual_percent: float = 6.0
    temperature_disagreement_c: float = 4.0
    thermal_residual_c: float = 8.0
    stuck_samples: int = 8
    persistence_samples: int = 2


@dataclass
class Anomaly:
    """One detected anomaly with its evidence."""

    anomaly_id: int
    key: str
    category: str  # POWER, SENSOR, THERMAL, MODEL, COMMUNICATION
    severity: str  # WARNING or CRITICAL
    channel: str
    title: str
    description: str
    first_detected: float
    last_seen: float
    observed: Optional[float] = None
    expected: Optional[float] = None
    residual: Optional[float] = None
    threshold: Optional[float] = None
    active: bool = True
    resolved_at: Optional[float] = None


# (channel, related channel, minimum change of the related channel that proves things moved)
STUCK_RELATIONS = (
    ("BATT_V", "BATT_SOC", 0.4),
    ("BATT_SOC", "BATT_V", 0.03),
    ("TEMP_BATT", "TEMP_OBC", 0.5),
    ("TEMP_OBC", "TEMP_BATT", 0.5),
    ("SOLAR_P", "SUN_SENSOR", 0.5),
)


class AnomalyDetector:
    """Evaluates the detection rules on every new observation."""

    _ids = itertools.count(1)

    def __init__(self, thresholds: Optional[AnomalyThresholds] = None) -> None:
        self.thresholds = thresholds or AnomalyThresholds()
        self.active: dict[str, Anomaly] = {}
        self.log: deque[Anomaly] = deque(maxlen=200)
        self._recent: dict[str, deque[Optional[float]]] = {}
        self._load_exceedances = 0

    # --------------------------------------------------------------- helpers
    def _raise(self, now: float, key: str, **fields) -> Optional[Anomaly]:
        existing = self.active.get(key)
        if existing:
            existing.last_seen = now
            for name in ("observed", "expected", "residual", "description"):
                if name in fields:
                    setattr(existing, name, fields[name])
            return None
        anomaly = Anomaly(next(self._ids), key, first_detected=now, last_seen=now, **fields)
        self.active[key] = anomaly
        self.log.append(anomaly)
        return anomaly

    def _resolve(self, now: float, key: str) -> Optional[Anomaly]:
        anomaly = self.active.pop(key, None)
        if anomaly:
            anomaly.active = False
            anomaly.resolved_at = now
        return anomaly

    # ------------------------------------------------------------ evaluation
    def evaluate(self, now: float, observed: ObservedState, expected_load_w: Optional[float],
                 model_soc: Optional[float], model_temperature: Optional[float]) -> tuple[list[Anomaly], list[Anomaly]]:
        """Run all observation-based rules. Returns (newly raised, newly resolved)."""
        th = self.thresholds
        raised: list[Optional[Anomaly]] = []
        resolved: list[Optional[Anomaly]] = []

        # 1. Invalid / missing channels
        for channel, item in observed.values.items():
            key = f"invalid:{channel}"
            if not item.valid:
                raised.append(self._raise(now, key, category="SENSOR", severity="WARNING", channel=channel,
                                          title=f"{channel} invalid ({item.quality})",
                                          description=f"Telemetry quality flag for {channel} is {item.quality}; "
                                                      "the twin keeps the last valid value and relies on models.",
                                          observed=item.value))
            else:
                resolved.append(self._resolve(now, key))

        # 2. Redundant temperature sensors disagree
        t_batt, t_obc = observed.value("TEMP_BATT"), observed.value("TEMP_OBC")
        if t_batt is not None and t_obc is not None:
            diff = t_batt - t_obc
            if abs(diff) > th.temperature_disagreement_c:
                raised.append(self._raise(now, "temp_disagree", category="SENSOR", severity="WARNING", channel="TEMP_*",
                                          title="Redundant temperature sensors disagree",
                                          description="Both sensors observe the same thermal node; one is likely biased.",
                                          observed=t_batt, expected=t_obc, residual=diff,
                                          threshold=th.temperature_disagreement_c))
            else:
                resolved.append(self._resolve(now, "temp_disagree"))

        # 3. Stuck sensors (analytical redundancy)
        for channel, item in observed.values.items():
            self._recent.setdefault(channel, deque(maxlen=th.stuck_samples)).append(item.value if item.valid else None)
        for channel, partner, min_change in STUCK_RELATIONS:
            mine, theirs = self._recent.get(channel), self._recent.get(partner)
            key = f"stuck:{channel}"
            if not mine or not theirs or len(mine) < th.stuck_samples:
                continue
            values = [v for v in mine if v is not None]
            partner_values = [v for v in theirs if v is not None]
            frozen = len(values) == len(mine) and max(values) - min(values) < 1e-9
            partner_moved = len(partner_values) >= 2 and max(partner_values) - min(partner_values) >= min_change
            if frozen and partner_moved:
                raised.append(self._raise(now, key, category="SENSOR", severity="WARNING", channel=channel,
                                          title=f"{channel} appears stuck",
                                          description=f"{channel} unchanged for {th.stuck_samples} samples while "
                                                      f"{partner} changed by ≥ {min_change:g}.",
                                          observed=values[-1]))
            elif not frozen:
                resolved.append(self._resolve(now, key))

        # 4. Abnormal power consumption
        load = observed.value("LOAD_P")
        if load is not None and expected_load_w is not None:
            residual = load - expected_load_w
            if residual > th.load_residual_w:
                self._load_exceedances += 1
            else:
                self._load_exceedances = 0
                resolved.append(self._resolve(now, "power:load"))
            if self._load_exceedances >= th.persistence_samples:
                raised.append(self._raise(now, "power:load", category="POWER", severity="CRITICAL", channel="LOAD_P",
                                          title="Abnormal power consumption",
                                          description="Measured load exceeds the load expected for the reported mode "
                                                      "and payload state (possible short circuit or stuck-on device).",
                                          observed=load, expected=expected_load_w, residual=residual,
                                          threshold=th.load_residual_w))

        # 5. Model divergence
        soc = observed.value("BATT_SOC")
        if soc is not None and model_soc is not None:
            residual = soc - model_soc
            if abs(residual) > th.soc_residual_percent:
                raised.append(self._raise(now, "model:soc", category="MODEL", severity="WARNING", channel="BATT_SOC",
                                          title="Battery model diverges from telemetry",
                                          description="Open-loop SOC model disagrees with the fuel gauge — "
                                                      "check model parameters (calibration) or the gauge.",
                                          observed=soc, expected=model_soc, residual=residual,
                                          threshold=th.soc_residual_percent))
            else:
                resolved.append(self._resolve(now, "model:soc"))
        temperature = t_obc if t_obc is not None else t_batt
        if temperature is not None and model_temperature is not None:
            residual = temperature - model_temperature
            if abs(residual) > th.thermal_residual_c:
                raised.append(self._raise(now, "model:thermal", category="THERMAL", severity="WARNING", channel="TEMP",
                                          title="Thermal model diverges from telemetry",
                                          description="Measured temperature departs from the lumped thermal model.",
                                          observed=temperature, expected=model_temperature, residual=residual,
                                          threshold=th.thermal_residual_c))
            else:
                resolved.append(self._resolve(now, "model:thermal"))
        return [a for a in raised if a], [r for r in resolved if r]

    def evaluate_freshness(self, now: float, stale: bool, age_s: Optional[float]) -> tuple[list[Anomaly], list[Anomaly]]:
        """Raise or clear the stale-telemetry anomaly."""
        if stale:
            anomaly = self._raise(now, "comm:stale", category="COMMUNICATION", severity="WARNING", channel="LINK",
                                  title="Telemetry stale",
                                  description="No fresh telemetry; the twin continues with model-only estimation "
                                              "and uncertainty grows.", observed=age_s)
            return ([anomaly] if anomaly else []), []
        resolved = self._resolve(now, "comm:stale")
        return [], ([resolved] if resolved else [])

    def reset(self) -> None:
        self.active.clear()
        self.log.clear()
        self._recent.clear()
        self._load_exceedances = 0
