# Experiment guide

The **Engineering Experiments** workspace contains 42 experiments in four levels. Every experiment runs on its own
isolated simulation (its own engine and seed) in a background thread, so the main workspaces are never changed.
Inputs are parsed as numbers or fixed choices; nothing you type is executed. Each run reports the actual output,
the expected output, an explanation and verification checks computed from the run.

From a terminal: `python3 main.py --self-test --full` runs all of them; `tests/test_integration.py` checks that
every experiment passes its own checks.

## Anatomy of an experiment

Learning objective · engineering background · prerequisites · related modules and files · editable parameters ·
step-by-step procedure · Run and Reset · actual output · expected output · result explanation · relevant equations ·
source code · suggested student modifications · verification checks · limitations.

To create your own, copy any `ExperimentDefinition` in `experiments/*_experiments.py`, write a runner that builds an
`isolated_engine()`, performs the change, and returns an `ExperimentResult` with `Check`s; then add it to the module's
`EXPERIMENTS` list. It appears in the window automatically.

## Beginner (10)

| Experiment | Objective | Parameters | Verification |
|---|---|---|---|
| **Understand satellite hardware** | Identify every subsystem of a 3U CubeSat and see how much power each one uses. | Illumination, Run for (s) | Power balance closes; No solar power in eclipse |
| **Read battery voltage** | Follow one measurement from the physical battery through the ADC and driver to an engineering value. | Battery SOC (%) | Measurement within 50 mV; Terminal voltage ≤ OCV while discharging |
| **Read temperature** | Compare two temperature sensors with the true temperature in sunlight and eclipse. | Illumination, Run for (s) | Sensors within 2 °C; Direction follows heat balance |
| **Understand sensor sampling** | See how the sampling period controls how often telemetry is produced. | Sampling period (s), Observe for (s) | Period applied on board; Frame count matches |
| **Generate telemetry** | Inspect the structure of a housekeeping telemetry packet. | Run for (s) | Sequence increases; Timestamps monotonic |
| **Encode and decode JSON** | Encode a packet into a frame, decode it again, then flip a bit and watch the CRC reject it. | Byte to corrupt | Round trip; Corruption detected |
| **Calculate power balance** | Calculate net power and see where it goes. | Illumination, Extra load (W) | Balance closes; Extra load visible |
| **Calculate battery SOC** | Predict the final state of charge by energy bookkeeping and compare with the simulation. | Initial SOC (%), Illumination, Duration (s) | Bookkeeping matches; Limits respected |
| **Activate a simulated payload** | Switch the payload on with a real command and watch its state machine and power. | Battery SOC (%), Observe for (s) | Decision matches rule; Consumption rises |
| **Observe sunlight and eclipse** | Follow a full orbit and see how eclipse drives battery discharge. | Duration (s) | No power in eclipse; Eclipse length; SOC falls |

## Intermediate (10)

| Experiment | Objective | Parameters | Verification |
|---|---|---|---|
| **Send an uplink command** | Send a real command and follow it through all eight lifecycle stages. | New sampling period (s) | All stages reached; Effect visible |
| **Receive a downlink packet** | Dissect one received telemetry frame: header, JSON payload and CRC. | Run for (s) | CRC matches; Sync word; Accepted |
| **Validate command acknowledgements** | Match an acknowledgement to its command and measure the round trip. | One-way latency (s) | ACK matches; Round trip |
| **Introduce packet corruption** | Corrupt frames on the link and prove the receiver rejects every one. | Corruption probability, Duration (s) | None leaked; Rate plausible |
| **Detect duplicate telemetry** | Deliver duplicate frames and see the sequence tracker reject them. | Duplicate probability, Duration (s) | None applied; Duplicates counted |
| **Introduce communication latency** | Delay every frame and see how old the ground's data becomes. | One-way latency (s) | Delay ≥ latency; Age ≥ latency |
| **Disconnect and reconnect communication** | Interrupt the link, watch the twin go stale, then reconnect and reconcile. | Outage (s) | Dropped; Gap detected; Resynchronized |
| **Introduce sensor noise** | Measure how sensor noise and ADC quantisation spread the measurements around the truth. | Noise scale, Samples | Noise grows; σ plausible |
| **Introduce low-battery conditions** | Drain the battery in eclipse and watch the firmware protect itself. | Initial SOC (%), Extra load (W), Duration (s) | SAFE mode entered; Payload refused |
| **Observe firmware command rejection** | Send a command the firmware must refuse, in either architecture. | Command, Battery SOC (%), Architecture | Judged on board; No side effects |

