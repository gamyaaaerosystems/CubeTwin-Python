# Hardware integration readiness

CubeTwin works completely with simulated hardware. Its interfaces are designed
so that a student can later connect real sensors or a microcontroller — but
**real hardware is never enabled automatically**, and nothing in the
application controls physical devices.

## The hardware abstraction

```text
Firmware drivers (firmware/device_drivers.py)
        │  read_register(bus, device, register) / write_register(...)
        ▼
HardwareInterface (hardware/interfaces.py)
        ├── SimulatedHardwareAdapter   ← used by CubeTwin
        └── Future physical adapter    ← you write this (disabled by default)
```

Drivers, the firmware controller, telemetry, communication, the twin and the
ground software only see register values. Replace the adapter and they keep
working unchanged. The **Replace a simulated device driver with a mock
physical-device adapter** experiment and tutorial chapter 14 show complete,
safe examples (a mock bench supply and a fake serial port).

## Candidate platforms

| Platform | Typical role | Notes |
|---|---|---|
| ESP32 | Sensor front-end streaming readings over USB serial or Wi-Fi | 3.3 V logic, 12-bit ADC (non-linear near the rails — calibrate) |
| Arduino-compatible boards | Simple sensor reading over USB serial | 5 V or 3.3 V logic depending on board |
| Raspberry Pi | Runs Python directly; I²C/SPI sensors on GPIO | No built-in ADC; 3.3 V GPIO is **not** 5 V tolerant |
| Voltage / current monitors (e.g. INA219-class) | Battery voltage, current and power over I²C | Check shunt rating and bus voltage limit |
| Temperature sensors (thermistor, digital I²C) | Board or battery temperature | Self-heating and placement matter |
| Battery fuel gauges | SOC estimation over I²C | Need configuration for the cell chemistry |
| Educational satellite kits | Complete EPS/OBC boards | Follow the kit's own safety documentation |

## Writing an adapter (outline)

1. Subclass `HardwareInterface`; implement `read_register` to request and parse a reading.
2. **Validate everything that comes from outside**: framing, ranges, timeouts → return `None` (MISSING) when in doubt.
3. Map your device's units to the register counts the existing drivers expect, or add a new driver.
4. Make the adapter refuse to start unless explicitly enabled (see `curriculum/build_your_own/hardware_adapter.py`).
5. Keep `write_register` refusing writes until actuation has been designed, reviewed and tested.
6. Add unit tests with a fake port before connecting real hardware.

Optional third-party libraries (for example `pyserial`) are **not** used by
CubeTwin; adding one is your decision and its license must be added to
`THIRD_PARTY_LICENSES.md`.

## Electrical protection and safety

* Never connect battery packs directly to microcontroller pins; use dividers sized for the full charge voltage plus margin.
* Lithium cells can deliver very high currents: fuse the battery, use proper connectors and protection circuits (over-current,
  over/under-voltage, over-temperature), and never leave charging unattended.
* Respect logic levels (3.3 V vs 5 V); use level shifters.
* Share grounds correctly; consider galvanic isolation for anything connected to a computer and a high-energy source.
* Add ESD precautions and current-limited bench supplies during development.

## Communication requirements

* Define a message format with framing and a checksum (the CTP frame is a good model).
* Handle timeouts, disconnections and partial messages.
* Timestamp on the device if possible; otherwise record reception time and say so.

## Verification before trusting real data

1. Calibrate each channel against a reference instrument; record offsets and gains.
2. Compare the adapter's readings with the simulated values for identical conditions.
3. Run the firmware and twin with recorded data first, then live.
4. Re-run the CubeTwin test suite and add adapter tests.
5. Document limitations; results still require independent validation before any real-world engineering use.

**CubeTwin is educational software. It is not intended for real spacecraft command or control.**
