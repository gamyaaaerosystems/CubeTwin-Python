"""Onboard computer (OBC) hardware — the board the embedded firmware runs on.

This models the *hardware* side of the OBC: its power consumption, its GPIO
output latches (pins driven by firmware) and its independent hardware watchdog
timer. The firmware itself lives in :mod:`firmware`.

Watchdog concept
----------------
A watchdog is a hardware countdown timer. Healthy firmware "kicks" (restarts)
it regularly. If the firmware hangs and stops kicking, the timer expires and
forces a processor reset — the most important last-line protection in embedded
systems. Here the reset is reported to the simulation engine, which reboots the
firmware.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# GPIO pin assignments of the reference OBC (shared with firmware drivers).
GPIO_PAYLOAD_ENABLE = 5
GPIO_PAYLOAD_POWER_GOOD = 6


@dataclass
class OnboardComputer:
    """OBC board: MCU, GPIO latches and hardware watchdog."""

    processor: str = "32-bit Arm Cortex-M class MCU (illustrative)"
    clock_mhz: int = 216
    power_w: float = 0.9
    watchdog_timeout_s: float = 12.0
    gpio_outputs: dict[int, bool] = field(default_factory=lambda: {GPIO_PAYLOAD_ENABLE: False})
    uptime_s: float = 0.0
    reset_count: int = 0
    time_since_kick_s: float = 0.0
    watchdog_expired: bool = False

    def kick_watchdog(self) -> None:
        """Restart the watchdog countdown (called by healthy firmware)."""
        self.time_since_kick_s = 0.0

    def write_gpio(self, pin: int, level: bool) -> None:
        """Drive a GPIO output latch."""
        self.gpio_outputs[pin] = bool(level)

    def read_gpio_output(self, pin: int) -> bool:
        """Read back a GPIO output latch."""
        return self.gpio_outputs.get(pin, False)

    def step(self, duration_s: float) -> bool:
        """Advance timers. Returns True if the watchdog forced a reset this step."""
        self.uptime_s += duration_s
        self.time_since_kick_s += duration_s
        self.watchdog_expired = False
        if self.time_since_kick_s >= self.watchdog_timeout_s:
            self.reset()
            self.watchdog_expired = True
            return True
        return False

    def reset(self) -> None:
        """Hardware reset: outputs return to their safe default (all low)."""
        self.reset_count += 1
        self.uptime_s = 0.0
        self.time_since_kick_s = 0.0
        for pin in self.gpio_outputs:
            self.gpio_outputs[pin] = False
