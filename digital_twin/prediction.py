"""Prediction — propagate the twin's models into the future under stated assumptions.

Given the twin's current *estimated* state, the predictor steps forward in time:

    for each step Δt:
        sunlit?      → from the illumination scenario (orbit schedule, hold, forced)
        P_gen        = solar generation (twin parameter) if sunlit else 0
        P_cons       = base + payload (if on) + additional load
        P_net        = P_gen − P_cons
        SOC         ← propagate_soc(SOC, P_net, Δt)            (battery_model)
        Temperature ← propagate_temperature(T, …, Δt)          (thermal_model)

The result reports minimum SOC, energy deficit, time to a SOC threshold and the
expected response during the next eclipse, together with every assumption and
limitation, because a prediction without its assumptions is not engineering.

:class:`PredictionValidator` stores short-horizon predictions and later
compares them with telemetry **sampled at the same simulation time** — this is
how a Digital Twin is validated against reality.
"""

from __future__ import annotations

import bisect
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from digital_twin.battery_model import BatteryModelParameters, propagate_soc
from digital_twin.thermal_model import ThermalModelParameters, propagate_temperature


class IlluminationScenario(Enum):
    """Assumption about future sunlight."""

    ORBIT_SCHEDULE = "Orbit schedule (mission planning)"
    HOLD_CURRENT = "Hold current illumination"
    CONTINUOUS_SUNLIGHT = "Continuous sunlight"
    CONTINUOUS_ECLIPSE = "Continuous eclipse"


@dataclass
class TwinModelParameters:
    """All parameters of the twin's engineering models (editable in the UI)."""

    battery: BatteryModelParameters = field(default_factory=BatteryModelParameters)
    thermal: ThermalModelParameters = field(default_factory=ThermalModelParameters)
    solar_generation_w: float = 14.6
    base_consumption_w: float = 3.2
    payload_consumption_w: float = 5.0
    payload_warmup_w: float = 3.0
    orbit_period_s: float = 5640.0
    eclipse_duration_s: float = 2100.0
    orbit_initial_phase_s: float = 2940.0

    def sunlit_by_schedule(self, time_s: float) -> bool:
        """Mission-planning illumination schedule (same geometry as the simulator by default)."""
        phase = (time_s + self.orbit_initial_phase_s) % self.orbit_period_s
        return phase < self.orbit_period_s - self.eclipse_duration_s

    def expected_load_w(self, payload_state: str, extra_w: float = 0.0) -> float:
        """Consumption the twin expects for a payload state."""
        payload = {"ACTIVE": self.payload_consumption_w, "WARMING_UP": self.payload_warmup_w}.get(payload_state, 0.0)
        return self.base_consumption_w + payload + extra_w


@dataclass
class TwinInitialState:
    """Starting point of a prediction."""

    time_s: float
    soc_percent: float
    temperature_c: float
    payload_on: bool
    sunlit: bool


@dataclass
class PredictionScenario:
    """User-selected assumptions for a prediction or what-if run."""

    horizon_s: float = 5400.0
    step_s: float = 30.0
    illumination: IlluminationScenario = IlluminationScenario.ORBIT_SCHEDULE
    payload_on: Optional[bool] = None  # None = keep current payload state
    additional_load_w: float = 0.0
    soc_threshold_percent: float = 30.0


@dataclass
class EclipseResponse:
    """Expected behaviour across the next eclipse in the prediction window."""

    entry_time_s: Optional[float]
    exit_time_s: Optional[float]
    soc_at_entry: Optional[float]
    soc_at_exit: Optional[float]
    depth_of_discharge_percent: Optional[float]
    min_temperature_c: Optional[float]
    average_deficit_w: Optional[float]


@dataclass
class PredictionResult:
    """Trajectories and summary metrics of one prediction."""

    made_at: float
    times: list[float]
    soc: list[float]
    temperature: list[float]
    net_power: list[float]
    sunlit: list[bool]
    min_soc: float
    final_soc: float
    min_temperature: float
    max_temperature: float
    energy_deficit_wh: float
    time_to_threshold_s: Optional[float]
    threshold_percent: float
    eclipse: EclipseResponse
    assumptions: list[str]
    limitations: list[str]

    def value_at(self, time_s: float) -> tuple[float, float]:
        """Linearly interpolated (SOC, temperature) at absolute time ``time_s``."""
        times = self.times
        if time_s <= times[0]:
            return self.soc[0], self.temperature[0]
        if time_s >= times[-1]:
            return self.soc[-1], self.temperature[-1]
        i = bisect.bisect_right(times, time_s)
        t0, t1 = times[i - 1], times[i]
        f = (time_s - t0) / (t1 - t0)
        return (self.soc[i - 1] + f * (self.soc[i] - self.soc[i - 1]),
                self.temperature[i - 1] + f * (self.temperature[i] - self.temperature[i - 1]))


