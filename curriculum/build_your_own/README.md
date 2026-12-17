# Build Your Own Digital Twin — companion code

One small file per tutorial chapter. Each file builds on the previous ones and
can be run on its own:

```bash
cd curriculum/build_your_own
python3 hardware.py
```

| Chapter | File | Run it to see |
|---|---|---|
| 01 | system.py | the entities, sensors, actuators and state |
| 02 | hardware.py | a simulated satellite after 4000 s |
| 03 | drivers.py | true vs measured values through a hardware interface |
| 04 | telemetry.py | timestamped, numbered JSON housekeeping packets |
| 05 | link.py | CRC-checked frames over a lossy link |
| 06 | ground.py | a ground display and validated commands |
| 07 | traditional_monitor.py | a frozen display during loss of signal |
| 08 | twin.py | an independent virtual representation |
| 09 | battery_model.py | the energy-balance model vs a hand calculation |
| 10 | synchronization.py | the twin locked to telemetry |
| 11 | prediction.py | forecasts with and without the payload |
| 12 | faults.py | detection of an unexpected load and a sensor bias |
| 13 | validation.py | predictions scored against later measurements |
| 14 | hardware_adapter.py | a disabled-by-default physical adapter (fake port) |
| 15 | thermal_subsystem.py | a new subsystem in hardware and twin |

Everything uses only the Python standard library. Nothing here talks to real
hardware: chapter 14 uses a fake serial port and refuses to run unless you
explicitly enable it.