## Digital Twin (14)

| Experiment | Objective | Parameters | Verification |
|---|---|---|---|
| **Introduce the Digital Twin** | See what a twin adds to the same telemetry. | Run for (s) | Truth unchanged; Forecast only with twin |
| **Synchronize observed state** | Watch the twin go from unsynchronised to synchronised. | Link latency (s), Run for (s) | Synchronised; Causality |
| **Compare measured and estimated states** | Quantify the twin's estimation error. | Run for (s) | RMS < 1 % |
| **Predict future battery SOC** | Forecast SOC and compare with what actually happens. | Horizon (s), Payload | Max error < 2 % |
| **Predict eclipse discharge** | Forecast depth of discharge across the next eclipse. | Payload during the eclipse | Eclipse predicted; Exit SOC within 2 % |
| **Perform thermal prediction** | Forecast temperature across the orbit. | Horizon (s) | Max error < 4 K |
| **Detect abnormal power consumption** | Inject an unexpected load and watch the detector. | Unexpected load (W) | Detection vs threshold |
| **Detect sensor anomalies** | Break a sensor and see how the twin notices. | Sensor, Fault, Bias, Observe for (s) | Anomaly raised |
| **Analyse stale telemetry** | Measure when data becomes aging and stale. | Sampling period (s) | AGING threshold; STALE threshold |
| **Continue model estimation during communication loss** | Watch the estimate and its uncertainty during an outage. | Outage (s) | Uncertainty grows; Error < 3 % |
| **Reconcile state after communication recovery** | Measure model drift when the link returns. | Outage (s) | Record exists; Close to truth after reconnect |
| **Compare traditional and Digital Twin architectures** | Same outage, two architectures, two answers. | Outage (s) | Twin closer |
| **Perform independent what-if simulations** | Ask a hypothetical question without touching anything. | Payload, Extra load (W), Horizon (s) | Nothing changed |
| **Compare predictions with subsequent measurements** | Score the twin's own predictions. | Run for (s) | Validated; Mean error < 1 % |

## Advanced (8)

| Experiment | Objective | Parameters | Verification |
|---|---|---|---|
| **Connect simulated components through localhost sockets** | Move every frame over a real TCP connection on this computer. | Run for (s) | Delivered; Accepted |
| **Replace a simulated device driver with a mock physical-device adapter** | Feed the unchanged firmware drivers from a different HardwareInterface. | Bench supply voltage (V) | Voltage correct; Missing reported |
| **Add a new sensor** | Build a panel-temperature sensor model and its ADC driver. | Sunlit panel offset (°C), Run for (s) | Conversion error; Sunlit hotter |
| **Add a new telemetry parameter** | Add a channel to the housekeeping packet and prove it survives the link. | TEMP_PANEL value (°C) | Round trip; Existing untouched |
| **Develop a new mathematical model** | Estimate SOC from voltage and compare it with the fuel gauge and the truth. | Assumed internal resistance (Ω), Run for (s) | RMS < 10 %; Resistance matters |
| **Add a new subsystem** | Add a thermostat heater and measure its thermal benefit and energy cost. | Set point (°C), Heater power (W), Eclipse duration (s) | Warmer; Costs energy |
| **Create a new Digital Twin experiment** | Use the experiment template to study the effect of a wrong model parameter. | Capacity belief error (%), Outage (s) | Drift grows |
| **Extend automated verification** | Run invariant checks: determinism, energy conservation, limits, CRC and sequencing. | Seed, Run for (s) | All invariants |
