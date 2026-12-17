"""Mission control analytics — deterministic analysis, alerts and health (ANALYSE).

Ground software turns raw telemetry into engineering judgement:

* **Statistics** (min, max, mean) over a time window,
* **Trends** by least-squares linear regression: slope = Σ(x−x̄)(y−ȳ) / Σ(x−x̄)²,
* **Threshold alerts** with explicit limits,
* **Health summary** per subsystem (NOMINAL / CAUTION / ALERT / UNKNOWN).

All of it is deterministic: the same telemetry always gives the same result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence


@dataclass
class TrendResult:
    """Linear trend of one channel."""

    channel: str
    samples: int
    slope_per_hour: Optional[float]
    minimum: Optional[float]
    maximum: Optional[float]
    mean: Optional[float]
    unit: str = ""


def linear_trend(times: Sequence[float], values: Sequence[float]) -> Optional[float]:
    """Least-squares slope dy/dt (units per second). None with fewer than 2 distinct times."""
    pairs = [(t, v) for t, v in zip(times, values) if v is not None]
    if len(pairs) < 2:
        return None
    n = len(pairs)
    mean_t = sum(p[0] for p in pairs) / n
    mean_v = sum(p[1] for p in pairs) / n
    denominator = sum((t - mean_t) ** 2 for t, _ in pairs)
    if denominator == 0:
        return None
    return sum((t - mean_t) * (v - mean_v) for t, v in pairs) / denominator


def summarize(channel: str, times: Sequence[float], values: Sequence[Optional[float]], unit: str = "") -> TrendResult:
    """Statistics and trend for one channel."""
    valid = [v for v in values if v is not None]
    slope = linear_trend(times, values)
    return TrendResult(
        channel=channel, samples=len(valid),
        slope_per_hour=None if slope is None else slope * 3600.0,
        minimum=min(valid) if valid else None, maximum=max(valid) if valid else None,
        mean=sum(valid) / len(valid) if valid else None, unit=unit,
    )


@dataclass
class AlertRule:
    """Threshold rule evaluated on received telemetry."""

    channel: str
    low: Optional[float]
    high: Optional[float]
    severity: str
    message: str


DEFAULT_ALERT_RULES = (
    AlertRule("BATT_SOC", 35.0, None, "CAUTION", "Battery SOC low"),
    AlertRule("BATT_SOC", 25.0, None, "ALERT", "Battery SOC critical"),
    AlertRule("BATT_V", 6.8, 8.45, "CAUTION", "Battery voltage outside nominal band"),
    AlertRule("TEMP_OBC", -10.0, 45.0, "CAUTION", "OBC temperature outside operating band"),
    AlertRule("TEMP_BATT", 0.0, 40.0, "CAUTION", "Battery temperature outside charging band"),
    AlertRule("LOAD_P", None, 12.0, "ALERT", "Load power above design maximum"),
)


@dataclass
class Alert:
    """An engineering alert raised on the ground."""

    time_s: float
    severity: str
    channel: str
    message: str
    value: Optional[float]
    active: bool = True


@dataclass
class AlertManager:
    """Evaluates threshold rules and keeps active/historic alerts."""

    rules: tuple[AlertRule, ...] = DEFAULT_ALERT_RULES
    active: dict[str, Alert] = field(default_factory=dict)
    history: list[Alert] = field(default_factory=list)

    def evaluate(self, time_s: float, values: dict[str, Optional[float]]) -> list[Alert]:
        """Return newly raised alerts; clears alerts whose condition ended."""
        new = []
        for rule in self.rules:
            key = f"{rule.channel}:{rule.severity}:{rule.message}"
            value = values.get(rule.channel)
            violated = value is not None and (
                (rule.low is not None and value < rule.low) or (rule.high is not None and value > rule.high)
            )
            if violated and key not in self.active:
                alert = Alert(time_s, rule.severity, rule.channel, rule.message, value)
                self.active[key] = alert
                self.history.append(alert)
                new.append(alert)
                if len(self.history) > 300:
                    del self.history[:100]
            elif not violated and key in self.active:
                self.active.pop(key).active = False
        return new

    def clear(self) -> None:
        self.active.clear()
        self.history.clear()


SUBSYSTEM_CHANNELS = {
    "EPS": ("BATT_SOC", "BATT_V", "LOAD_P"),
    "THERMAL": ("TEMP_OBC", "TEMP_BATT"),
    "ADCS": ("SUN_SENSOR",),
}


def health_summary(values: dict[str, Optional[float]], alerts: dict[str, Alert], link_ok: bool,
                   fresh: bool) -> dict[str, str]:
    """Health colour per subsystem: NOMINAL, CAUTION, ALERT or UNKNOWN."""
    summary = {}
    for subsystem, channels in SUBSYSTEM_CHANNELS.items():
        if not fresh or all(values.get(c) is None for c in channels):
            summary[subsystem] = "UNKNOWN"
            continue
        levels = [a.severity for a in alerts.values() if a.channel in channels]
        summary[subsystem] = "ALERT" if "ALERT" in levels else ("CAUTION" if levels else "NOMINAL")
    summary["COMMS"] = "NOMINAL" if link_ok and fresh else ("CAUTION" if link_ok else "ALERT")
    return summary
