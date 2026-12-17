"""Component catalogue — engineering descriptions of every hardware component.

The Physical Hardware window shows this information when a student selects a
component. Live operating values are *not* stored here; they come from the
simulation. Each entry states honestly whether the component is physically
simulated or only represented visually.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ComponentInfo:
    """Engineering datasheet of one component, as shown in the inspector."""

    key: str
    name: str
    purpose: str
    principle: str
    inputs: str
    outputs: str
    electrical_interfaces: str
    data_interfaces: str
    typical_values: str
    python_file: str
    python_class: str
    model: str
    firmware_interface: str
    simulated: str
    live_channels: tuple[str, ...] = ()


COMPONENTS: dict[str, ComponentInfo] = {
    c.key: c
    for c in (
        ComponentInfo(
            "structure", "3U CubeSat structure",
            "Mechanical frame that holds every subsystem and survives launch loads.",
            "Aluminium rails and panels carry loads to the deployer rails; four rails slide in the launch deployer.",
            "Launch vibration and shock, thermal cycling.", "Stiffness, mounting points, thermal mass.",
            "Chassis ground reference.", "None.", "10 × 10 × 34 cm, ≈ 4 kg, 7075/6061 aluminium.",
            "hardware/thermal.py", "ThermalNode", "Contributes heat capacity C = m·c to the lumped thermal model.",
            "None.", "Thermal mass simulated; structural mechanics conceptual only."),
        ComponentInfo(
            "solar", "Solar array",
            "Primary power source: converts sunlight into electricity.",
            "Photovoltaic effect in triple-junction GaAs cells: P = G·A·η·cosθ·(1 − degradation).",
            "Solar irradiance G (W/m²), Sun incidence angle θ (°).", "Electrical power to the EPS (W).",
            "Array bus into the EPS input stage.", "Power measured by I²C power monitor @0x40.",
            "≈ 14.6 W at 1361 W/m², 30°, η 29.5 %, A 0.042 m²; 0 W in eclipse.",
            "hardware/solar_panel.py", "SolarArray", "solar_power_physics() or solar_power_rated()",
            "I2cPowerMonitorDriver (SOLAR_P)", "Physically simulated.", ("SOLAR_P",)),
        ComponentInfo(
            "battery", "Battery pack (2S Li-ion)",
            "Stores energy for eclipse and peak loads.",
            "Energy accounting: ΔE = P_net·Δt, ΔSOC = ΔE / capacity × 100; voltage from OCV curve plus I·R drop.",
            "Net charge/discharge power from the EPS (W).", "Terminal voltage (V), current (A), stored energy (Wh).",
            "Battery bus via protection circuit.",
            "Voltage on ADC ch0; current monitor @0x41; fuel gauge @0x36.",
            "30 Wh, 6.0–8.4 V, 0.12 Ω, charge ≤ 20 W, discharge ≤ 25 W, cut-off 3 % SOC.",
            "hardware/battery.py", "Battery", "update_soc(), open_circuit_voltage(), terminal_voltage()",
            "AdcVoltageDriver (BATT_V), I2cCurrentDriver (BATT_I), I2cFuelGaugeDriver (BATT_SOC)",
            "Physically simulated (energy model, not electrochemistry).", ("BATT_V", "BATT_I", "BATT_SOC")),
        ComponentInfo(
            "eps", "Electrical Power System (EPS) board",
            "Regulates and distributes power; protects the battery and loads.",
            "Power balance Net = Generated − Consumed; surplus charges the battery, excess is shunted; "
            "under-voltage protection opens the payload switch.",
            "Solar power, battery state, load demands.", "Regulated bus power, protection status.",
            "Solar input, battery port, switched load outputs.", "Load power monitor @0x44.",
            "Board consumption ≈ 0.25 W.", "hardware/eps.py", "ElectricalPowerSystem",
            "compute_power_balance(), ElectricalPowerSystem.distribute()", "I2cPowerMonitorDriver (LOAD_P)",
            "Physically simulated.", ("LOAD_P",)),
        ComponentInfo(
            "obc", "Onboard computer (OBC)",
            "Runs the embedded flight software: sensing, telemetry, commanding, protection.",
            "A microcontroller executes firmware from flash; a hardware watchdog resets it if it hangs.",
            "Sensor registers, received commands.", "Telemetry frames, GPIO outputs, actuator commands.",
            "3.3 V rail, ≈ 0.9 W.", "Master of ADC, I²C, SPI, GPIO and the radio UART.",
            "Cortex-M class MCU (illustrative), watchdog 12 s.", "hardware/onboard_computer.py",
            "OnboardComputer", "Watchdog countdown; GPIO latch states.",
            "EmbeddedController (firmware/embedded_controller.py)",
            "Power, GPIO and watchdog simulated; instruction-level MCU behaviour is not.", ("TEMP_OBC",)),
        ComponentInfo(
            "pcb", "Printed circuit boards (PC/104-style stack)",
            "Carry electronics and connect subsystems through a stacking connector.",
            "Copper traces route power and signals; boards stack on a common header.",
            "Power rails and signals.", "Interconnection.", "Stack connector power rails.",
            "Stack connector carries I²C, SPI, UART and GPIO lines.", "≈ 90 × 96 mm boards.",
            "hardware/satellite.py", "SatelliteHardware", "Wiring is implied by hardware/interfaces.py REGISTER_MAP.",
            "All drivers", "Represented visually; connectivity defined by the register map."),
        ComponentInfo(
            "temp_sensors", "Temperature sensors",
            "Measure internal temperature for thermal control and protection.",
            "Analog sensor: output 0.5 V + 10 mV/°C; digital sensor: internal ADC reporting 7.8125 m°C per count.",
            "Physical temperature of the lumped thermal node.", "ADC count / I²C register value.",
            "3.3 V supply, a few mW.", "ADC ch1 (battery) and I²C @0x48 (OBC board).",
            "Range −40…85 °C, noise 0.08–0.15 °C.", "hardware/sensors.py", "Sensor",
            "Sensor.measure(): truth + Gaussian noise + bias, with fault modes.",
            "AdcTemperatureDriver (TEMP_BATT), I2cTemperatureDriver (TEMP_OBC)",
            "Simulated. Both sensors observe the same single thermal node (redundancy).",
            ("TEMP_BATT", "TEMP_OBC")),
        ComponentInfo(
            "voltage_sensor", "Voltage sensor (battery)",
            "Measures battery terminal voltage.",
            "Resistor divider scales 0–9.9 V into the ADC's 0–3.3 V input range.",
            "Battery terminal voltage.", "12-bit ADC count.", "Divider across the battery terminals.",
            "ADC channel 0.", "Resolution ≈ 2.4 mV after scaling.", "hardware/interfaces.py",
            "SimulatedHardwareAdapter", "encode_engineering_value('BATT_V', …)", "AdcVoltageDriver",
            "Simulated at register level.", ("BATT_V",)),
        ComponentInfo(
            "current_sensor", "Current sensors (power monitors)",
            "Measure currents and powers on the solar input, battery and load bus.",
            "A small shunt resistor turns current into a voltage drop that a monitor IC digitises.",
            "Currents on the measured lines.", "16-bit register counts.", "Series shunt resistors.",
            "I²C @0x40 (solar), @0x41 (battery), @0x44 (loads).", "1 mA / 2 mW per count.",
            "hardware/interfaces.py", "SimulatedHardwareAdapter", "Register scaling constants",
            "I2cPowerMonitorDriver, I2cCurrentDriver", "Simulated at register level.",
            ("SOLAR_P", "BATT_I", "LOAD_P")),
        ComponentInfo(
            "attitude", "Attitude sensors (sun sensor, magnetometer, gyroscope)",
            "Determine the satellite's orientation.",
            "Photodiodes measure Sun direction; magnetometers measure Earth's field; MEMS gyros measure rates.",
            "Sunlight, magnetic field, angular rate.", "Illumination, field vector, rates.",
            "3.3 V, ≈ 0.35 W for all sensors.", "Sun sensor on ADC ch2; magnetometer/gyro on I²C (conceptual).",
            "Coarse sun sensor 0–1 illumination.", "hardware/sensors.py", "Sensor (SUN_SENSOR)",
            "Illumination = irradiance / 1361 W/m².", "AdcSunSensorDriver",
            "Coarse sun sensor simulated. Magnetometer, gyroscope and attitude dynamics are conceptual only.",
            ("SUN_SENSOR",)),
        ComponentInfo(
            "adcs", "Attitude control actuators (magnetorquers)",
            "Point and stabilise the satellite.",
            "Coils driven by PWM create magnetic dipoles that torque against Earth's field.",
            "PWM duty cycles.", "Torque.", "PWM-driven H-bridges.", "PWM (conceptual).",
            "≈ 0.5 W average (modelled as constant load).", "hardware/satellite.py", "SatelliteHardware",
            "Constant power load only.", "None (conceptual)", "Conceptual only — power draw is modelled."),
        ComponentInfo(
            "transceiver", "UHF communication transceiver",
            "Receives commands (uplink) and transmits telemetry (downlink).",
            "Modulates digital frames onto a radio carrier and demodulates received signals.",
            "Telemetry frames from the OBC, RF from ground.", "RF to ground, decoded command frames to the OBC.",
            "≈ 1.2 W average (RX + duty-cycled TX).", "UART to OBC (byte stream).",
            "UHF 435–438 MHz, 9.6 kbit/s class (illustrative).", "communication/link_channel.py",
            "SimulatedLink", "Packet-level link: latency, loss, corruption, duplication, reordering.",
            "EmbeddedController.transmit_packet / receive_command_frames",
            "Power simulated; RF propagation and modulation are not simulated."),
        ComponentInfo(
            "antenna", "Deployable antenna",
            "Radiates and receives the UHF signal.",
            "Tape-spring monopoles/dipoles deployed after orbit insertion by a burn-wire release.",
            "RF from transceiver.", "Radiated RF.", "Coax to transceiver; burn-wire GPIO (conceptual).",
            "None.", "Quarter-wave ≈ 17 cm at 437 MHz.", "hardware/satellite.py", "Transceiver",
            "antenna_deployed flag.", "None", "Represented visually only."),
        ComponentInfo(
            "payload", "Payload (multispectral imager)",
            "The mission instrument — the reason the satellite exists.",
            "Warms up after power-on, then captures images at a fixed interval while drawing active power.",
            "Switched power from the EPS (GPIO-controlled load switch).",
            "Images (data volume), status, heat dissipation.", "Load switch enabled by GPIO pin 5; power-good on pin 6.",
            "SPI chip-select 0: STATUS and IMAGE_COUNT registers.", "Active 5 W, warm-up 3 W for 20 s, image every 30 s.",
            "hardware/payload.py", "Payload", "State machine OFF → WARMING_UP → ACTIVE.",
            "GpioPayloadDriver, SpiPayloadDriver", "Physically simulated (behavioural model)."),
    )
}
