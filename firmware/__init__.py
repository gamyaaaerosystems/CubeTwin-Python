"""Layer 02 — Embedded Firmware (educational emulation).

Device drivers, the firmware main loop, telemetry encoding, command handling,
safety rules and an isolated bench for step-by-step experiments. Firmware
reaches hardware only through :class:`hardware.interfaces.HardwareInterface`.
This is Python code that emulates embedded concepts; it is not flight firmware.
"""
