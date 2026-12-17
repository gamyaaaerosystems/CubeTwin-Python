"""Catalogue of every guided experiment, grouped by level.

The Experiments window and the tests read this list. Adding an experiment means
appending an :class:`ExperimentDefinition` to one of the modules below.
"""

from __future__ import annotations

from experiments import (advanced_experiments, communication_experiments, digital_twin_experiments,
                         firmware_experiments, hardware_experiments)
from experiments.framework import LEVELS, ExperimentDefinition

ALL_EXPERIMENTS: list[ExperimentDefinition] = (
    hardware_experiments.EXPERIMENTS
    + communication_experiments.EXPERIMENTS
    + firmware_experiments.EXPERIMENTS
    + digital_twin_experiments.EXPERIMENTS
    + advanced_experiments.EXPERIMENTS
)

BY_KEY: dict[str, ExperimentDefinition] = {e.key: e for e in ALL_EXPERIMENTS}


def by_level() -> dict[str, list[ExperimentDefinition]]:
    """Experiments grouped in teaching order."""
    return {level: [e for e in ALL_EXPERIMENTS if e.level == level] for level in LEVELS}
