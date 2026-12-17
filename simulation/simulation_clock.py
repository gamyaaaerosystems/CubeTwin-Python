"""Simulation clock — simulated time that is independent of the screen refresh.

A physical satellite lives in continuous time. A computer simulates it on a
discrete time grid: every *step* advances simulated time by a fixed
``timestep_s``. The user interface refreshes at its own rate; the clock does not
care how often the screen is redrawn. That separation is what makes the
simulation deterministic and replayable.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SimulationClock:
    """Discrete simulation clock.

    Attributes:
        timestep_s: Seconds of simulated time per step (must be positive).
        time_s: Current simulated time in seconds since the start of the run.
        step_count: Number of completed steps.
    """

    timestep_s: float = 1.0
    time_s: float = 0.0
    step_count: int = 0

    def __post_init__(self) -> None:
        if self.timestep_s <= 0:
            raise ValueError("timestep_s must be positive")

    def advance(self) -> float:
        """Advance by one timestep and return the new simulated time."""
        self.step_count += 1
        # Rounding keeps repeated additions of e.g. 0.1 s from drifting.
        self.time_s = round(self.time_s + self.timestep_s, 9)
        return self.time_s

    def reset(self) -> None:
        """Return to time zero."""
        self.time_s = 0.0
        self.step_count = 0

    def now(self) -> float:
        """Current simulated time in seconds."""
        return self.time_s


def format_sim_time(seconds: float, with_ms: bool = True) -> str:
    """Format seconds as ``HH:MM:SS.mmm`` (or ``HH:MM:SS``)."""
    if seconds < 0:
        return "-" + format_sim_time(-seconds, with_ms)
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    if with_ms:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_duration(seconds: float) -> str:
    """Human-friendly duration such as ``1 h 05 min`` or ``42 s``."""
    seconds = float(seconds)
    if seconds < 0:
        return "—"
    if seconds < 120:
        return f"{seconds:.0f} s"
    minutes = seconds / 60.0
    if minutes < 120:
        return f"{minutes:.1f} min"
    hours, mins = divmod(int(round(minutes)), 60)
    return f"{hours} h {mins:02d} min"
