"""Reference 3U CubeSat — the complete simulated physical satellite.

This class owns every physical component and advances their physics. It is the
**simulator ground truth**: the real state of the "spacecraft". Nothing else
should change this state except

* the physics itself (:meth:`SatelliteHardware.step`),
* hardware-level operations requested through the hardware interface
  (e.g. firmware driving a GPIO pin), and
* the fault-injection tool of the simulation (the "test engineer").

Architecture rule: hardware never imports firmware, communication, the Digital
Twin, ground software or the UI. Higher layers depend on hardware, never the
reverse.

A CubeSat is a standardised small satellite built from 10 × 10 × 10 cm units
("U"). A 3U CubeSat is 10 × 10 × 34 cm and typically has a mass of ~4 kg.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from hardware.battery import Battery
from hardware.eps import ElectricalPowerSystem, PowerBalance
from hardware.onboard_computer import GPIO_PAYLOAD_ENABLE, OnboardComputer
from hardware.payload import Payload, PayloadState
from hardware.sensors import Sensor, create_sensors
from hardware.solar_panel import SolarArray
from hardware.thermal import ThermalNode
from simulation.environment import EnvironmentState


@dataclass
class Transceiver:
    """UHF radio hardware. Its power is modelled; RF physics is not.

    The bytes it carries are handled by the communication layer, which models
    links, latency and errors at packet level.
    """

    band: str = "UHF 435–438 MHz (amateur-satellite band, illustrative)"
    average_power_w: float = 1.2  # receive continuously + duty-cycled transmit
    antenna_deployed: bool = True


@dataclass
class HardwareSnapshot:
    """Immutable copy of the physical state at one instant (ground truth)."""

    time_s: float
    in_sunlight: bool
    irradiance_w_m2: float
    solar_power_w: float
    consumed_power_w: float
    net_power_w: float
    battery_power_w: float
    shunted_power_w: float
    unmet_power_w: float
    battery_soc_percent: float
    battery_voltage_v: float
    battery_current_a: float
    battery_ocv_v: float
    temperature_c: float
    heat_in_w: float
    heat_out_w: float
    payload_state: str
    payload_powered: bool
    payload_power_w: float
    images_captured: int
    obc_uptime_s: float
    obc_reset_count: int
    undervoltage: bool
    energy_generated_wh: float
    energy_consumed_wh: float
    loads_w: dict[str, float] = field(default_factory=dict)


# Constant loads of the reference design (W).
OBC_LOAD = "OBC"
EPS_LOAD = "EPS board"
RADIO_LOAD = "Transceiver"
SENSOR_LOAD = "Sensors & ADC"
ADCS_LOAD = "ADCS (conceptual)"
PAYLOAD_LOAD = "Payload"
FAULT_LOAD = "Injected extra load"


class SatelliteHardware:
    """All physical components of the reference 3U CubeSat."""

    def __init__(self, seed: int = 42) -> None:
        self.battery = Battery()
        self.solar_array = SolarArray()
        self.eps = ElectricalPowerSystem()
        self.obc = OnboardComputer()
        self.payload = Payload()
        self.transceiver = Transceiver()
        self.thermal = ThermalNode()
        self.sensors: dict[str, Sensor] = create_sensors()
        self.sensor_rng = random.Random(seed)
        self.sensor_power_w = 0.35
        self.adcs_power_w = 0.5  # attitude control: power modelled, dynamics conceptual
        self.additional_load_w = 0.0  # set by fault injection
        self.time_s = 0.0
        self.environment: EnvironmentState | None = None
        self.last_balance: PowerBalance = self.eps.last_balance

    # ------------------------------------------------------------------ physics
    def loads(self) -> dict[str, float]:
        """Present electrical loads on the power bus (W)."""
        loads = {
            OBC_LOAD: self.obc.power_w,
            EPS_LOAD: self.eps.board_power_w,
            RADIO_LOAD: self.transceiver.average_power_w,
            SENSOR_LOAD: self.sensor_power_w,
            ADCS_LOAD: self.adcs_power_w,
            PAYLOAD_LOAD: self.payload.power_draw_w(),
        }
        if self.additional_load_w > 0:
            loads[FAULT_LOAD] = self.additional_load_w
        return loads

    @property
    def payload_powered(self) -> bool:
        """Payload load switch closed: GPIO enable high and no EPS protection trip."""
        return self.obc.read_gpio_output(GPIO_PAYLOAD_ENABLE) and not self.eps.undervoltage_latched

    def step(self, duration_s: float, environment: EnvironmentState) -> bool:
        """Advance all physics by ``duration_s``. Returns True if the OBC watchdog reset."""
        self.time_s = environment.time_s
        self.environment = environment
        generated = self.solar_array.generate(environment.irradiance_w_m2, environment.incidence_angle_deg)
        self.payload.step(self.payload_powered, duration_s)
        loads = self.loads()
        balance = self.eps.distribute(generated, loads, self.battery, duration_s)
        if self.eps.undervoltage_latched:
            # Hardware protection opens the payload switch immediately.
            self.payload.step(False, 0.0)
        self.last_balance = balance
        self.thermal.step(
            environment.irradiance_w_m2,
            balance.solar_exported_w,
            balance.consumed_w - balance.unmet_w,
            environment.sink_temperature_c,
            duration_s,
        )
        return self.obc.step(duration_s)

    # ----------------------------------------------------------- truth access
    def true_value(self, channel: str) -> float:
        """Physical quantity observed by a sensor channel (ground truth)."""
        if channel == "BATT_V":
            return self.battery.voltage_v
        if channel == "BATT_I":
            return self.battery.current_a
        if channel == "BATT_SOC":
            return self.battery.soc_percent
        if channel == "SOLAR_P":
            return self.solar_array.power_w
        if channel == "LOAD_P":
            return self.last_balance.consumed_w
        if channel in ("TEMP_BATT", "TEMP_OBC"):
            return self.thermal.temperature_c
        if channel == "SUN_SENSOR":
            env = self.environment
            return 0.0 if env is None else min(1.0, env.irradiance_w_m2 / 1361.0)
        raise KeyError(f"unknown sensor channel {channel!r}")

    def snapshot(self) -> HardwareSnapshot:
        """Copy the physical state for display, history and comparison."""
        env = self.environment
        balance = self.last_balance
        return HardwareSnapshot(
            time_s=self.time_s,
            in_sunlight=bool(env and env.in_sunlight),
            irradiance_w_m2=env.irradiance_w_m2 if env else 0.0,
            solar_power_w=self.solar_array.power_w,
            consumed_power_w=balance.consumed_w,
            net_power_w=balance.net_w,
            battery_power_w=balance.battery_w,
            shunted_power_w=balance.shunted_w,
            unmet_power_w=balance.unmet_w,
            battery_soc_percent=self.battery.soc_percent,
            battery_voltage_v=self.battery.voltage_v,
            battery_current_a=self.battery.current_a,
            battery_ocv_v=self.battery.ocv_v,
            temperature_c=self.thermal.temperature_c,
            heat_in_w=self.thermal.heat_in_w,
            heat_out_w=self.thermal.heat_out_w,
            payload_state=self.payload.state.name,
            payload_powered=self.payload_powered,
            payload_power_w=self.payload.power_draw_w(),
            images_captured=self.payload.images_captured,
            obc_uptime_s=self.obc.uptime_s,
            obc_reset_count=self.obc.reset_count,
            undervoltage=self.eps.undervoltage_latched,
            energy_generated_wh=self.eps.energy_generated_wh,
            energy_consumed_wh=self.eps.energy_consumed_wh,
            loads_w=self.loads(),
        )

    @property
    def payload_state(self) -> PayloadState:
        """Physical payload state."""
        return self.payload.state
