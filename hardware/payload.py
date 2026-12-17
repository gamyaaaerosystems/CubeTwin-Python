"""Payload — the mission instrument the satellite exists to operate.

The reference payload is an illustrative multispectral imager. It is powered
through a load switch controlled by an OBC GPIO pin. After power is applied it
warms up, then captures images at a fixed interval while consuming its active
power. Everything here is simulated physical behaviour; the firmware learns
about it only through the GPIO "power good" line and the SPI status registers.

State machine::

    OFF --power on--> WARMING_UP --warm-up time--> ACTIVE
     ^                                               |
     +------------------- power off -----------------+
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class PayloadState(Enum):
    """Physical payload state (also exposed through the SPI STATUS register)."""

    OFF = 0
    WARMING_UP = 1
    ACTIVE = 2
    FAULT = 3


@dataclass
class Payload:
    """Illustrative imaging payload.

    Attributes:
        active_power_w: Power while imaging (the "payload demand" control).
        warmup_power_w: Power while warming up.
        warmup_time_s: Warm-up duration after power-on.
        image_interval_s: Time between captured images while ACTIVE.
        image_size_mb: Data volume per image.
    """

    name: str = "Multispectral imager (illustrative)"
    active_power_w: float = 5.0
    warmup_power_w: float = 3.0
    warmup_time_s: float = 20.0
    image_interval_s: float = 30.0
    image_size_mb: float = 4.0
    state: PayloadState = PayloadState.OFF
    time_in_state_s: float = 0.0
    images_captured: int = 0
    data_stored_mb: float = 0.0
    _image_timer_s: float = 0.0

    def power_draw_w(self) -> float:
        """Electrical power drawn in the current state (W)."""
        if self.state is PayloadState.ACTIVE:
            return self.active_power_w
        if self.state is PayloadState.WARMING_UP:
            return self.warmup_power_w
        return 0.0

    def step(self, powered: bool, duration_s: float) -> None:
        """Advance the payload state machine given whether power is applied."""
        if not powered:
            if self.state is not PayloadState.OFF:
                self.state = PayloadState.OFF
                self.time_in_state_s = 0.0
            return
        if self.state is PayloadState.OFF:
            self.state = PayloadState.WARMING_UP
            self.time_in_state_s = 0.0
        self.time_in_state_s += duration_s
        if self.state is PayloadState.WARMING_UP and self.time_in_state_s >= self.warmup_time_s:
            self.state = PayloadState.ACTIVE
            self.time_in_state_s = 0.0
            self._image_timer_s = 0.0
        elif self.state is PayloadState.ACTIVE:
            self._image_timer_s += duration_s
            while self._image_timer_s >= self.image_interval_s:
                self._image_timer_s -= self.image_interval_s
                self.images_captured += 1
                self.data_stored_mb += self.image_size_mb
