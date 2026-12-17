"""State synchronisation — keeping the twin's *observed state* aligned with telemetry.

A Digital Twin is only as good as its connection to the physical asset. This
module turns validated telemetry packets into an :class:`ObservedState` and
tracks **data freshness**:

* ``FRESH`` — younger than ``FRESH_FACTOR ×`` sampling period,
* ``AGING`` — older than that but not yet stale,
* ``STALE`` — older than ``STALE_FACTOR ×`` sampling period: the twin must rely
  on its models and say so.

Rules
-----
* Duplicates never change state.
* An out-of-order packet older than the current observation is kept in history
  (late data is still data) but never overwrites newer information.
* Invalid or missing channels keep their quality flag; the twin never invents a
  value for them.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from communication.protocol import Packet
from config import FRESH_FACTOR, STALE_FACTOR


class Freshness(Enum):
    """Age classification of the latest observation."""

    NO_DATA = "No data"
    FRESH = "Fresh"
    AGING = "Aging"
    STALE = "Stale"


class SyncStatus(Enum):
    """Synchronisation status of the Digital Twin."""

    NOT_SYNCHRONIZED = "Not synchronized"
    SYNCHRONIZED = "Synchronized"
    DEGRADED = "Synchronized — data aging"
    STALE = "Telemetry stale — model-only estimation"


class ValueKind(Enum):
    """Provenance of a displayed value (used for consistent UI styling)."""

    SIMULATED = "Simulated physical (ground truth)"
    RECEIVED = "Received measurement"
    ESTIMATED = "Model estimate"
    FORECAST = "Forecast"
    STALE = "Stale (last known)"
    INVALID = "Invalid / missing"


@dataclass(frozen=True)
class ObservedValue:
    """One received channel value."""

    channel: str
    value: Optional[float]
    unit: str
    quality: str
    raw: Optional[int] = None

    @property
    def valid(self) -> bool:
        return self.value is not None and self.quality == "VALID"


@dataclass
class ObservedState:
    """The twin's view of the satellite as last reported by telemetry."""

    sequence: int
    sampled_at: float
    received_at: float
    source: str
    values: dict[str, ObservedValue] = field(default_factory=dict)
    status: dict[str, Any] = field(default_factory=dict)
    link_verdict: str = "ACCEPTED"

    def value(self, channel: str) -> Optional[float]:
        """Valid value of ``channel`` or None."""
        item = self.values.get(channel)
        return item.value if item is not None and item.valid else None

    @property
    def quality_summary(self) -> str:
        bad = [c for c, v in self.values.items() if not v.valid]
        return "all channels valid" if not bad else f"{len(bad)} invalid: {', '.join(bad)}"


@dataclass
class SyncResult:
    """Outcome of applying one packet."""

    applied: bool
    reason: str
    state: Optional[ObservedState] = None
    recovered_after_s: Optional[float] = None


def observed_state_from_packet(packet: Packet, received_at: float, verdict: str = "ACCEPTED") -> ObservedState:
    """Convert a telemetry packet body into an :class:`ObservedState`."""
    body = packet.payload
    values = {}
    for channel, item in body.get("channels", {}).items():
        values[channel] = ObservedValue(channel, item.get("value"), item.get("unit", ""), item.get("quality", "VALID"),
                                        item.get("raw"))
    return ObservedState(
        sequence=packet.sequence,
        sampled_at=float(body.get("sampled_at", packet.timestamp)),
        received_at=received_at,
        source=f"CTP v{packet.version} TELEMETRY from node 0x{packet.source:02X}",
        values=values,
        status=dict(body.get("status", {})),
        link_verdict=verdict,
    )


class StateSynchronizer:
    """Maintains the latest observed state and its freshness."""

    def __init__(self, fresh_factor: float = FRESH_FACTOR, stale_factor: float = STALE_FACTOR, history: int = 3000) -> None:
        self.fresh_factor = fresh_factor
        self.stale_factor = stale_factor
        self.latest: Optional[ObservedState] = None
        self.history: deque[ObservedState] = deque(maxlen=history)
        self.late_packets = 0
        self.updates = 0
        self._was_stale = False

    @property
    def sampling_period_s(self) -> float:
        """Sampling period reported by the satellite (default 5 s before first contact)."""
        if self.latest is None:
            return 5.0
        return float(self.latest.status.get("sampling_period_s", 5.0)) or 5.0

    def fresh_threshold_s(self) -> float:
        return self.fresh_factor * self.sampling_period_s

    def stale_threshold_s(self) -> float:
        return self.stale_factor * self.sampling_period_s

    def age(self, now: float) -> Optional[float]:
        """Seconds since the latest observation was *sampled* on board."""
        return None if self.latest is None else max(0.0, now - self.latest.sampled_at)

    def freshness(self, now: float) -> Freshness:
        age = self.age(now)
        if age is None:
            return Freshness.NO_DATA
        if age <= self.fresh_threshold_s():
            return Freshness.FRESH
        if age <= self.stale_threshold_s():
            return Freshness.AGING
        return Freshness.STALE

    def status(self, now: float) -> SyncStatus:
        freshness = self.freshness(now)
        return {
            Freshness.NO_DATA: SyncStatus.NOT_SYNCHRONIZED,
            Freshness.FRESH: SyncStatus.SYNCHRONIZED,
            Freshness.AGING: SyncStatus.DEGRADED,
            Freshness.STALE: SyncStatus.STALE,
        }[freshness]

    def note_time(self, now: float) -> None:
        """Remember whether we were stale (needed to report recovery)."""
        if self.freshness(now) is Freshness.STALE:
            self._was_stale = True

    def apply(self, packet: Packet, received_at: float, verdict: str = "ACCEPTED") -> SyncResult:
        """Apply a validated telemetry packet."""
        state = observed_state_from_packet(packet, received_at, verdict)
        if self.latest is not None and state.sampled_at <= self.latest.sampled_at:
            self.late_packets += 1
            self.history.append(state)
            return SyncResult(False, "older than current observed state — kept in history only", state)
        recovered = None
        if self._was_stale and self.latest is not None:
            recovered = state.sampled_at - self.latest.sampled_at
        self._was_stale = False
        self.latest = state
        self.history.append(state)
        self.updates += 1
        reason = "initial synchronization" if self.updates == 1 else "observed state updated"
        if recovered is not None:
            reason = f"synchronization recovered after {recovered:.0f} s gap"
        return SyncResult(True, reason, state, recovered)

    def reset(self) -> None:
        self.latest = None
        self.history.clear()
        self.late_packets = 0
        self.updates = 0
        self._was_stale = False
