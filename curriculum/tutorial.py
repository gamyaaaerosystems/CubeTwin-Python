"""Build Your Own Satellite Digital Twin — the fifteen tutorial chapters.

Each chapter points to one small, runnable file in ``curriculum/build_your_own``.
Following the chapters in order produces a complete, independent mini twin
using only the Python standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent / "build_your_own"


@dataclass(frozen=True)
class Chapter:
    number: int
    title: str
    concept: str
    diagram: str
    file: str
    instructions: list[str]
    expected: str
    experiment: str
    mistakes: list[str]
    verification: list[str]
    project_files: list[str]

    @property
    def path(self) -> Path:
        return CODE_DIR / self.file

    def code(self) -> str:
        return self.path.read_text(encoding="utf-8")

    @property
    def run_command(self) -> str:
        return f"cd curriculum/build_your_own && python3 {self.file}"


def _box(*rows: str) -> str:
    return "\n".join(rows)


CHAPTERS = [
    Chapter(1, "Understand the physical system",
            "A Digital Twin is always a twin *of something*. Start by listing the physical entities, what can be measured "
            "(sensors), what can be changed (actuators) and the few state variables that describe the system.",
            _box("  Sun ──► Solar panel ──► EPS ──► Battery",
                 "                          │",
                 "                          ├──► Computer (firmware)",
                 "                          └──► Payload (camera)",
                 "  Sensors: V, SOC, T, P      Actuator: payload switch"),
            "system.py", ["Create a folder my_twin/", "Create system.py with dictionaries of entities, sensors and actuators",
                          "List the state variables you will need"],
            "Prints the entities, sensors, actuators and state variables.",
            "Add a temperature sensor on the payload. Which new state variable does it need?",
            ["Listing every component instead of the states that matter", "Confusing a sensor (measures) with an actuator (acts)"],
            ["python3 system.py prints four groups", "Every sensor measures a listed state variable"],
            ["hardware/satellite.py", "hardware/component_catalog.py"]),
    Chapter(2, "Create a Python hardware model",
            "Model each physical part as a class with state and a step(dt) method. Together they form the 'physical' "
            "satellite — the truth your twin will try to estimate.",
            _box("  Satellite.step(dt)", "     ├─ SolarPanel.power(in_sunlight)", "     ├─ Payload.load()",
                 "     └─ Battery.apply_power(P_net, dt)   SOC += P·dt/C"),
            "hardware.py", ["Create hardware.py", "Write Battery, SolarPanel, Payload, Sensor and Satellite",
                            "Run one orbit with a 10 s step"],
            "SOC rises in sunlight, falls in eclipse; voltage follows SOC.",
            "Double the payload power and turn it on — does the battery survive one orbit?",
            ["Forgetting to convert seconds to hours (Wh!)", "Letting SOC go below 0 or above 100 %",
             "Unseeded random numbers — runs become irreproducible"],
            ["Hand-check: 3 W for 2100 s from a 30 Wh battery = −5.83 %", "Run twice: identical output"],
            ["hardware/battery.py", "hardware/solar_panel.py", "hardware/payload.py"]),
    Chapter(3, "Develop embedded firmware abstractions",
            "Firmware reads raw registers through a hardware interface; drivers convert counts to engineering units. "
            "Because firmware only knows the interface, the simulator can later be replaced by real hardware.",
            _box("  Driver.read(hw) ──► HardwareInterface.read_register('ADC0')",
                 "                         ├─ SimulatedAdapter (today)", "                         └─ Serial adapter (chapter 14)"),
            "drivers.py", ["Create drivers.py", "Define HardwareInterface (abstract)", "Implement SimulatedAdapter and two drivers"],
            "Measured values within a few millivolts of the truth.",
            "Change the ADC to 10 bits. How much worse is the resolution?",
            ["Firmware importing hardware classes directly (breaks the abstraction)", "Ignoring 'device not responding' (None)"],
            ["Measured voltage ≈ true voltage ± noise", "Unknown device returns None"],
            ["hardware/interfaces.py", "firmware/device_drivers.py"]),
    Chapter(4, "Implement telemetry",
            "Telemetry turns measurements into structured, timestamped, numbered packets.",
            _box("  drivers ──► {type, sequence, sampled_at, values{...}} ──► JSON"),
            "telemetry.py", ["Create telemetry.py", "Add a sequence counter and a timestamp to every packet"],
            "Three JSON packets with increasing sequence numbers and timestamps.",
            "Add a 'quality' flag per value (VALID / MISSING).",
            ["Timestamping on reception instead of at sampling", "Reusing sequence numbers after a reset without a boot counter"],
            ["Sequence strictly increases", "sampled_at equals the satellite time"],
            ["firmware/telemetry_encoder.py", "communication/icd.py"]),
    Chapter(5, "Develop communication",
            "Serialization (JSON), transport (the link) and validation (CRC + sequence check) are separate concerns.",
            _box("  packet ─encode─► bytes+CRC ─link (loss, bit flips)─► Receiver",
                 "                                          CRC ok? sequence new? → ACCEPTED / GAP / CORRUPTED"),
            "link.py", ["Create link.py", "Implement encode/decode with binascii.crc_hqx", "Add a Receiver and a LossyLink"],
            "Some frames lost, corrupted ones rejected, gaps detected.",
            "Set corruption to 1.0 — is any corrupted frame ever accepted?",
            ["Trusting a frame before checking the CRC", "Treating an old frame as new data"],
            ["Flip any bit → CORRUPTED", "Skipped sequence → GAP"], ["communication/protocol.py", "communication/link_channel.py"]),
    Chapter(6, "Build application software",
            "The ground application displays status with its age and sends only supported commands. The satellite "
            "validates again — the firmware always has the final say.",
            _box("  Ground: receive → display(age) → validate(command) ─uplink─► Onboard handler: check SOC → execute"),
            "ground.py", ["Create ground.py", "Display values with their data age", "Validate commands on both sides"],
            "Status line, PAYLOAD_ON executed, unsupported command refused by the ground.",
            "Set the initial SOC to 35 % — who refuses PAYLOAD_ON now?",
            ["Displaying values without their age", "Checking safety only on the ground"],
            ["Unsupported commands never leave the ground", "Low-SOC payload request rejected on board"],
            ["software/ground_station.py", "firmware/command_handler.py"]),
    Chapter(7, "Understand the limitations of traditional monitoring",
            "Traditional monitoring shows the last packet. During loss of signal it freezes: no prediction, no model, no "
            "idea of the present.",
            _box("  t=3360 s  last packet ──► display frozen ……… 20 min ……… truth has moved on"),
            "traditional_monitor.py", ["Create traditional_monitor.py", "Stop delivering frames for 20 minutes", "Compare display and truth"],
            "The display is several percent wrong and shows no warning except its age.",
            "Make the outage start in sunlight instead. Is the error still negative?",
            ["Assuming 'last value' means 'current value'"], ["Error grows with outage length"],
            ["software/ground_station.py", "simulation/engine.py"]),
    Chapter(8, "Introduce a Digital Twin",
            "The twin is an independent virtual representation with its own state and its own (possibly wrong) "
            "parameters. It may only learn about the satellite through telemetry.",
            _box("  Satellite (truth) ──telemetry──► Digital Twin {params, state}", "        ✕ no direct access"),
            "twin.py", ["Create twin.py", "Separate TwinParameters (beliefs) from TwinState (estimate)"],
            "An unsynchronised twin with a default state.",
            "Give the twin a capacity of 27 Wh. Which later chapter will reveal the mistake?",
            ["Letting the twin read hardware objects (that is cheating, not twinning)"], ["The twin imports nothing from hardware.py"],
            ["digital_twin/satellite_twin.py"]),
    Chapter(9, "Develop a mathematical model",
            "The battery energy equation SOC(t+Δt) = SOC(t) + P_net·Δt/C lets the twin compute what it cannot see.",
            _box("  P_net = P_solar(t) − P_base − P_payload", "  SOC ← SOC + P_net · Δt / 3600 / C × 100"),
            "battery_model.py", ["Create battery_model.py", "Implement net_power and propagate_soc", "Compare with a hand calculation"],
            "Model and hand calculation agree exactly over an eclipse.",
            "Add charge efficiency 0.95 — how much does the result change?",
            ["Mixing W and Wh", "Too large a time step around eclipse transitions"], ["Hand calculation matches"],
            ["digital_twin/battery_model.py", "hardware/battery.py"]),
    Chapter(10, "Synchronize physical and virtual states",
            "Propagate the model up to each packet's sampling time, then correct toward the measurement with a gain K.",
            _box("  advance(model, t_sampled) → residual r = z − x̂ → x̂ ← x̂ + K·r"),
            "synchronization.py", ["Create synchronization.py", "Implement advance, ingest and data_age"],
            "The twin tracks the truth within hundredths of a percent.",
            "Try K = 0.05 and K = 1.0 — which is smoother, which is faster?",
            ["Correcting at reception time instead of sampling time", "Gain of 1.0 copies the sensor noise"],
            ["Residuals small and centred on zero"], ["digital_twin/state_synchronization.py", "digital_twin/satellite_twin.py"]),
    Chapter(11, "Introduce prediction",
            "Run the model forward on a copy of the state to forecast the minimum SOC and the time to a threshold.",
            _box("  copy(state) ──model──► SOC(t) for the next orbit ──► min, end, t(30 %)"),
            "prediction.py", ["Create prediction.py", "Forecast with payload on and off"],
            "Payload on through the eclipse crosses 30 % after about half an hour; the twin itself is unchanged.",
            "Find the largest payload power that keeps SOC above 30 %.",
            ["Predicting on the twin's own state (modifies it)"], ["Twin unchanged after forecasting"],
            ["digital_twin/prediction.py"]),
    Chapter(12, "Introduce faults",
            "Faults show up as residuals: slow ones as a persistent bias, sudden ones as a jump.",
            _box("  residual history ─ mean > 0.03 % → slow fault (load)", "                   └ |r| > 0.5 %  → sudden fault (sensor)"),
            "faults.py", ["Create faults.py", "Inject an unexpected load, then a sensor bias", "Detect both"],
            "Both faults detected shortly after injection.",
            "Lower the thresholds until noise causes false alarms. What is the trade-off?",
            ["Thresholds below the noise level (false alarms)", "Detecting on a single sample (no persistence)"],
            ["Each fault detected", "No alarm before injection"], ["digital_twin/anomaly_detection.py", "simulation/fault_injection.py"]),
    Chapter(13, "Validate the Digital Twin",
            "A twin earns trust only by comparing its predictions with measurements that arrive later.",
            _box("  t: predict SOC(t+300 s) ── store ──► t+300 s: compare with telemetry → error statistics"),
            "validation.py", ["Create validation.py", "Store forecasts and score them later"],
            "Dozens of predictions validated with a tiny RMS error.",
            "Give the twin a wrong capacity and watch the RMS error grow.",
            ["Validating against the data used to make the prediction"], ["RMS and worst-case error reported"],
            ["digital_twin/prediction.py"]),
    Chapter(14, "Integrate physical hardware",
            "An extension activity: a serial adapter implements the same HardwareInterface, so drivers and the twin are "
            "unchanged. It is disabled by default; real hardware needs electrical protection, calibration and review.",
            _box("  Drivers ──► HardwareInterface", "               ├─ SimulatedAdapter", "               └─ SerialHardwareAdapter (disabled by default)"),
            "hardware_adapter.py", ["Create hardware_adapter.py", "Validate every reply from outside", "Keep it disabled unless explicitly enabled"],
            "Refusal without enabled=True; values read from a fake serial port.",
            "Write a FakeSerialPort that returns garbage. Does the adapter reject it?",
            ["Enabling actuation by default", "Trusting unvalidated serial input", "No current limiting or isolation"],
            ["Default construction raises PermissionError"], ["hardware/interfaces.py", "documentation/HARDWARE_INTEGRATION.md"]),
    Chapter(15, "Extend the architecture",
            "Add a subsystem to the hardware and a matching model to the twin, then compare them.",
            _box("  hardware: ThermalNode(C=4000)   twin: ThermalNode(C=3600)  → compare after one orbit"),
            "thermal_subsystem.py", ["Create thermal_subsystem.py", "Step both nodes with the same inputs", "Measure the difference"],
            "A small difference caused only by the twin's parameter error.",
            "Feed the twin a temperature measurement every 10 s and correct it as in chapter 10.",
            ["Adding a subsystem to the hardware but forgetting the twin's model"], ["Difference shrinks when the parameters match"],
            ["hardware/thermal.py", "digital_twin/thermal_model.py"]),
]
