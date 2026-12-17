# Build Your Own Satellite Digital Twin

This guide mirrors the **Build Your Own Digital Twin** workspace. Each chapter has one small, runnable file in
[`curriculum/build_your_own/`](../curriculum/build_your_own/) that uses only the Python standard library and
imports the files of earlier chapters. By chapter 15 you have an independent mini twin: hardware model, drivers,
telemetry, a CRC-checked link, ground software, synchronisation, prediction, fault detection, validation, a
(disabled-by-default) hardware adapter and an extra subsystem.

Run any chapter:

```bash
cd curriculum/build_your_own
python3 hardware.py
```

Every file is executed by `tests/test_learning.py::CurriculumTests::test_tutorial_code_runs`.

## Chapter 01 — Understand the physical system

A Digital Twin is always a twin *of something*. Start by listing the physical entities, what can be measured (sensors), what can be changed (actuators) and the few state variables that describe the system.

```text
  Sun ──► Solar panel ──► EPS ──► Battery
                          │
                          ├──► Computer (firmware)
                          └──► Payload (camera)
  Sensors: V, SOC, T, P      Actuator: payload switch
```

**File to create:** `system.py`  ·  **Run:** `cd curriculum/build_your_own && python3 system.py`

**Steps**

1. Create a folder my_twin/
2. Create system.py with dictionaries of entities, sensors and actuators
3. List the state variables you will need

**Expected behaviour:** Prints the entities, sensors, actuators and state variables.

**Experiment:** Add a temperature sensor on the payload. Which new state variable does it need?

**Common mistakes**

- Listing every component instead of the states that matter
- Confusing a sensor (measures) with an actuator (acts)

**Verification**

- python3 system.py prints four groups
- Every sensor measures a listed state variable

**The full version in CubeTwin:** `hardware/satellite.py`, `hardware/component_catalog.py`

## Chapter 02 — Create a Python hardware model

Model each physical part as a class with state and a step(dt) method. Together they form the 'physical' satellite — the truth your twin will try to estimate.

```text
  Satellite.step(dt)
     ├─ SolarPanel.power(in_sunlight)
     ├─ Payload.load()
     └─ Battery.apply_power(P_net, dt)   SOC += P·dt/C
```

**File to create:** `hardware.py`  ·  **Run:** `cd curriculum/build_your_own && python3 hardware.py`

**Steps**

1. Create hardware.py
2. Write Battery, SolarPanel, Payload, Sensor and Satellite
3. Run one orbit with a 10 s step

**Expected behaviour:** SOC rises in sunlight, falls in eclipse; voltage follows SOC.

**Experiment:** Double the payload power and turn it on — does the battery survive one orbit?

**Common mistakes**

- Forgetting to convert seconds to hours (Wh!)
- Letting SOC go below 0 or above 100 %
- Unseeded random numbers — runs become irreproducible

**Verification**

- Hand-check: 3 W for 2100 s from a 30 Wh battery = −5.83 %
- Run twice: identical output

**The full version in CubeTwin:** `hardware/battery.py`, `hardware/solar_panel.py`, `hardware/payload.py`

## Chapter 03 — Develop embedded firmware abstractions

Firmware reads raw registers through a hardware interface; drivers convert counts to engineering units. Because firmware only knows the interface, the simulator can later be replaced by real hardware.

```text
  Driver.read(hw) ──► HardwareInterface.read_register('ADC0')
                         ├─ SimulatedAdapter (today)
                         └─ Serial adapter (chapter 14)
```

**File to create:** `drivers.py`  ·  **Run:** `cd curriculum/build_your_own && python3 drivers.py`

**Steps**

1. Create drivers.py
2. Define HardwareInterface (abstract)
3. Implement SimulatedAdapter and two drivers

**Expected behaviour:** Measured values within a few millivolts of the truth.

**Experiment:** Change the ADC to 10 bits. How much worse is the resolution?

**Common mistakes**

- Firmware importing hardware classes directly (breaks the abstraction)
- Ignoring 'device not responding' (None)

**Verification**

- Measured voltage ≈ true voltage ± noise
- Unknown device returns None

**The full version in CubeTwin:** `hardware/interfaces.py`, `firmware/device_drivers.py`

## Chapter 04 — Implement telemetry

Telemetry turns measurements into structured, timestamped, numbered packets.

```text
  drivers ──► {type, sequence, sampled_at, values{...}} ──► JSON
```

**File to create:** `telemetry.py`  ·  **Run:** `cd curriculum/build_your_own && python3 telemetry.py`

**Steps**

1. Create telemetry.py
2. Add a sequence counter and a timestamp to every packet

**Expected behaviour:** Three JSON packets with increasing sequence numbers and timestamps.

**Experiment:** Add a 'quality' flag per value (VALID / MISSING).

**Common mistakes**

- Timestamping on reception instead of at sampling
- Reusing sequence numbers after a reset without a boot counter

**Verification**

- Sequence strictly increases
- sampled_at equals the satellite time

