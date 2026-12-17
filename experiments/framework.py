"""Building blocks for guided engineering experiments.

Every experiment is a :class:`ExperimentDefinition` with the teaching content
the specification asks for (objective, background, procedure, equations,
modifications, limitations …) and a *runner*: a plain Python function that

1. builds an **isolated** simulation (its own :class:`SimulationEngine`, seed
   and settings — the main workspace is never touched),
2. performs the experiment with the student's parameters, and
3. returns an :class:`ExperimentResult` with the actual output, the expected
   output, an explanation and **verification checks** computed from the run.

Runners only call project code directly. Student inputs are parsed into
numbers or fixed choices; nothing typed by a student is ever executed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from config import SimulationSettings
from simulation.engine import ArchitectureMode, SimulationEngine
from simulation.environment import IlluminationMode

LEVELS = ("Beginner", "Intermediate", "Digital Twin", "Advanced")


@dataclass
class Parameter:
    """An editable experiment parameter."""

    name: str
    label: str
    default: Any
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    unit: str = ""
    choices: tuple[str, ...] = ()
    step: float = 1.0

    @property
    def kind(self) -> str:
        if self.choices:
            return "choice"
        return "int" if isinstance(self.default, int) and not isinstance(self.default, bool) else "float"


@dataclass
class Check:
    """One verification check evaluated on the experiment's actual output."""

    name: str
    passed: bool
    detail: str = ""


@dataclass
class ExperimentResult:
    """Outcome of one experiment run."""

    actual: list[tuple[str, str]]
    expected: str
    explanation: str
    checks: list[Check] = field(default_factory=list)
    series: dict[str, tuple[list[float], list[float]]] = field(default_factory=dict)
    series_unit: str = ""

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


@dataclass
class ExperimentDefinition:
    """Teaching content plus a runner."""

    key: str
    level: str
    title: str
    objective: str
    background: str
    prerequisites: list[str]
    modules: list[str]
    files: list[str]
    parameters: list[Parameter]
    procedure: list[str]
    expected: str
    equations: list[str]
    sources: list[tuple[str, str]]
    modifications: list[str]
    verification: list[str]
    limitations: list[str]
    runner: Callable[[dict[str, Any]], ExperimentResult]
    main_workspace: bool = False

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.parameters}


class ParameterError(ValueError):
    """A student parameter could not be parsed or is out of range."""


def parse_parameters(definition: ExperimentDefinition, raw: dict[str, Any]) -> dict[str, Any]:
    """Convert raw (string) inputs into typed, range-checked values. Never executes input."""
    values: dict[str, Any] = {}
    for p in definition.parameters:
        text = raw.get(p.name, p.default)
        if p.kind == "choice":
            if str(text) not in p.choices:
                raise ParameterError(f"{p.label}: choose one of {', '.join(p.choices)}")
            values[p.name] = str(text)
            continue
        try:
            number = float(str(text).strip())
        except ValueError:
            raise ParameterError(f"{p.label}: '{text}' is not a number") from None
        if not math.isfinite(number):
            raise ParameterError(f"{p.label}: must be finite")
        if p.minimum is not None and number < p.minimum:
            raise ParameterError(f"{p.label}: minimum is {p.minimum:g} {p.unit}".rstrip())
        if p.maximum is not None and number > p.maximum:
            raise ParameterError(f"{p.label}: maximum is {p.maximum:g} {p.unit}".rstrip())
        values[p.name] = int(round(number)) if p.kind == "int" else number
    return values


def run(definition: ExperimentDefinition, raw: Optional[dict[str, Any]] = None) -> ExperimentResult:
    """Parse inputs and run the experiment. Errors are reported in the result, never hidden."""
    try:
        values = parse_parameters(definition, raw or {})
    except ParameterError as exc:
        return ExperimentResult([("Input", str(exc))], definition.expected, "The experiment did not run: fix the input.",
                                [Check("Inputs valid", False, str(exc))])
    return definition.runner(values)


# --------------------------------------------------------------------------- isolated simulations
def isolated_engine(seed: int = 42, architecture: ArchitectureMode = ArchitectureMode.DIGITAL_TWIN,
                    soc: Optional[float] = None, illumination: Optional[IlluminationMode] = None,
                    timestep_s: float = 1.0) -> SimulationEngine:
    """A private engine for one experiment run (deterministic for a given seed)."""
    engine = SimulationEngine(SimulationSettings(seed=seed, timestep_s=timestep_s, history_length=20000,
                                                 event_history=20000), architecture)
    if soc is not None:
        engine.hardware.battery.soc_percent = float(soc)
    if illumination is not None:
        engine.environment.illumination_mode = illumination
    return engine


def illumination_choice(name: str) -> IlluminationMode:
    return {"orbit": IlluminationMode.ORBIT, "sunlight": IlluminationMode.FORCE_SUNLIGHT,
            "eclipse": IlluminationMode.FORCE_ECLIPSE}[name]


def events(engine: SimulationEngine, event_type: str) -> list:
    return [e for e in engine.bus.history() if e.event_type == event_type]


def truth_series(engine: SimulationEngine, attribute: str) -> tuple[list[float], list[float]]:
    history = list(engine.truth_history)
    return [s.time_s for s in history], [float(getattr(s, attribute)) for s in history]


def fmt(value: Optional[float], decimals: int = 2, unit: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:.{decimals}f}" + (f" {unit}" if unit else "")


def close(engine: SimulationEngine) -> None:
    """Release resources of an isolated engine (sockets, files)."""
    engine.close()
    engine.ground.store.close()
