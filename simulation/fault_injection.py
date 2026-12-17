"""Fault injection — the "test engineer" who deliberately breaks things.

Verification needs faults. This module changes the *simulated world* — never
the Digital Twin or the ground software — so students can watch how every layer
reacts:

Hardware faults
    sensor failure modes (bias, noise, stuck, invalid, missing), extra electrical
    load (e.g. a short or a stuck-on heater), solar-array degradation, firmware
    hang (to exercise the watchdog).

Communication faults
    disconnect/reconnect, latency, packet loss, corruption, duplication and
    out-of-order delivery, applied to both link directions.

Every change is published on the event bus so it appears in the timeline.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hardware.sensors import SensorFault
from simulation.event_bus import EventStatus, Layer

if TYPE_CHECKING:
    from simulation.engine import SimulationEngine

MODULE = "simulation/fault_injection.py"


class FaultInjector:
    """Applies and clears faults on the engine's simulated components."""

    def __init__(self, engine: "SimulationEngine") -> None:
        self.engine = engine

    def _event(self, summary: str, function: str, layer: Layer = Layer.SIMULATION, status: EventStatus = EventStatus.WARNING) -> None:
        self.engine.bus.publish(layer, MODULE, f"FaultInjector.{function}", "FAULT_INJECTED", summary, status)

    # ---------------------------------------------------------------- sensors
    def set_sensor_fault(self, channel: str, fault: SensorFault, bias: float = 0.0) -> None:
        sensor = self.engine.hardware.sensors[channel]
        sensor.fault = fault
        sensor.fault_bias = bias
        if fault is SensorFault.NONE:
            self._event(f"{channel} sensor restored to nominal", "set_sensor_fault", status=EventStatus.OK)
        else:
            extra = f" ({bias:+g} {sensor.spec.unit})" if fault is SensorFault.BIAS else ""
            self._event(f"{channel} sensor fault: {fault.value}{extra}", "set_sensor_fault")

    def set_noise_scale(self, scale: float) -> None:
        scale = max(0.0, float(scale))
        for sensor in self.engine.hardware.sensors.values():
            sensor.noise_scale = scale
        self._event(f"Sensor noise scaled ×{scale:g}", "set_noise_scale", status=EventStatus.INFO)

    # ------------------------------------------------------------- electrical
    def set_additional_load(self, watts: float) -> None:
        self.engine.hardware.additional_load_w = max(0.0, float(watts))
        status = EventStatus.WARNING if watts > 0 else EventStatus.OK
        self._event(f"Additional electrical load {watts:.2f} W", "set_additional_load", Layer.HARDWARE, status)

    def set_solar_degradation(self, fraction: float) -> None:
        self.engine.hardware.solar_array.degradation_fraction = min(1.0, max(0.0, float(fraction)))
        self._event(f"Solar array degradation {fraction:.0%}", "set_solar_degradation", Layer.HARDWARE,
                    EventStatus.WARNING if fraction > 0 else EventStatus.OK)

    def hang_firmware(self) -> None:
        self.engine.firmware.hung = True
        self._event("Firmware main loop hang injected (watchdog should reset the OBC)", "hang_firmware", Layer.FIRMWARE,
                    EventStatus.ERROR)

    # ---------------------------------------------------------- communication
    def _both_links(self):
        return (self.engine.downlink.faults, self.engine.uplink.faults)

    def set_link_connected(self, connected: bool) -> None:
        for faults in self._both_links():
            faults.connected = bool(connected)
        self._event("Radio link reconnected" if connected else "Radio link disconnected (no contact)",
                    "set_link_connected", Layer.DOWNLINK, EventStatus.OK if connected else EventStatus.ERROR)

    def set_link_parameter(self, name: str, value: float) -> None:
        """Set ``latency_s``, ``loss_probability``, ``corruption_probability``,
        ``duplicate_probability`` or ``reorder_probability`` on both links."""
        allowed = {"latency_s", "loss_probability", "corruption_probability", "duplicate_probability", "reorder_probability"}
        if name not in allowed:
            raise ValueError(f"unknown link parameter {name!r}")
        value = max(0.0, float(value))
        if name.endswith("probability"):
            value = min(1.0, value)
        for faults in self._both_links():
            setattr(faults, name, value)
        self._event(f"Link {name.replace('_', ' ')} = {value:g}", "set_link_parameter", Layer.DOWNLINK, EventStatus.INFO)

    # ------------------------------------------------------------------ all
    def clear_all(self) -> None:
        hw = self.engine.hardware
        for sensor in hw.sensors.values():
            sensor.fault = SensorFault.NONE
            sensor.fault_bias = 0.0
            sensor.noise_scale = 1.0
        hw.additional_load_w = 0.0
        hw.solar_array.degradation_fraction = 0.0
        self.engine.firmware.hung = False
        for faults in self._both_links():
            faults.connected = True
            faults.loss_probability = faults.corruption_probability = 0.0
            faults.duplicate_probability = faults.reorder_probability = 0.0
        self._event("All injected faults cleared", "clear_all", status=EventStatus.OK)

    def active_faults(self) -> list[str]:
        """Human-readable list of active faults."""
        hw = self.engine.hardware
        items = [f"{c}: {s.fault.value}" for c, s in hw.sensors.items() if s.fault is not SensorFault.NONE]
        scale = next(iter(hw.sensors.values())).noise_scale
        if scale != 1.0:
            items.append(f"sensor noise ×{scale:g}")
        if hw.additional_load_w > 0:
            items.append(f"extra load {hw.additional_load_w:.1f} W")
        if hw.solar_array.degradation_fraction > 0:
            items.append(f"solar degradation {hw.solar_array.degradation_fraction:.0%}")
        if self.engine.firmware.hung:
            items.append("firmware hung")
        items += [f"link: {d}" for d in self.engine.downlink.faults.describe()]
        return items