**The full version in CubeTwin:** `firmware/telemetry_encoder.py`, `communication/icd.py`

## Chapter 05 — Develop communication

Serialization (JSON), transport (the link) and validation (CRC + sequence check) are separate concerns.

```text
  packet ─encode─► bytes+CRC ─link (loss, bit flips)─► Receiver
                                          CRC ok? sequence new? → ACCEPTED / GAP / CORRUPTED
```

**File to create:** `link.py`  ·  **Run:** `cd curriculum/build_your_own && python3 link.py`

**Steps**

1. Create link.py
2. Implement encode/decode with binascii.crc_hqx
3. Add a Receiver and a LossyLink

**Expected behaviour:** Some frames lost, corrupted ones rejected, gaps detected.

**Experiment:** Set corruption to 1.0 — is any corrupted frame ever accepted?

**Common mistakes**

- Trusting a frame before checking the CRC
- Treating an old frame as new data

**Verification**

- Flip any bit → CORRUPTED
- Skipped sequence → GAP

**The full version in CubeTwin:** `communication/protocol.py`, `communication/link_channel.py`

## Chapter 06 — Build application software

The ground application displays status with its age and sends only supported commands. The satellite validates again — the firmware always has the final say.

```text
  Ground: receive → display(age) → validate(command) ─uplink─► Onboard handler: check SOC → execute
```

**File to create:** `ground.py`  ·  **Run:** `cd curriculum/build_your_own && python3 ground.py`

**Steps**

1. Create ground.py
2. Display values with their data age
3. Validate commands on both sides

**Expected behaviour:** Status line, PAYLOAD_ON executed, unsupported command refused by the ground.

**Experiment:** Set the initial SOC to 35 % — who refuses PAYLOAD_ON now?

**Common mistakes**

- Displaying values without their age
- Checking safety only on the ground

**Verification**

- Unsupported commands never leave the ground
- Low-SOC payload request rejected on board

**The full version in CubeTwin:** `software/ground_station.py`, `firmware/command_handler.py`

## Chapter 07 — Understand the limitations of traditional monitoring

Traditional monitoring shows the last packet. During loss of signal it freezes: no prediction, no model, no idea of the present.

```text
  t=3360 s  last packet ──► display frozen ……… 20 min ……… truth has moved on
```

**File to create:** `traditional_monitor.py`  ·  **Run:** `cd curriculum/build_your_own && python3 traditional_monitor.py`

**Steps**

1. Create traditional_monitor.py
2. Stop delivering frames for 20 minutes
3. Compare display and truth

**Expected behaviour:** The display is several percent wrong and shows no warning except its age.

**Experiment:** Make the outage start in sunlight instead. Is the error still negative?

**Common mistakes**

- Assuming 'last value' means 'current value'

**Verification**

- Error grows with outage length

**The full version in CubeTwin:** `software/ground_station.py`, `simulation/engine.py`

## Chapter 08 — Introduce a Digital Twin

The twin is an independent virtual representation with its own state and its own (possibly wrong) parameters. It may only learn about the satellite through telemetry.

```text
  Satellite (truth) ──telemetry──► Digital Twin {params, state}
        ✕ no direct access
```

**File to create:** `twin.py`  ·  **Run:** `cd curriculum/build_your_own && python3 twin.py`

**Steps**

1. Create twin.py
2. Separate TwinParameters (beliefs) from TwinState (estimate)

**Expected behaviour:** An unsynchronised twin with a default state.

**Experiment:** Give the twin a capacity of 27 Wh. Which later chapter will reveal the mistake?

**Common mistakes**

- Letting the twin read hardware objects (that is cheating, not twinning)

**Verification**

- The twin imports nothing from hardware.py

**The full version in CubeTwin:** `digital_twin/satellite_twin.py`

## Chapter 09 — Develop a mathematical model

The battery energy equation SOC(t+Δt) = SOC(t) + P_net·Δt/C lets the twin compute what it cannot see.

```text
  P_net = P_solar(t) − P_base − P_payload
  SOC ← SOC + P_net · Δt / 3600 / C × 100
```

**File to create:** `battery_model.py`  ·  **Run:** `cd curriculum/build_your_own && python3 battery_model.py`

**Steps**

1. Create battery_model.py
2. Implement net_power and propagate_soc
3. Compare with a hand calculation

**Expected behaviour:** Model and hand calculation agree exactly over an eclipse.

**Experiment:** Add charge efficiency 0.95 — how much does the result change?

**Common mistakes**

- Mixing W and Wh
- Too large a time step around eclipse transitions

**Verification**

- Hand calculation matches

**The full version in CubeTwin:** `digital_twin/battery_model.py`, `hardware/battery.py`

## Chapter 10 — Synchronize physical and virtual states

Propagate the model up to each packet's sampling time, then correct toward the measurement with a gain K.

```text
  advance(model, t_sampled) → residual r = z − x̂ → x̂ ← x̂ + K·r
```

**File to create:** `synchronization.py`  ·  **Run:** `cd curriculum/build_your_own && python3 synchronization.py`