LIMITATIONS = [
    "Energy-accounting battery model (no electrochemistry, ageing or temperature effects).",
    "Single-node thermal model with constant sink temperature.",
    "Constant solar generation in sunlight (rated-power model, calibrated value).",
    "Payload warm-up transient ignored in long predictions.",
    "Orbit illumination uses a fixed period/eclipse schedule (no beta-angle variation).",
]


def predict(initial: TwinInitialState, params: TwinModelParameters, scenario: PredictionScenario) -> PredictionResult:
    """Propagate the twin's models from ``initial`` over the scenario horizon."""
    if scenario.step_s <= 0 or scenario.horizon_s <= 0:
        raise ValueError("horizon and step must be positive")
    payload_on = initial.payload_on if scenario.payload_on is None else scenario.payload_on
    soc = initial.soc_percent
    temperature = initial.temperature_c
    t = initial.time_s
    steps = int(round(scenario.horizon_s / scenario.step_s))
    times, socs, temps, nets, suns = [t], [soc], [temperature], [], []
    deficit_wh = 0.0
    threshold_time = None if soc > scenario.soc_threshold_percent else 0.0
    battery = params.battery

    def sunlit_at(time_s: float) -> bool:
        if scenario.illumination is IlluminationScenario.CONTINUOUS_SUNLIGHT:
            return True
        if scenario.illumination is IlluminationScenario.CONTINUOUS_ECLIPSE:
            return False
        if scenario.illumination is IlluminationScenario.HOLD_CURRENT:
            return initial.sunlit
        return params.sunlit_by_schedule(time_s)

    consumption = params.base_consumption_w + (params.payload_consumption_w if payload_on else 0.0) + scenario.additional_load_w
    for _ in range(steps):
        sunlit = sunlit_at(t)
        generation = params.solar_generation_w if sunlit else 0.0
        net = generation - consumption
        can_charge = soc < battery.max_soc_percent - 1e-9
        charge_w = min(max(net, 0.0), battery.max_charge_power_w) if can_charge else 0.0
        exported = min(generation, consumption + charge_w)
        new_soc = propagate_soc(soc, net, scenario.step_s, battery)
        temperature = propagate_temperature(temperature, sunlit, exported, consumption, scenario.step_s, params.thermal)
        if net < 0:
            deficit_wh += -net * scenario.step_s / 3600.0
        if threshold_time is None and new_soc <= scenario.soc_threshold_percent:
            fraction = (soc - scenario.soc_threshold_percent) / (soc - new_soc) if soc != new_soc else 1.0
            threshold_time = (t - initial.time_s) + fraction * scenario.step_s
        soc = new_soc
        t += scenario.step_s
        times.append(t)
        socs.append(soc)
        temps.append(temperature)
        nets.append(net)
        suns.append(sunlit)
    nets.append(nets[-1] if nets else 0.0)
    suns.append(sunlit_at(t))

    eclipse = _eclipse_response(times, socs, temps, suns, nets)
    assumptions = [
        f"Illumination: {scenario.illumination.value}",
        f"Solar generation in sunlight: {params.solar_generation_w:.2f} W",
        f"Consumption: base {params.base_consumption_w:.2f} W + payload "
        f"{params.payload_consumption_w if payload_on else 0.0:.2f} W ({'ON' if payload_on else 'OFF'}) "
        f"+ extra {scenario.additional_load_w:.2f} W = {consumption:.2f} W",
        f"Battery capacity {battery.capacity_wh:.1f} Wh, η_charge {battery.charge_efficiency:.2f}, "
        f"η_discharge {battery.discharge_efficiency:.2f}",
        f"Thermal C {params.thermal.heat_capacity_j_per_k:.0f} J/K, sink {params.thermal.sink_temperature_c:.0f} °C",
        f"Start: SOC {initial.soc_percent:.2f} %, T {initial.temperature_c:.2f} °C at t = {initial.time_s:.0f} s",
    ]
    return PredictionResult(
        made_at=initial.time_s, times=times, soc=socs, temperature=temps, net_power=nets, sunlit=suns,
        min_soc=min(socs), final_soc=socs[-1], min_temperature=min(temps), max_temperature=max(temps),
        energy_deficit_wh=deficit_wh, time_to_threshold_s=threshold_time,
        threshold_percent=scenario.soc_threshold_percent, eclipse=eclipse,
        assumptions=assumptions, limitations=list(LIMITATIONS),
    )


