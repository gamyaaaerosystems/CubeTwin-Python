"""Central application configuration for CubeTwin Learning Lab.

Why this file exists
--------------------
Every engineering project needs one place where product identity, run-time
settings and shared thresholds are defined. Physical parameters of individual
components (battery capacity, solar-cell efficiency, ...) live next to the code
that uses them, inside each component's dataclass, so students can read the
model and its parameters together. This file only holds values that are shared
by several layers or that describe the application itself.

Nothing in this module performs I/O or imports the user interface, so it can be
imported safely from tests and from headless experiments.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Product identity
# ---------------------------------------------------------------------------
APP_NAME = "CubeTwin"
APP_TITLE = "CubeTwin — Satellite Digital Twin Learning Lab"
APP_SUBTITLE = "Satellite Digital Twin Learning Lab"
EDITION = "First Principles Edition"
TAGLINE = "Understand. Experiment. Develop. Build Your Own Digital Twin."
BRAND_LINE = "CubeTwin — Satellite Digital Engineering"
ORGANIZATION = "Gamyaa Aero Systems Private Limited, Bangalore, India"
VERSION = "1.0.0"
PHILOSOPHY = (
    "Hardware → Firmware → Communication → Software → Digital Twin → Engineering Intelligence"
)
CLOSING_LINE = (
    "Understand the physical system. Understand the interfaces. Understand the software. "
    "Understand the mathematics. Build the Digital Twin."
)

# Reference links. The application never depends on these being reachable.
LINKS = {
    "CubeTwin project": "https://cubetwin.gamyaa.in/",
    "CubeTwin (EV.Engineer)": "https://cubetwin.ev.engineer",
    "Gamyaa Aero Systems": "https://gamyaa.in/",
    "EV Society": "https://www.evsociety.org/",
    "Researcher profile": "https://aerospace.ishavasyam.org/about/sudarshana-karkala",
}

RESEARCHER_NAME = "Sudarshana Karkala"

DISCLAIMERS = (
    "Educational simulation only.",
    "Not flight-qualified software.",
    "Not intended for real spacecraft command or control.",
    "Simplified engineering models.",
    "Results require independent validation before real-world engineering use.",
)

# ---------------------------------------------------------------------------
# Filesystem
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent
ASSETS_DIR = PROJECT_ROOT / "assets"
DOCS_DIR = PROJECT_ROOT / "documentation"


# ---------------------------------------------------------------------------
# Simulation run-time settings
# ---------------------------------------------------------------------------
@dataclass
class SimulationSettings:
    """Settings that control how the deterministic simulation engine runs.

    Attributes:
        timestep_s: Simulated seconds advanced by one engine step. Physics,
            firmware scheduling and communication delivery all use this grid.
        speed: Simulated seconds per real (wall-clock) second when running.
        seed: Seed for every pseudo-random stream (sensor noise, link faults).
            The same seed and the same user actions reproduce the same run.
        history_length: Number of samples kept in bounded history buffers.
        event_history: Number of engineering events kept in the shared trace.
        max_steps_per_frame: Upper bound on steps executed per UI frame so the
            Tkinter event loop never freezes at high simulation speeds.
        transport: ``"in_process"`` or ``"socket"`` (localhost TCP).
        auto_connect: Establish the application session automatically at start.
    """

    timestep_s: float = 1.0
    speed: float = 10.0
    seed: int = 42
    history_length: int = 4000
    event_history: int = 5000
    max_steps_per_frame: int = 40
    transport: str = "in_process"
    auto_connect: bool = True


# Speed presets shown in the UI. Values below 1 are "slow-motion learning".
SPEED_PRESETS = (0.25, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 120.0)
SLOW_MOTION_THRESHOLD = 1.0

# Telemetry freshness is expressed in multiples of the firmware sampling
# period, because "fresh" means "about as recent as the satellite promises".
FRESH_FACTOR = 2.5
STALE_FACTOR = 6.0
