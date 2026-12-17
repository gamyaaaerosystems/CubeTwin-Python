"""Beginner experiments: the physical satellite and its measurements.

Each runner builds its own isolated :class:`SimulationEngine`, so nothing a
student does here disturbs the main workspaces.
"""

from __future__ import annotations

from typing import Any

from communication.icd import CommandCode
from communication.protocol import FrameError, decode_frame, encode_frame
from experiments.framework import (Check, ExperimentDefinition, ExperimentResult, Parameter, close, fmt,
                                   illumination_choice, isolated_engine, truth_series)
from hardware.battery import open_circuit_voltage

LEVEL = "Beginner"
ILLUMINATION = Parameter("illumination", "Illumination", "orbit", choices=("orbit", "sunlight", "eclipse"))


# --------------------------------------------------------------------------- runners
def _hardware_tour(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(illumination=illumination_choice(v["illumination"]))
    engine.run_for(v["duration"])
    s = engine.truth_history[-1]
    loads = ", ".join(f"{name} {watts:.2f} W" for name, watts in s.loads_w.items() if watts > 0.001)
    balance = s.solar_power_w - s.consumed_power_w
    stored = s.battery_power_w + s.shunted_power_w - s.unmet_power_w
    close(engine)
    return ExperimentResult(
        [("In sunlight", "yes" if s.in_sunlight else "no (eclipse)"), ("Solar array", fmt(s.solar_power_w, 2, "W")),
         ("Loads", loads), ("Total consumption", fmt(s.consumed_power_w, 2, "W")),
         ("Battery", f"{s.battery_soc_percent:.2f} % · {s.battery_voltage_v:.3f} V · {s.battery_current_a:+.3f} A"),
         ("Structure temperature", fmt(s.temperature_c, 2, "°C")), ("Payload", s.payload_state),
         ("OBC uptime", f"{s.obc_uptime_s:.0f} s")],
        "Generation minus consumption equals what goes into the battery (plus any shunted surplus).",
        f"Every watt is accounted for: {s.solar_power_w:.2f} W generated − {s.consumed_power_w:.2f} W consumed = "
        f"{balance:+.2f} W, which the EPS sends to the battery ({s.battery_power_w:+.2f} W) or shunts "
        f"({s.shunted_power_w:.2f} W).",
        [Check("Power balance closes", abs(balance - stored) < 0.05, f"{balance:+.3f} W vs {stored:+.3f} W"),
         Check("Solar power is zero in eclipse", s.in_sunlight or s.solar_power_w < 0.01, fmt(s.solar_power_w, 3, "W"))])


def _read_voltage(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(soc=v["soc"], illumination=illumination_choice("eclipse"))
    engine.run_for(30)
    m = engine.firmware.measurements["BATT_V"]
    s = engine.truth_at(m.sampled_at) or engine.truth_history[-1]
    ocv = open_circuit_voltage(s.battery_soc_percent)
    driver = engine.firmware.drivers["BATT_V"] if isinstance(engine.firmware.drivers, dict) else None
    text = driver.conversion_text(m.raw) if driver and m.raw is not None else f"raw {m.raw}"
    close(engine)
    error = (m.value or 0) - s.battery_voltage_v
    return ExperimentResult(
        [("ADC raw count", str(m.raw)), ("Conversion", text), ("Firmware measurement", fmt(m.value, 4, "V")),
         ("True terminal voltage", fmt(s.battery_voltage_v, 4, "V")), ("Open-circuit voltage", fmt(ocv, 4, "V")),
         ("Measurement error", f"{error * 1000:+.1f} mV"), ("Quality", m.quality.value)],
        f"About {open_circuit_voltage(v['soc']):.2f} V (the OCV at {v['soc']:g} %) minus a small I·R drop while "
        "discharging in eclipse.",
        "The firmware never sees 'volts' — it reads ADC counts and converts them with the divider ratio. The "
        "difference from the truth is sensor noise plus ADC quantisation (≈2.4 mV per count).",
        [Check("Measurement within 50 mV of truth", abs(error) < 0.05, f"{error * 1000:+.1f} mV"),
         Check("Terminal voltage below OCV while discharging", s.battery_voltage_v <= ocv + 1e-6,
               f"{s.battery_voltage_v:.3f} V ≤ {ocv:.3f} V")])


def _read_temperature(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(illumination=illumination_choice(v["illumination"]), timestep_s=2.0)
    engine.run_for(v["duration"])
    obc = engine.firmware.measurements["TEMP_OBC"]
    batt = engine.firmware.measurements["TEMP_BATT"]
    s = engine.truth_at(obc.sampled_at) or engine.truth_history[-1]
    first = engine.truth_history[0]
    series = {"Structure temperature (truth)": truth_series(engine, "temperature_c")}
    close(engine)
    return ExperimentResult(
        [("TEMP_OBC (I²C sensor)", f"{fmt(obc.value, 2, '°C')} · raw {obc.raw}"),
         ("TEMP_BATT (ADC thermistor)", f"{fmt(batt.value, 2, '°C')} · raw {batt.raw}"),
         ("True structure temperature", fmt(s.temperature_c, 2, "°C")),
         ("Change over the run", f"{s.temperature_c - first.temperature_c:+.2f} K"),
         ("Heat in / out", f"{s.heat_in_w:.2f} W / {s.heat_out_w:.2f} W")],
        "Warming in sunlight (heat in > heat out), cooling in eclipse. Both sensors read close to the truth.",
        "Two different sensors on two different buses measure the same physical quantity. Comparing them is a "
        "simple way for the twin to detect a faulty sensor.",
        [Check("Sensors within 2 °C of truth", obc.value is not None and abs(obc.value - s.temperature_c) < 2.0,
               f"OBC error {(obc.value or 0) - s.temperature_c:+.2f} K"),
         Check("Direction follows the heat balance",
               (s.temperature_c - first.temperature_c) * (s.heat_in_w - s.heat_out_w) >= -0.05 or v["illumination"] == "orbit",
               "temperature rises when heat in > heat out")], series, "°C")


def _sampling(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(10)
    result = engine.ground.write("sampling_period_s", v["period"], engine.time_s)
    engine.run_for(15)
    start_sent, start_t = engine.downlink.stats.sent, engine.time_s
    engine.run_for(v["duration"])
    sent = engine.downlink.stats.sent - start_sent
    expected = v["duration"] / v["period"]
    actual_period = engine.firmware.sampling_period_s
    close(engine)
    return ExperimentResult(
        [("WRITE result", "accepted" if result.ok else f"rejected: {result.error}"),
         ("Firmware sampling period", f"{actual_period:g} s"),
         ("Telemetry frames sent", f"{sent} in {v['duration']:g} s"), ("Expected", f"≈ {expected:.1f} frames")],
        f"≈ {expected:.0f} frames (duration ÷ period).",
        "Sampling more often gives fresher data but costs energy, link capacity and storage. The twin's freshness "
        "thresholds scale with the period the satellite reports.",
        [Check("Period applied on board", abs(actual_period - v["period"]) < 1e-6, f"{actual_period:g} s"),
         Check("Frame count matches the period", abs(sent - expected) <= 2, f"{sent} vs {expected:.1f}")])


def _telemetry(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(v["duration"])
    packets = [t.packet for t in engine.downlink.traces if t.kind == "TELEMETRY" and t.packet is not None]
    last = packets[-1]
    display = last.to_display_dict()
    sequences = [p.sequence for p in packets]
    times = [p.timestamp for p in packets]
    close(engine)
    body = display.get("payload", {})
    return ExperimentResult(
        [("Packets generated", str(len(packets))), ("Last sequence", str(last.sequence)),
         ("Last timestamp", f"{last.timestamp:.1f} s"),
         ("Channels", ", ".join(sorted(body.get("channels", {}).keys())) or "—"),
         ("Packet (JSON)", str(display)[:600])],
        "Every packet has a type, source, increasing sequence number, on-board timestamp and channel values.",
        "Telemetry is the satellite's diary: structured, timestamped and numbered so the ground can tell old from "
        "new and detect missing entries.",
        [Check("Sequence numbers strictly increase", all(b > a for a, b in zip(sequences, sequences[1:])), ""),
         Check("Timestamps never go backwards", all(b >= a for a, b in zip(times, times[1:])), "")])


def _json_codec(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(20)
    packet = engine.firmware.last_telemetry
    frame = encode_frame(packet)
    decoded = decode_frame(frame)
    flipped = bytearray(frame)
    position = min(len(frame) - 3, max(2, int(v["byte"])))
    flipped[position] ^= 0x01
    try:
        decode_frame(bytes(flipped))
        flip_result = "accepted — NOT detected"
        detected = False
    except FrameError as exc:
        flip_result = f"rejected: {exc}"
        detected = True
    close(engine)
    return ExperimentResult(
        [("Frame length", f"{len(frame)} bytes (20-byte header + JSON + CRC)"),
         ("JSON payload", frame[20:-2].decode("utf-8", "replace")[:400]),
         ("Round trip", "decoded packet equals the original" if decoded.to_display_dict() == packet.to_display_dict()
          else "MISMATCH"), (f"Flip one bit of byte {position}", flip_result)],
        "Decoding the encoded frame gives back exactly the same packet; any single flipped bit is rejected.",
        "JSON is readable for students; the binary header and CRC make the frame robust. Real missions use "
        "compact binary encodings (for example CCSDS space packets) — this teaching protocol is not CCSDS.",
        [Check("Lossless round trip", decoded.to_display_dict() == packet.to_display_dict(), ""),
         Check("Bit flip detected by the CRC", detected, flip_result)])


def _power_balance(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(illumination=illumination_choice(v["illumination"]))
    engine.faults.set_additional_load(v["extra"])
    engine.run_for(60)
    s = engine.truth_history[-1]
    net = s.solar_power_w - s.consumed_power_w
    close(engine)
    return ExperimentResult(
        [("Generated", fmt(s.solar_power_w, 3, "W")), ("Consumed", fmt(s.consumed_power_w, 3, "W")),
         ("Net", f"{net:+.3f} W"), ("Battery power", f"{s.battery_power_w:+.3f} W"),
         ("Shunted surplus", fmt(s.shunted_power_w, 3, "W")), ("Unmet demand", fmt(s.unmet_power_w, 3, "W"))],
        "P_net = P_solar − P_load. Positive charges the battery, negative discharges it.",
        "This is the most important equation of a small satellite: in eclipse every watt comes from the battery.",
        [Check("P_solar − P_load = P_batt + P_shunt − P_unmet",
               abs(net - (s.battery_power_w + s.shunted_power_w - s.unmet_power_w)) < 0.05, ""),
         Check("Extra load appears in consumption", s.consumed_power_w >= v["extra"], "")])


def _soc(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(soc=v["soc"], illumination=illumination_choice(v["illumination"]))
    battery = engine.hardware.battery
    capacity = battery.capacity_wh
    start = engine.truth_history[-1]
    engine.run_for(v["duration"])
    end = engine.truth_history[-1]
    charged = end.energy_generated_wh - start.energy_generated_wh
    stored_in = battery.energy_charged_wh
    stored_out = battery.energy_discharged_wh
    hand = v["soc"] + (stored_in * battery.charge_efficiency - stored_out / battery.discharge_efficiency) / capacity * 100
    hand = max(battery.min_soc_percent, min(battery.max_soc_percent, hand))
    series = {"State of charge": truth_series(engine, "battery_soc_percent")}
    close(engine)
    return ExperimentResult(
        [("Initial SOC", f"{v['soc']:g} %"), ("Final SOC", f"{end.battery_soc_percent:.3f} %"),
         ("Energy into battery", f"{stored_in:.3f} Wh"), ("Energy out of battery", f"{stored_out:.3f} Wh"),
         ("Energy generated", f"{charged:.3f} Wh"), ("Hand calculation", f"{hand:.3f} %")],
        "SOC_new = SOC_old + (E_in·η_c − E_out/η_d) ÷ capacity × 100, clamped to the limits.",
        f"The battery is an energy bucket of {capacity:g} Wh. SOC is simply how full it is.",
        [Check("Simulation matches the energy bookkeeping", abs(end.battery_soc_percent - hand) < 0.5,
               f"{end.battery_soc_percent:.3f} % vs {hand:.3f} %"),
         Check("SOC stays within limits", battery.min_soc_percent <= end.battery_soc_percent <= battery.max_soc_percent, "")],
        series, "%")


def _payload(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(soc=v["soc"])
    engine.run_for(20)
    before = engine.truth_history[-1].consumed_power_w
    record = engine.ground.control(CommandCode.PAYLOAD_ON, {}, engine.time_s)
    states = []
    for _ in range(int(v["duration"])):
        engine.step()
        state = engine.truth_history[-1].payload_state
        if not states or states[-1][1] != state:
            states.append((engine.time_s, state))
    after = engine.truth_history[-1]
    allowed = v["soc"] >= 40
    close(engine)
    return ExperimentResult(
        [("Command outcome", f"{record.state} · {record.outcome or '—'} · {record.reason or ''}"),
         ("Payload states", " → ".join(f"{s} (t={t:.0f} s)" for t, s in states)),
         ("Consumption before / after", f"{before:.2f} W → {after.consumed_power_w:.2f} W"),
         ("Images captured", str(after.images_captured))],
        "Above 40 % SOC: OFF → WARMING_UP → ACTIVE and consumption rises by several watts. Below: rejected.",
        "A payload is the reason the satellite exists, but it is also the biggest load. The firmware protects the "
        "battery by refusing to switch it on when energy is low.",
        [Check("Firmware decision matches the 40 % rule", (after.payload_powered == allowed), f"powered={after.payload_powered}"),
         Check("Consumption rises when active", (after.consumed_power_w > before + 1.0) == allowed, "")])


def _sun_eclipse(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(timestep_s=5.0)
    engine.run_for(v["duration"])
    history = list(engine.truth_history)
    eclipse = [s.time_s for s in history if not s.in_sunlight]
    start, end = (eclipse[0], eclipse[-1]) if eclipse else (None, None)
    series = {"Solar power (W)": truth_series(engine, "solar_power_w"),
              "State of charge (%)": truth_series(engine, "battery_soc_percent")}
    eclipse_soc = [s.battery_soc_percent for s in history if not s.in_sunlight]
    close(engine)
    return ExperimentResult(
        [("Eclipse", f"{start:.0f} s → {end:.0f} s ({end - start + 5:.0f} s)" if eclipse else "none in this window"),
         ("SOC change in eclipse", f"{eclipse_soc[-1] - eclipse_soc[0]:+.2f} %" if eclipse_soc else "—"),
         ("Max solar power", f"{max(s.solar_power_w for s in history):.2f} W")],
        "A 94-minute orbit with a 35-minute eclipse: solar power drops to zero and SOC falls until sunlight returns.",
        "Eclipse sizing drives the whole power design: the battery must survive the longest eclipse with margin.",
        [Check("No solar power in eclipse", all(s.solar_power_w < 0.01 for s in history if not s.in_sunlight), ""),
         Check("Eclipse length ≈ 2100 s", bool(eclipse) and abs((end - start + 5) - 2100) <= 15,
               f"{(end - start + 5) if eclipse else 0:.0f} s"),
         Check("SOC falls during eclipse", bool(eclipse_soc) and eclipse_soc[-1] < eclipse_soc[0], "")],
        series, "")


# --------------------------------------------------------------------------- definitions
LIMIT_SIM = "Simplified educational models — not a validated spacecraft simulator."

EXPERIMENTS = [
    ExperimentDefinition(
        "hw_tour", LEVEL, "Understand satellite hardware",
        "Identify every subsystem of a 3U CubeSat and see how much power each one uses.",
        "A CubeSat is a set of subsystems sharing one power bus: solar array and battery (EPS), on-board computer, "
        "radio, attitude sensors and a payload. Engineers describe it by its measurable state.",
        ["None — start here"], ["Hardware"], ["hardware/satellite.py", "hardware/eps.py"],
        [ILLUMINATION, Parameter("duration", "Run for", 60, 10, 3600, "s")],
        ["Choose illumination", "Run", "Read the list of loads", "Check that generation − consumption = battery power"],
        "A consistent power balance and a list of loads (OBC, transceiver, sensors, ADCS …).",
        ["P_net = P_solar − Σ P_load"], [("hardware/satellite.py", "SatelliteHardware.step"), ("hardware/eps.py", "")],
        ["Switch to eclipse and compare", "Add a load in hardware/satellite.py and see it here"],
        ["Power balance closes", "No solar power in eclipse"], [LIMIT_SIM, "No mechanical, radiation or attitude dynamics."],
        _hardware_tour),
    ExperimentDefinition(
        "read_voltage", LEVEL, "Read battery voltage",
        "Follow one measurement from the physical battery through the ADC and driver to an engineering value.",
        "The battery voltage is divided down to the ADC range, digitised to 12-bit counts and converted back by the "
        "firmware driver. Under load the terminal voltage is the open-circuit voltage minus I·R.",
        ["Understand satellite hardware"], ["Hardware", "Firmware"],
        ["hardware/battery.py", "hardware/sensors.py", "firmware/device_drivers.py"],
        [Parameter("soc", "Battery SOC", 70.0, 5, 100, "%")],
        ["Pick a SOC", "Run 30 s in eclipse", "Compare raw counts, converted value and truth"],
        "A measurement within a few millivolts of the true terminal voltage.",
        ["V = counts / 4095 × 3.3 V × 3", "V_terminal = V_ocv − I·R"],
        [("firmware/device_drivers.py", "AdcVoltageDriver.convert"), ("hardware/battery.py", "open_circuit_voltage")],
        ["Change the divider ratio in the driver and watch the error", "Try SOC 10 % and 100 %"],
        ["Measurement within 50 mV", "Terminal voltage ≤ OCV while discharging"],
        [LIMIT_SIM, "No temperature dependence of the OCV curve."], _read_voltage),
    ExperimentDefinition(
        "read_temperature", LEVEL, "Read temperature",
        "Compare two temperature sensors with the true temperature in sunlight and eclipse.",
        "A satellite exchanges heat only by radiation. Its temperature changes slowly because of its heat capacity.",
        ["Read battery voltage"], ["Hardware", "Firmware"], ["hardware/thermal.py", "firmware/device_drivers.py"],
        [ILLUMINATION, Parameter("duration", "Run for", 1200.0, 60, 6000, "s")],
        ["Choose sunlight or eclipse", "Run", "Compare TEMP_OBC and TEMP_BATT with the truth"],
        "Both sensors within about 1 °C of truth; warming in sunlight, cooling in eclipse.",
        ["C·dT/dt = Q_in − ε·σ·A·(T⁴ − T_sink⁴)"], [("hardware/thermal.py", "lumped_temperature_step")],
        ["Change the heat capacity in hardware/thermal.py", "Inject a BIAS fault on TEMP_OBC in the main workspace"],
        ["Sensors within 2 °C", "Direction follows heat balance"], [LIMIT_SIM, "Single thermal node."], _read_temperature),
    ExperimentDefinition(
        "sampling", LEVEL, "Understand sensor sampling",
        "See how the sampling period controls how often telemetry is produced.",
        "Firmware samples sensors on a schedule. The period trades freshness against energy, bandwidth and storage.",
        ["Read battery voltage"], ["Firmware", "Software"], ["firmware/embedded_controller.py", "software/ground_station.py"],
        [Parameter("period", "Sampling period", 5, 1, 60, "s"), Parameter("duration", "Observe for", 120.0, 30, 1200, "s")],
        ["Set a period", "Run: the ground WRITEs the period, the firmware applies it", "Count telemetry frames"],
        "Frames ≈ duration ÷ period.", ["N ≈ T / Δt_sample"],
        [("software/ground_station.py", "GroundStation.write"), ("firmware/embedded_controller.py", "EmbeddedController.tick")],
        ["Try 1 s and 60 s", "Watch freshness thresholds change in the twin window"],
        ["Period applied on board", "Frame count matches"], [LIMIT_SIM, "No link capacity limit is modelled."], _sampling),
    ExperimentDefinition(
        "telemetry", LEVEL, "Generate telemetry",
        "Inspect the structure of a housekeeping telemetry packet.",
        "Telemetry packets carry a type, source, sequence number, on-board timestamp and channel values with quality.",
        ["Understand sensor sampling"], ["Firmware", "Communication"],
        ["firmware/telemetry_encoder.py", "communication/protocol.py"],
        [Parameter("duration", "Run for", 30.0, 10, 600, "s")],
        ["Run", "Read the latest packet", "Check sequence and timestamps"],
        "Increasing sequence numbers and non-decreasing timestamps.", ["seq(n+1) = seq(n) + 1"],
        [("firmware/telemetry_encoder.py", "TelemetryEncoder.build_housekeeping")],
        ["Add a channel to the housekeeping body", "Change the timestamp to UTC"],
        ["Sequence increases", "Timestamps monotonic"], [LIMIT_SIM], _telemetry),
    ExperimentDefinition(
        "json_codec", LEVEL, "Encode and decode JSON",
        "Encode a packet into a frame, decode it again, then flip a bit and watch the CRC reject it.",
        "Frames have a fixed binary header, a JSON payload and a CRC-16 checksum. The receiver recomputes the CRC.",
        ["Generate telemetry"], ["Communication"], ["communication/protocol.py"],
        [Parameter("byte", "Byte to corrupt", 30, 2, 400)],
        ["Run", "Read the frame layout", "See which check rejects the corrupted copy"],
        "Lossless round trip; corruption detected.", ["CRC-16/CCITT-FALSE, poly 0x1021, init 0xFFFF"],
        [("communication/protocol.py", "encode_frame"), ("communication/protocol.py", "decode_frame")],
        ["Corrupt a header byte instead of the payload", "Flip two bits — is it still detected?"],
        ["Round trip", "Corruption detected"], ["Teaching protocol — not CCSDS."], _json_codec),
    ExperimentDefinition(
        "power_balance", LEVEL, "Calculate power balance",
        "Calculate net power and see where it goes.",
        "The EPS routes generated power to loads first; the rest charges the battery or is shunted when full.",
        ["Understand satellite hardware"], ["Hardware"], ["hardware/eps.py"],
        [ILLUMINATION, Parameter("extra", "Extra load", 0.0, 0, 20, "W")],
        ["Choose illumination and extra load", "Run 60 s", "Check the balance"],
        "P_net = P_solar − P_load and it closes exactly.", ["P_net = P_solar − P_load", "P_batt = P_net − P_shunt + P_unmet"],
        [("hardware/eps.py", "")], ["Add 15 W in eclipse — what happens to unmet demand?"],
        ["Balance closes", "Extra load visible"], [LIMIT_SIM, "Ideal converters (no conversion losses)."], _power_balance),
    ExperimentDefinition(
        "soc", LEVEL, "Calculate battery SOC",
        "Predict the final state of charge by energy bookkeeping and compare with the simulation.",
        "SOC changes by the energy flowing in or out divided by capacity, with charge/discharge efficiency.",
        ["Calculate power balance"], ["Hardware"], ["hardware/battery.py"],
        [Parameter("soc", "Initial SOC", 60.0, 0, 100, "%"), ILLUMINATION, Parameter("duration", "Duration", 1800.0, 60, 7200, "s")],
        ["Set initial SOC and illumination", "Run", "Compare with the hand calculation"],
        "Simulation and hand calculation agree to within 0.5 %.", ["ΔSOC = (E_in·η_c − E_out/η_d) / C × 100"],
        [("hardware/battery.py", "update_soc")], ["Start at 99 % in sunlight — watch the upper limit"],
        ["Bookkeeping matches", "Limits respected"], [LIMIT_SIM, "No capacity fade, no temperature effects."], _soc),
    ExperimentDefinition(
        "payload", LEVEL, "Activate a simulated payload",
        "Switch the payload on with a real command and watch its state machine and power.",
        "The payload has OFF → WARMING_UP → ACTIVE states. Firmware only enables it when the battery has margin.",
        ["Calculate battery SOC"], ["Hardware", "Firmware", "Software"], ["hardware/payload.py", "firmware/safety_manager.py"],
        [Parameter("soc", "Battery SOC", 70.0, 0, 100, "%"), Parameter("duration", "Observe for", 90, 20, 600, "s")],
        ["Set the SOC", "Send PAYLOAD_ON", "Observe the state changes and consumption"],
        "Above 40 %: active, consuming several watts. Below 40 %: rejected by the firmware.",
        ["P_load = P_base + P_payload"], [("hardware/payload.py", ""), ("firmware/safety_manager.py", "SafetyManager.check_command")],
        ["Try SOC 39 % and 41 %", "Change payload_min_soc_percent in SafetyLimits"],
        ["Decision matches rule", "Consumption rises"], [LIMIT_SIM, "Images are counted, not generated."], _payload),
    ExperimentDefinition(
        "sun_eclipse", LEVEL, "Observe sunlight and eclipse",
        "Follow a full orbit and see how eclipse drives battery discharge.",
        "In low Earth orbit a satellite spends about a third of each orbit in Earth's shadow.",
        ["Calculate battery SOC"], ["Hardware", "Simulation"], ["simulation/environment.py"],
        [Parameter("duration", "Duration", 5640.0, 600, 12000, "s")],
        ["Run one orbit (5640 s)", "Find the eclipse", "Watch SOC fall and recover"],
        "≈ 2100 s eclipse with zero solar power and falling SOC.", ["Sunlit fraction = 1 − T_eclipse / T_orbit"],
        [("simulation/environment.py", "Environment.update")],
        ["Change the eclipse duration in OrbitParameters"], ["No power in eclipse", "Eclipse length", "SOC falls"],
        [LIMIT_SIM, "Fixed eclipse schedule (no beta angle)."], _sun_eclipse),
]