**Steps**

1. Create synchronization.py
2. Implement advance, ingest and data_age

**Expected behaviour:** The twin tracks the truth within hundredths of a percent.

**Experiment:** Try K = 0.05 and K = 1.0 — which is smoother, which is faster?

**Common mistakes**

- Correcting at reception time instead of sampling time
- Gain of 1.0 copies the sensor noise

**Verification**

- Residuals small and centred on zero

**The full version in CubeTwin:** `digital_twin/state_synchronization.py`, `digital_twin/satellite_twin.py`

## Chapter 11 — Introduce prediction

Run the model forward on a copy of the state to forecast the minimum SOC and the time to a threshold.

```text
  copy(state) ──model──► SOC(t) for the next orbit ──► min, end, t(30 %)
```

**File to create:** `prediction.py`  ·  **Run:** `cd curriculum/build_your_own && python3 prediction.py`

**Steps**

1. Create prediction.py
2. Forecast with payload on and off

**Expected behaviour:** Payload on through the eclipse crosses 30 % after about half an hour; the twin itself is unchanged.

**Experiment:** Find the largest payload power that keeps SOC above 30 %.

**Common mistakes**

- Predicting on the twin's own state (modifies it)

**Verification**

- Twin unchanged after forecasting

**The full version in CubeTwin:** `digital_twin/prediction.py`

## Chapter 12 — Introduce faults

Faults show up as residuals: slow ones as a persistent bias, sudden ones as a jump.

```text
  residual history ─ mean > 0.03 % → slow fault (load)
                   └ |r| > 0.5 %  → sudden fault (sensor)
```

**File to create:** `faults.py`  ·  **Run:** `cd curriculum/build_your_own && python3 faults.py`

**Steps**

1. Create faults.py
2. Inject an unexpected load, then a sensor bias
3. Detect both

**Expected behaviour:** Both faults detected shortly after injection.

**Experiment:** Lower the thresholds until noise causes false alarms. What is the trade-off?

**Common mistakes**

- Thresholds below the noise level (false alarms)
- Detecting on a single sample (no persistence)

**Verification**

- Each fault detected
- No alarm before injection

**The full version in CubeTwin:** `digital_twin/anomaly_detection.py`, `simulation/fault_injection.py`

## Chapter 13 — Validate the Digital Twin

A twin earns trust only by comparing its predictions with measurements that arrive later.

```text
  t: predict SOC(t+300 s) ── store ──► t+300 s: compare with telemetry → error statistics
```

**File to create:** `validation.py`  ·  **Run:** `cd curriculum/build_your_own && python3 validation.py`

**Steps**

1. Create validation.py
2. Store forecasts and score them later

**Expected behaviour:** Dozens of predictions validated with a tiny RMS error.

**Experiment:** Give the twin a wrong capacity and watch the RMS error grow.

**Common mistakes**

- Validating against the data used to make the prediction

**Verification**

- RMS and worst-case error reported

**The full version in CubeTwin:** `digital_twin/prediction.py`

## Chapter 14 — Integrate physical hardware

An extension activity: a serial adapter implements the same HardwareInterface, so drivers and the twin are unchanged. It is disabled by default; real hardware needs electrical protection, calibration and review.

```text
  Drivers ──► HardwareInterface
               ├─ SimulatedAdapter
               └─ SerialHardwareAdapter (disabled by default)
```

**File to create:** `hardware_adapter.py`  ·  **Run:** `cd curriculum/build_your_own && python3 hardware_adapter.py`

**Steps**

1. Create hardware_adapter.py
2. Validate every reply from outside
3. Keep it disabled unless explicitly enabled

**Expected behaviour:** Refusal without enabled=True; values read from a fake serial port.

**Experiment:** Write a FakeSerialPort that returns garbage. Does the adapter reject it?

**Common mistakes**

- Enabling actuation by default
- Trusting unvalidated serial input
- No current limiting or isolation

**Verification**

- Default construction raises PermissionError

**The full version in CubeTwin:** `hardware/interfaces.py`, `documentation/HARDWARE_INTEGRATION.md`

## Chapter 15 — Extend the architecture

Add a subsystem to the hardware and a matching model to the twin, then compare them.

```text
  hardware: ThermalNode(C=4000)   twin: ThermalNode(C=3600)  → compare after one orbit
```

**File to create:** `thermal_subsystem.py`  ·  **Run:** `cd curriculum/build_your_own && python3 thermal_subsystem.py`

**Steps**

1. Create thermal_subsystem.py
2. Step both nodes with the same inputs
3. Measure the difference

**Expected behaviour:** A small difference caused only by the twin's parameter error.

**Experiment:** Feed the twin a temperature measurement every 10 s and correct it as in chapter 10.

**Common mistakes**

- Adding a subsystem to the hardware but forgetting the twin's model

**Verification**

- Difference shrinks when the parameters match

**The full version in CubeTwin:** `hardware/thermal.py`, `digital_twin/thermal_model.py`
