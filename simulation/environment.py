"""Space environment — sunlight, eclipse and the thermal sink seen by the satellite.

Model summary
-------------
A satellite in low Earth orbit (LEO) is in sunlight for part of each orbit and
in Earth's shadow (eclipse) for the rest. We use a deliberately simple
"cylindrical shadow" schedule:

* orbit period ``P`` (default 94 min for ~500 km altitude),
* eclipse duration ``E`` (default 35 min),
* sunlight while ``phase < P − E``, eclipse otherwise.

The student can also override the schedule manually (forced sunlight or forced
eclipse), change the solar intensity and change the effective radiative sink
temperature used by the thermal model.

Limitations (documented on purpose)
-----------------------------------
* No orbital mechanics, beta angle, penumbra or seasonal variation.
* Earth infrared and albedo are folded into one "effective sink temperature".
* Sun incidence angle on the solar array is a single configurable number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

SOLAR_CONSTANT_W_M2 = 1361.0  # mean total solar irradiance at 1 AU


class IlluminationMode(Enum):
    """How sunlight/eclipse is decided."""

    ORBIT = "Orbit schedule (automatic)"
    FORCE_SUNLIGHT = "Sunlight (manual override)"
    FORCE_ECLIPSE = "Eclipse (manual override)"


@dataclass
class OrbitParameters:
    """Simplified circular-orbit illumination schedule.

    Attributes:
        period_s: Orbit period in seconds.
        eclipse_duration_s: Time spent in Earth's shadow per orbit, in seconds.
        initial_phase_s: Orbit phase at simulation time zero. The default puts
            the first eclipse ten minutes after start so students see it early.
        altitude_km: Descriptive only (not used in calculations).
    """

    period_s: float = 5640.0
    eclipse_duration_s: float = 2100.0
    initial_phase_s: float = 2940.0
    altitude_km: float = 500.0

    def phase_at(self, time_s: float) -> float:
        """Orbit phase in seconds, in ``[0, period_s)``."""
        return (time_s + self.initial_phase_s) % self.period_s

    def sunlit_at(self, time_s: float) -> bool:
        """True when the schedule places the satellite in sunlight."""
        return self.phase_at(time_s) < self.period_s - self.eclipse_duration_s

    def time_to_transition(self, time_s: float) -> float:
        """Seconds until the next sunlight↔eclipse transition."""
        phase = self.phase_at(time_s)
        boundary = self.period_s - self.eclipse_duration_s
        if phase < boundary:
            return boundary - phase
        return self.period_s - phase


@dataclass(frozen=True)
class EnvironmentState:
    """Environment conditions at one instant (simulator ground truth)."""

    time_s: float
    in_sunlight: bool
    irradiance_w_m2: float
    incidence_angle_deg: float
    sink_temperature_c: float
    orbit_phase_fraction: float
    time_to_transition_s: float
    illumination_mode: IlluminationMode


@dataclass
class Environment:
    """Owner of the environment assumptions that the student can change.

    Attributes:
        orbit: Orbit illumination schedule.
        illumination_mode: Automatic orbit schedule or a manual override.
        solar_intensity_w_m2: Irradiance in sunlight (W/m²).
        incidence_angle_deg: Angle between the Sun vector and the array normal.
        sink_temperature_c: Effective radiative sink temperature (°C) that
            represents deep space plus Earth infrared and albedo, averaged.
    """

    orbit: OrbitParameters = field(default_factory=OrbitParameters)
    illumination_mode: IlluminationMode = IlluminationMode.ORBIT
    solar_intensity_w_m2: float = SOLAR_CONSTANT_W_M2
    incidence_angle_deg: float = 30.0
    sink_temperature_c: float = -20.0

    def update(self, time_s: float) -> EnvironmentState:
        """Compute environment conditions for simulation time ``time_s``."""
        if self.illumination_mode is IlluminationMode.FORCE_SUNLIGHT:
            sunlit = True
        elif self.illumination_mode is IlluminationMode.FORCE_ECLIPSE:
            sunlit = False
        else:
            sunlit = self.orbit.sunlit_at(time_s)
        irradiance = self.solar_intensity_w_m2 if sunlit else 0.0
        phase = self.orbit.phase_at(time_s)
        transition = (
            self.orbit.time_to_transition(time_s)
            if self.illumination_mode is IlluminationMode.ORBIT
            else float("inf")
        )
        return EnvironmentState(
            time_s=time_s,
            in_sunlight=sunlit,
            irradiance_w_m2=irradiance,
            incidence_angle_deg=self.incidence_angle_deg,
            sink_temperature_c=self.sink_temperature_c,
            orbit_phase_fraction=phase / self.orbit.period_s,
            time_to_transition_s=transition,
            illumination_mode=self.illumination_mode,
        )
