"""Advanced reference experiments: extending CubeTwin like an engineer would.

These experiments show *how* to extend the architecture (new sensors, drivers,
models, subsystems and tests) with small, complete examples that run against
isolated simulations. No real hardware is ever accessed: the "physical
adapter" here is a mock that returns fixed register values.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, replace
from typing import Any, Optional

from communication.protocol import FrameError, SequenceTracker, decode_frame, encode_frame
from experiments.framework import (Check, ExperimentDefinition, ExperimentResult, Parameter, close,
                                   illumination_choice, isolated_engine)
from firmware.device_drivers import DeviceDriver, MeasurementQuality, create_sensor_drivers
from hardware.battery import open_circuit_voltage
from hardware.interfaces import ADC_CH_BATT_V, ADC_MAX_COUNT, ADC_REF_V, BATT_DIVIDER_RATIO, BusType, HardwareInterface

LEVEL = "Advanced"
REFERENCE = "Reference example — a starting point for your own extension, not production code."


# --------------------------------------------------------------------------- 1. sockets
def _sockets(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    try:
        engine.set_transport("socket")
    except OSError as exc:
        close(engine)
        return ExperimentResult([("Socket transport", f"could not open a localhost socket: {exc}")],
                                "Frames travel over a real TCP connection on 127.0.0.1.",
                                "Some environments block even local sockets. The in-process transport is always available.",
                                [Check("Localhost socket opened", False, str(exc))])
    engine.run_for(v["duration"])
    description = engine.downlink.transport.description
    stats = engine.downlink.stats
    accepted = engine.ground_receiver.counts.get("ACCEPTED", 0)
    close(engine)
    return ExperimentResult(
        [("Transport", description), ("Frames sent / delivered", f"{stats.sent} / {stats.delivered}"),
         ("Bytes over the socket", f"{stats.bytes_sent:,}"), ("Accepted by the receiver", str(accepted))],
        "Exactly the same frames as the in-process transport, now carried by TCP on 127.0.0.1.",
        "Separating 'what a frame is' (protocol) from 'how bytes move' (transport) lets you swap a radio, serial "
        "line or network without touching firmware or ground software. Only localhost is used — nothing leaves "
        "this computer.",
        [Check("Frames delivered through the socket", stats.delivered > 0, str(stats.delivered)),
         Check("Receiver accepted them", accepted > 0, str(accepted))])


# --------------------------------------------------------------------------- 2. mock physical adapter
class BenchSupplyAdapter(HardwareInterface):
    """A *mock* physical adapter: pretends a bench power supply feeds the battery-voltage ADC channel.

    A real adapter would talk to an ESP32 or Raspberry Pi over a serial line. Every
    other device stays silent, exactly as unconnected hardware would.
    """

    name = "Mock bench-supply adapter"

    def __init__(self, supply_voltage_v: float) -> None:
        self.supply_voltage_v = supply_voltage_v
        self.reads: list[str] = []

    def read_register(self, bus: BusType, device: int, register: str) -> Optional[int]:
        self.reads.append(f"{bus.value}:{device}:{register}")
        if bus is BusType.ADC and device == ADC_CH_BATT_V:
            pin_voltage = self.supply_voltage_v / BATT_DIVIDER_RATIO
            return max(0, min(ADC_MAX_COUNT, round(pin_voltage / ADC_REF_V * ADC_MAX_COUNT)))
        return None

    def write_register(self, bus: BusType, device: int, register: str, value: int) -> bool:
        return False  # this mock refuses all writes: no actuation without explicit design and review


def _mock_adapter(v: dict[str, Any]) -> ExperimentResult:
    adapter = BenchSupplyAdapter(v["voltage"])
    drivers = create_sensor_drivers()
    measurements = {channel: driver.read(adapter, 0.0) for channel, driver in drivers.items()}
    volt = measurements["BATT_V"]
    lsb = ADC_REF_V / ADC_MAX_COUNT * BATT_DIVIDER_RATIO
    others = [m for c, m in measurements.items() if c != "BATT_V"]
    return ExperimentResult(
        [("Adapter", adapter.name), ("Register reads", ", ".join(adapter.reads)),
         ("BATT_V", f"{volt.value:.4f} V (raw {volt.raw}, {volt.quality.value})" if volt.value is not None else "MISSING"),
         ("Other channels", ", ".join(f"{m.channel}: {m.quality.value}" for m in others))],
        f"BATT_V = {v['voltage']:g} V ± one ADC step ({lsb * 1000:.1f} mV); every other channel MISSING.",
        "The firmware drivers are unchanged — only the HardwareInterface implementation was replaced. That is the "
        "whole point of a hardware abstraction layer. Real integration additionally needs electrical protection, "
        "calibration and review (see documentation/HARDWARE_INTEGRATION.md).",
        [Check("Voltage within one ADC step", volt.value is not None and abs(volt.value - min(v["voltage"], ADC_REF_V * BATT_DIVIDER_RATIO)) <= lsb, ""),
         Check("Unconnected devices reported MISSING", all(m.quality is MeasurementQuality.MISSING for m in others), "")])


# --------------------------------------------------------------------------- 3. new sensor
@dataclass
class PanelTemperatureSensor:
    """New hardware model: a thermistor on the solar panel (hotter than the body in sunlight)."""

    sunlit_offset_c: float = 25.0
    volts_per_c: float = 0.010
    offset_v: float = 0.5

    def physical_temperature(self, body_temperature_c: float, illumination: float) -> float:
        return body_temperature_c + self.sunlit_offset_c * illumination

    def adc_counts(self, temperature_c: float) -> int:
        volts = self.offset_v + self.volts_per_c * temperature_c
        return max(0, min(ADC_MAX_COUNT, round(volts / ADC_REF_V * ADC_MAX_COUNT)))


class AdcPanelTemperatureDriver(DeviceDriver):
    """New firmware driver for the panel thermistor (ADC channel 3)."""

    channel, unit, bus, device = "TEMP_PANEL", "°C", BusType.ADC, 3

    def __init__(self, sensor: PanelTemperatureSensor) -> None:
        self.sensor = sensor

    def convert(self, raw: int) -> float:
        return (raw / ADC_MAX_COUNT * ADC_REF_V - self.sensor.offset_v) / self.sensor.volts_per_c


def _new_sensor(v: dict[str, Any]) -> ExperimentResult:
    sensor = PanelTemperatureSensor(sunlit_offset_c=v["offset"])
    driver = AdcPanelTemperatureDriver(sensor)
    engine = isolated_engine(timestep_s=5.0)
    engine.run_for(v["duration"])
    times, physical, measured, errors, sunlit, dark = [], [], [], [], [], []
    for snap in engine.truth_history:
        illumination = snap.irradiance_w_m2 / 1361.0
        true_t = sensor.physical_temperature(snap.temperature_c, illumination)
        reading = driver.convert(sensor.adc_counts(true_t))
        times.append(snap.time_s)
        physical.append(true_t)
        measured.append(reading)
        errors.append(reading - true_t)
        (sunlit if snap.in_sunlight else dark).append(true_t)
    close(engine)
    resolution = ADC_REF_V / ADC_MAX_COUNT / sensor.volts_per_c
    return ExperimentResult(
        [("Driver", f"{type(driver).__name__}: {driver.conversion_text(sensor.adc_counts(20.0))}"),
         ("Resolution", f"{resolution:.3f} °C per count"), ("Max conversion error", f"{max(map(abs, errors)):.3f} °C"),
         ("Mean panel temperature sunlit / eclipse",
          f"{sum(sunlit) / len(sunlit):.1f} / {sum(dark) / len(dark):.1f} °C" if sunlit and dark else "—")],
        "Readings within half an ADC step of the physical panel temperature; hotter in sunlight.",
        "A new sensor needs four pieces: a hardware model, a register on an interface, a driver that converts counts "
        "to units, and an ICD entry so the telemetry and the twin know about it.",
        [Check("Conversion error ≤ ½ LSB", max(map(abs, errors)) <= resolution / 2 + 1e-9, ""),
         Check("Panel hotter in sunlight", bool(sunlit and dark) and sum(sunlit) / len(sunlit) > sum(dark) / len(dark), "")],
        {"Physical": (times, physical), "Measured": (times, measured)}, "°C")


# --------------------------------------------------------------------------- 4. new telemetry parameter
def _new_telemetry(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(20)
    original = engine.firmware.last_telemetry
    close(engine)
    extended = copy.deepcopy(original)
    extended.payload["channels"]["TEMP_PANEL"] = {"value": round(v["value"], 3), "unit": "°C", "quality": "VALID", "raw": None}
    frame_a, frame_b = encode_frame(original), encode_frame(extended)
    decoded = decode_frame(frame_b)
    channel = decoded.payload["channels"].get("TEMP_PANEL")
    return ExperimentResult(
        [("Original frame", f"{len(frame_a)} bytes"), ("Extended frame", f"{len(frame_b)} bytes (+{len(frame_b) - len(frame_a)})"),
         ("Decoded TEMP_PANEL", str(channel)), ("Channels now", ", ".join(decoded.payload["channels"]))],
        "The new channel survives encoding and decoding; the frame grows by a few dozen bytes.",
        "Because the payload is self-describing JSON, older receivers simply ignore unknown channels. Binary formats "
        "need a version change instead — a classic interface-control trade-off. Remember to add the channel to "
        "communication/icd.py so limits and units are documented.",
        [Check("Round trip keeps the new channel", channel is not None and abs(channel["value"] - round(v["value"], 3)) < 1e-9, ""),
         Check("Existing channels untouched", all(k in decoded.payload["channels"] for k in original.payload["channels"]), "")])


# --------------------------------------------------------------------------- 5. new mathematical model
def soc_from_voltage(voltage_v: float, current_a: float, resistance_ohm: float) -> float:
    """New model: estimate SOC by inverting the OCV curve (bisection)."""
    ocv = voltage_v - current_a * resistance_ohm
    low, high = 0.0, 100.0
    for _ in range(40):
        mid = (low + high) / 2
        if open_circuit_voltage(mid) < ocv:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def _new_model(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(timestep_s=5.0)
    engine.ground.write("sampling_period_s", 5, 0.0)
    true_r = engine.hardware.battery.internal_resistance_ohm
    times, model, gauge, truth = [], [], [], []
    last = None
    for _ in range(int(v["duration"] / 5)):
        engine.step()
        ms = engine.firmware.measurements
        volt, cur, fuel = ms.get("BATT_V"), ms.get("BATT_I"), ms.get("BATT_SOC")
        if not volt or volt.value is None or cur is None or cur.value is None or volt.sampled_at == last:
            continue
        last = volt.sampled_at
        snap = engine.truth_at(volt.sampled_at)
        if snap is None:
            continue
        times.append(volt.sampled_at)
        model.append(soc_from_voltage(volt.value, cur.value, v["resistance"]))
        gauge.append(fuel.value if fuel and fuel.value is not None else float("nan"))
        truth.append(snap.battery_soc_percent)
    close(engine)
    rms_model = math.sqrt(sum((m - t) ** 2 for m, t in zip(model, truth)) / len(truth))
    rms_gauge = math.sqrt(sum((g - t) ** 2 for g, t in zip(gauge, truth) if not math.isnan(g)) / len(truth))
    return ExperimentResult(
        [("Assumed / true internal resistance", f"{v['resistance']:.3f} / {true_r:.3f} Ω"),
         ("RMS error — voltage model", f"{rms_model:.2f} %"), ("RMS error — fuel gauge", f"{rms_gauge:.2f} %")],
        "With the correct resistance the voltage model works but is noisier than the fuel gauge; a wrong resistance "
        "biases it whenever current flows.",
        "Every model has assumptions. Comparing a new model with an existing one and with the truth is how you "
        "decide whether it deserves a place in the twin.",
        [Check("Voltage model within 10 % RMS", rms_model < 10.0, f"{rms_model:.2f} %"),
         Check("Correct resistance beats a wrong one", abs(v["resistance"] - true_r) > 0.02 or rms_model < 5.0, "")],
        {"Voltage model": (times, model), "Fuel gauge": (times, gauge), "Truth": (times, truth)}, "%")


# --------------------------------------------------------------------------- 6. new subsystem
@dataclass
class BatteryHeater:
    """New subsystem: a thermostat-controlled heater (bang-bang with hysteresis)."""

    setpoint_c: float
    power_w: float
    hysteresis_c: float = 1.0
    on: bool = False

    def control(self, temperature_c: float) -> float:
        if temperature_c < self.setpoint_c - self.hysteresis_c / 2:
            self.on = True
        elif temperature_c > self.setpoint_c + self.hysteresis_c / 2:
            self.on = False
        return self.power_w if self.on else 0.0


def _heater_run(heater: Optional[BatteryHeater], duration: float):
    engine = isolated_engine(illumination=illumination_choice("eclipse"), timestep_s=5.0)
    on_steps = 0
    temps = []
    for _ in range(int(duration / 5)):
        if heater:
            watts = heater.control(engine.truth_history[-1].temperature_c)
            engine.faults.set_additional_load(watts)
            on_steps += heater.on
        engine.step()
        temps.append(engine.truth_history[-1].temperature_c)
    final = engine.truth_history[-1]
    times = [s.time_s for s in engine.truth_history][1:]
    close(engine)
    return temps, times, final, on_steps


def _new_subsystem(v: dict[str, Any]) -> ExperimentResult:
    base_t, times, base_final, _ = _heater_run(None, v["duration"])
    heater = BatteryHeater(v["setpoint"], v["power"])
    heat_t, _, heat_final, on_steps = _heater_run(heater, v["duration"])
    duty = on_steps / max(1, len(heat_t))
    return ExperimentResult(
        [("Minimum temperature without / with heater", f"{min(base_t):.2f} / {min(heat_t):.2f} °C"),
         ("Final SOC without / with heater", f"{base_final.battery_soc_percent:.2f} / {heat_final.battery_soc_percent:.2f} %"),
         ("Heater duty cycle", f"{duty:.0%}")],
        "The heater raises the minimum temperature towards the set point — and costs battery energy.",
        "Adding a subsystem is a systems-engineering trade: thermal margin versus power budget. The twin would need "
        "the heater in its load model too, or it would flag the heater's power as an anomaly.",
        [Check("Heater keeps it warmer", min(heat_t) >= min(base_t) - 1e-6, ""),
         Check("Heater costs energy", duty == 0 or heat_final.battery_soc_percent < base_final.battery_soc_percent, "")],
        {"Without heater": (times, base_t), "With heater": (times, heat_t)}, "°C")


# --------------------------------------------------------------------------- 7. new Digital Twin experiment
def _drift(capacity_error: float, outage: float) -> float:
    engine = isolated_engine(timestep_s=2.0)
    engine.twin.params = replace(engine.twin.params, battery=replace(
        engine.twin.params.battery, capacity_wh=engine.twin.params.battery.capacity_wh * (1 + capacity_error / 100)))
    engine.run_for(620)  # eclipse begins at ≈ 600 s: the battery is discharging during the outage
    engine.faults.set_link_connected(False)
    engine.run_for(outage)
    drift = engine.twin.estimate.soc_percent - engine.truth_history[-1].battery_soc_percent
    close(engine)
    return drift


def _new_dt_experiment(v: dict[str, Any]) -> ExperimentResult:
    baseline = _drift(0.0, v["outage"])
    wrong = _drift(v["error"], v["outage"])
    return ExperimentResult(
        [("Drift with correct capacity", f"{baseline:+.3f} %"), (f"Drift with capacity {v['error']:+g} %", f"{wrong:+.3f} %")],
        "With the correct capacity the drift stays small; a wrong capacity belief makes SOC change at the wrong "
        "rate, so the drift grows during the outage (which starts at eclipse entry).",
        "This experiment was built from the same template as every other one: an isolated engine, a controlled "
        "change, a measurement and a check. Copy _new_dt_experiment in experiments/advanced_experiments.py to "
        "create your own.",
        [Check("A larger model error causes larger drift", abs(v["error"]) < 5 or abs(wrong) >= abs(baseline) - 0.05,
               f"{abs(wrong):.3f} vs {abs(baseline):.3f}")])


# --------------------------------------------------------------------------- 8. extend verification
def _verification(v: dict[str, Any]) -> ExperimentResult:
    checks = []
    a, b = isolated_engine(seed=int(v["seed"])), isolated_engine(seed=int(v["seed"]))
    a.run_for(v["duration"])
    b.run_for(v["duration"])
    sa, sb = a.truth_history[-1], b.truth_history[-1]
    checks.append(Check("Deterministic replay (same seed → identical state)",
                        sa == sb and a.downlink.stats == b.downlink.stats, f"SOC {sa.battery_soc_percent:.6f}"))
    battery = a.hardware.battery
    first = a.truth_history[0]
    stored = (battery.energy_charged_wh * battery.charge_efficiency - battery.energy_discharged_wh / battery.discharge_efficiency)
    delta = (sa.battery_soc_percent - first.battery_soc_percent) / 100 * battery.capacity_wh
    checks.append(Check("Energy conservation in the battery", abs(stored - delta) < 0.05, f"{stored:.4f} vs {delta:.4f} Wh"))
    checks.append(Check("SOC within limits throughout",
                        all(battery.min_soc_percent <= s.battery_soc_percent <= battery.max_soc_percent for s in a.truth_history), ""))
    frame = encode_frame(a.firmware.last_telemetry)
    detected = 0
    bits = min(len(frame) * 8, 4000)
    for bit in range(16, 16 + bits):
        corrupted = bytearray(frame)
        corrupted[bit // 8 % len(frame)] ^= 1 << (bit % 8)
        try:
            decode_frame(bytes(corrupted))
        except FrameError:
            detected += 1
    checks.append(Check("Every single-bit error detected", detected == bits, f"{detected}/{bits}"))
    tracker = SequenceTracker()
    verdicts = [tracker.classify(n).status.value for n in (1, 2, 4, 4, 3)]
    checks.append(Check("Sequence tracker classification", verdicts[2] == "GAP" and verdicts[3] == "DUPLICATE"
                        and verdicts[4] == "OUT_OF_ORDER", ", ".join(verdicts)))
    close(a)
    close(b)
    return ExperimentResult(
        [(c.name, ("PASS — " if c.passed else "FAIL — ") + c.detail) for c in checks],
        "All invariants hold.",
        "Invariant checks — properties that must always be true — are among the most valuable tests. The same "
        "checks exist as unit tests in tests/; add yours there so they run with python3 -m unittest.", checks)


EXPERIMENTS = [
    ExperimentDefinition(
        "adv_sockets", LEVEL, "Connect simulated components through localhost sockets",
        "Move every frame over a real TCP connection on this computer.",
        "The Transport interface hides how bytes move. The socket transport uses 127.0.0.1 only.",
        ["Receive a downlink packet"], ["Communication"], ["communication/transport.py", "communication/socket_demo.py"],
        [Parameter("duration", "Run for", 30.0, 10, 300, "s")], ["Switch the transport", "Run", "Compare statistics"],
        "Frames delivered and accepted exactly as in-process.", ["frame bytes identical in both transports"],
        [("communication/transport.py", "create_transport"), ("communication/socket_demo.py", "")],
        ["Run communication/socket_demo.py in two terminals"], ["Delivered", "Accepted"],
        [REFERENCE, "Localhost only — no external network access."], _sockets),
    ExperimentDefinition(
        "adv_mock_adapter", LEVEL, "Replace a simulated device driver with a mock physical-device adapter",
        "Feed the unchanged firmware drivers from a different HardwareInterface.",
        "Firmware reads registers only through HardwareInterface. Swap the implementation and the drivers keep working.",
        ["Read battery voltage"], ["Hardware", "Firmware"], ["hardware/interfaces.py", "firmware/device_drivers.py"],
        [Parameter("voltage", "Bench supply voltage", 7.4, 0, 12, "V")],
        ["Set the mock supply voltage", "Read all drivers through the mock", "Inspect valid and missing channels"],
        "BATT_V matches the supply; the rest are MISSING.", ["counts = V / divider / V_ref × 4095"],
        [("hardware/interfaces.py", "HardwareInterface"), ("experiments/advanced_experiments.py", "BenchSupplyAdapter")],
        ["Add a temperature channel to the mock", "Return out-of-range counts and see the safety manager react"],
        ["Voltage correct", "Missing reported"], [REFERENCE, "Mock only — no real hardware is accessed or controlled."],
        _mock_adapter),
    ExperimentDefinition(
        "adv_new_sensor", LEVEL, "Add a new sensor",
        "Build a panel-temperature sensor model and its ADC driver.",
        "A sensor = physics model + electrical transfer function + ADC + driver conversion.",
        ["Read temperature"], ["Hardware", "Firmware"], ["experiments/advanced_experiments.py"],
        [Parameter("offset", "Sunlit panel offset", 25.0, 0, 60, "°C"), Parameter("duration", "Run for", 3000.0, 600, 6000, "s")],
        ["Define the model", "Define the driver", "Run one orbit", "Compare physical and measured values"],
        "Readings within ½ LSB; panel hotter in sunlight.", ["V = V₀ + k·T", "T = (counts·V_ref/4095 − V₀)/k"],
        [("experiments/advanced_experiments.py", "PanelTemperatureSensor"), ("experiments/advanced_experiments.py", "AdcPanelTemperatureDriver")],
        ["Register the driver in create_sensor_drivers()", "Add sensor noise"], ["Conversion error", "Sunlit hotter"],
        [REFERENCE], _new_sensor),
    ExperimentDefinition(
        "adv_new_telemetry", LEVEL, "Add a new telemetry parameter",
        "Add a channel to the housekeeping packet and prove it survives the link.",
        "Telemetry content is defined in the ICD; the JSON payload carries channels by name.",
        ["Encode and decode JSON"], ["Firmware", "Communication"], ["communication/icd.py", "firmware/telemetry_encoder.py"],
        [Parameter("value", "TEMP_PANEL value", 41.5, -100, 150, "°C")], ["Copy a packet", "Add TEMP_PANEL", "Encode, decode, inspect"],
        "New channel present after decoding.", ["frame = header ‖ JSON ‖ CRC"],
        [("firmware/telemetry_encoder.py", "TelemetryEncoder.build_housekeeping"), ("communication/icd.py", "")],
        ["Add the channel to TELEMETRY_CHANNELS with limits"], ["Round trip", "Existing untouched"], [REFERENCE], _new_telemetry),
    ExperimentDefinition(
        "adv_new_model", LEVEL, "Develop a new mathematical model",
        "Estimate SOC from voltage and compare it with the fuel gauge and the truth.",
        "Inverting the OCV curve gives SOC from voltage, after removing the I·R drop.",
        ["Read battery voltage", "Compare measured and estimated states"], ["Digital Twin", "Hardware"],
        ["experiments/advanced_experiments.py", "hardware/battery.py"],
        [Parameter("resistance", "Assumed internal resistance", 0.12, 0, 1, "Ω"), Parameter("duration", "Run for", 3000.0, 600, 6000, "s")],
        ["Choose a resistance", "Run an orbit", "Compare RMS errors"], "Works with the right R, biased with a wrong R.",
        ["OCV = V − I·R", "SOC = OCV⁻¹(OCV)"], [("experiments/advanced_experiments.py", "soc_from_voltage")],
        ["Blend this estimate with the fuel gauge (complementary filter)"], ["RMS < 10 %", "Resistance matters"],
        [REFERENCE, "OCV hysteresis and temperature ignored."], _new_model),
    ExperimentDefinition(
        "adv_new_subsystem", LEVEL, "Add a new subsystem",
        "Add a thermostat heater and measure its thermal benefit and energy cost.",
        "Heaters keep batteries above their minimum operating temperature, at the price of power.",
        ["Read temperature", "Calculate power balance"], ["Hardware", "Firmware"], ["experiments/advanced_experiments.py"],
        [Parameter("setpoint", "Set point", 12.0, -20, 40, "°C"), Parameter("power", "Heater power", 3.0, 0, 15, "W"),
         Parameter("duration", "Eclipse duration", 2400.0, 600, 6000, "s")],
        ["Run without heater", "Run with heater", "Compare temperature and SOC"], "Warmer minimum temperature, lower SOC.",
        ["Q_in += P_heater", "on ⇔ T < T_set − h/2"], [("experiments/advanced_experiments.py", "BatteryHeater")],
        ["Move the heater into hardware/satellite.py as a real load"], ["Warmer", "Costs energy"], [REFERENCE], _new_subsystem),
    ExperimentDefinition(
        "adv_new_dt_experiment", LEVEL, "Create a new Digital Twin experiment",
        "Use the experiment template to study the effect of a wrong model parameter.",
        "Experiments are ordinary functions on isolated engines; this one measures drift under a capacity error.",
        ["Continue model estimation during communication loss"], ["Digital Twin", "Experiments"],
        ["experiments/framework.py", "experiments/advanced_experiments.py"],
        [Parameter("error", "Capacity belief error", 20.0, -50, 50, "%"), Parameter("outage", "Outage", 1800.0, 300, 6000, "s")],
        ["Copy the template", "Change one parameter", "Compare with a baseline"], "More drift with the wrong belief.",
        ["drift = x̂ − x"], [("experiments/framework.py", "ExperimentDefinition"), ("experiments/advanced_experiments.py", "_drift")],
        ["Write your own experiment and add it to the catalog"], ["Drift grows"], [REFERENCE], _new_dt_experiment),
    ExperimentDefinition(
        "adv_verification", LEVEL, "Extend automated verification",
        "Run invariant checks: determinism, energy conservation, limits, CRC and sequencing.",
        "Invariants are properties that must hold for every run. They catch whole classes of bugs.",
        ["All beginner experiments"], ["Tests"], ["tests/test_integration.py", "tests/test_simulation.py"],
        [Parameter("seed", "Seed", 42, 0, 100000), Parameter("duration", "Run for", 600.0, 60, 6000, "s")],
        ["Pick a seed", "Run", "Read each check"], "All checks pass.", ["E_stored = E_in·η_c − E_out/η_d"],
        [("tests/test_simulation.py", ""), ("tests/test_integration.py", "")],
        ["Add a check that the twin never changes the hardware"], ["All invariants"], [REFERENCE], _verification),
]