def _eclipse_response(times, socs, temps, suns, nets) -> EclipseResponse:
    entry = None
    for i, sunlit in enumerate(suns):
        if not sunlit and (i == 0 or suns[i - 1]):
            entry = i
            break
    if entry is None:
        return EclipseResponse(None, None, None, None, None, None, None)
    exit_index = None
    for j in range(entry + 1, len(suns)):
        if suns[j]:
            exit_index = j
            break
    end = exit_index if exit_index is not None else len(suns) - 1
    window_nets = [n for n in nets[entry:end] if n is not None] or [0.0]
    return EclipseResponse(
        entry_time_s=times[entry],
        exit_time_s=times[exit_index] if exit_index is not None else None,
        soc_at_entry=socs[entry],
        soc_at_exit=socs[end],
        depth_of_discharge_percent=socs[entry] - min(socs[entry:end + 1]),
        min_temperature_c=min(temps[entry:end + 1]),
        average_deficit_w=-sum(window_nets) / len(window_nets),
    )


@dataclass
class PredictionRecord:
    """A stored short-horizon prediction awaiting validation."""

    made_at: float
    target_time: float
    result: PredictionResult
    status: str = "PENDING"  # PENDING → VALIDATED | EXPIRED
    matched_time: Optional[float] = None
    observed_soc: Optional[float] = None
    predicted_soc: Optional[float] = None
    observed_temperature: Optional[float] = None
    predicted_temperature: Optional[float] = None

    @property
    def soc_error(self) -> Optional[float]:
        if self.observed_soc is None or self.predicted_soc is None:
            return None
        return self.observed_soc - self.predicted_soc

    @property
    def temperature_error(self) -> Optional[float]:
        if self.observed_temperature is None or self.predicted_temperature is None:
            return None
        return self.observed_temperature - self.predicted_temperature


class PredictionValidator:
    """Stores predictions and scores them when matching telemetry arrives."""

    def __init__(self, horizon_s: float = 600.0, interval_s: float = 120.0, tolerance_s: float = 30.0,
                 max_records: int = 60) -> None:
        self.horizon_s = horizon_s
        self.interval_s = interval_s
        self.tolerance_s = tolerance_s
        self.records: deque[PredictionRecord] = deque(maxlen=max_records)
        self._last_made: Optional[float] = None

    def due(self, now: float) -> bool:
        """True when it is time to store another prediction."""
        return self._last_made is None or now - self._last_made >= self.interval_s

    def store(self, result: PredictionResult) -> PredictionRecord:
        """Remember a prediction made at ``result.made_at``."""
        record = PredictionRecord(result.made_at, result.made_at + self.horizon_s, result)
        self.records.append(record)
        self._last_made = result.made_at
        return record

    def validate(self, observed_time: float, observed_soc: Optional[float],
                 observed_temperature: Optional[float]) -> list[PredictionRecord]:
        """Score pending predictions against an observation sampled at ``observed_time``.

        The predicted value is interpolated at the *observation's* sample time,
        so the comparison is always between quantities at the same instant.
        """
        validated = []
        for record in self.records:
            if record.status != "PENDING" or observed_time < record.target_time:
                continue
            if observed_time > record.target_time + self.tolerance_s or observed_time > record.result.times[-1]:
                record.status = "EXPIRED"
                continue
            soc, temp = record.result.value_at(observed_time)
            record.status = "VALIDATED"
            record.matched_time = observed_time
            record.observed_soc = observed_soc
            record.predicted_soc = soc
            record.observed_temperature = observed_temperature
            record.predicted_temperature = temp
            validated.append(record)
        return validated

    def expire_old(self, now: float) -> None:
        """Mark predictions whose matching window passed without telemetry as EXPIRED."""
        for record in self.records:
            if record.status == "PENDING" and now > record.target_time + self.tolerance_s:
                record.status = "EXPIRED"

    def reset(self) -> None:
        self.records.clear()
        self._last_made = None
