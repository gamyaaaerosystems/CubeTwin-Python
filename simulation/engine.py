"""Simulation engine — one deterministic session shared by every workspace.

The engine builds the whole system once and advances it in a fixed order every
step. Every UI window references the *same* engine, so all windows always show
the same simulated satellite.

Update sequence of :meth:`SimulationEngine.step`
-----------------------------------------------
1.  Update environment (sunlight / eclipse, sink temperature).
2.  Advance simulated hardware physics (power, battery, thermal, payload, watchdog).
3.  Sample firmware sensors when scheduled.
4.  Generate and transmit telemetry (downlink).
5.  Process communication events: deliver uplinked commands to firmware
    (validate → execute → ACK), deliver downlinked frames to the ground segment.
6.  Synchronise Digital Twin observations (Digital Twin architecture only).
7.  Advance the Digital Twin models (estimate, predictions, anomalies).
8.  Process application state (ground software, command timeouts).
9.  Publish engineering events / notify listeners.
10. The UI refreshes on its own timer — simulated time never depends on it.

Architecture switching changes the *actual routing*:

* TRADITIONAL — downlink packets go to :class:`GroundStation`; commands go
  straight to the uplink. The twin is idle and receives nothing.
* DIGITAL_TWIN — downlink packets go to :class:`SatelliteTwin`; the ground
  station reads through the twin and submits command requests to it.
"""

from __future__ import annotations

import copy
import random
from collections import OrderedDict, deque
from enum import Enum
from typing import Any, Callable, Optional

from communication.downlink import DownlinkChannel, GroundSegmentReceiver
from communication.icd import CommandCode
from communication.link_channel import LinkFaults, ReceivedFrame
from communication.protocol import NodeId, encode_frame
from communication.transport import create_transport
from communication.uplink import UplinkChannel, build_command_packet
from config import SimulationSettings
from digital_twin.satellite_twin import SatelliteTwin
from firmware.bench import FirmwareBench
from firmware.embedded_controller import EmbeddedController
from hardware.interfaces import SimulatedHardwareAdapter
from hardware.satellite import HardwareSnapshot, SatelliteHardware
from simulation.environment import Environment
from simulation.event_bus import EventBus, EventStatus, Layer
from simulation.fault_injection import FaultInjector
from simulation.simulation_clock import SimulationClock
from software.ground_station import DIGITAL_TWIN, TRADITIONAL, GroundStation

MODULE = "simulation/engine.py"


class ArchitectureMode(Enum):
    """The two architectures the learning lab can run."""

    TRADITIONAL = "Traditional Architecture"
    DIGITAL_TWIN = "Digital Twin Architecture"


class RunState(Enum):
    RUNNING = "Running"
    PAUSED = "Paused"


StepListener = Callable[["SimulationEngine"], None]


class SimulationEngine:
    """Owns and advances the complete simulated satellite system."""

    def __init__(self, settings: Optional[SimulationSettings] = None,
                 architecture: ArchitectureMode = ArchitectureMode.DIGITAL_TWIN) -> None:
        self.settings = settings or SimulationSettings()
        self.architecture = architecture
        self.run_state = RunState.PAUSED
        self.listeners: list[StepListener] = []
        self.bus = EventBus(self.settings.event_history)
        self._accumulator = 0.0
        self.lagging = False
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self, downlink_faults: Optional[LinkFaults] = None, uplink_faults: Optional[LinkFaults] = None) -> None:
        s = self.settings
        self.clock = SimulationClock(s.timestep_s)
        self.bus.clear()
        self.bus.set_clock(self.clock.now)
        self.environment = Environment()
        self.hardware = SatelliteHardware(seed=s.seed)
        self.adapter = SimulatedHardwareAdapter(self.hardware)
        self.downlink = DownlinkChannel(downlink_faults or LinkFaults(), random.Random(s.seed + 101),
                                        create_transport(s.transport), self.bus)
        self.uplink = UplinkChannel(uplink_faults or LinkFaults(), random.Random(s.seed + 202),
                                    create_transport(s.transport), self.bus)
        self.ground_receiver = GroundSegmentReceiver(self.bus)
        self.firmware = EmbeddedController(self.adapter, transmit=self._transmit_downlink, bus=self.bus)
        self.twin = SatelliteTwin(uplink_sender=self._send_command_via_twin, bus=self.bus,
                                  history_length=s.history_length)
        self.ground = GroundStation(self.bus, history_length=s.history_length)
        self.ground.architecture = lambda: TRADITIONAL if self.architecture is ArchitectureMode.TRADITIONAL else DIGITAL_TWIN
        self.ground.direct_route = self._direct_route
        self.ground.link_available = lambda: self.downlink.faults.connected
        self.ground.attach_twin(self.twin)
        self.faults = FaultInjector(self)
        self.truth_history: deque[HardwareSnapshot] = deque(maxlen=s.history_length)
        self._truth_by_time: "OrderedDict[float, HardwareSnapshot]" = OrderedDict()
        self._uplink_sequence = 0
        self._prev = {"sunlit": None, "payload": None, "undervoltage": False}
        self.twin.in_data_path = self.architecture is ArchitectureMode.DIGITAL_TWIN
        self.bus.publish(Layer.SIMULATION, MODULE, "SimulationEngine._build", "SESSION_CREATED",
                         f"Simulation session created (seed {s.seed}, Δt {s.timestep_s:g} s, {self.architecture.value})",
                         EventStatus.OK)
        self.environment_state = self.environment.update(0.0)
        self.hardware.step(0.0, self.environment_state)
        self.firmware.boot(0.0, "power-on")
        if s.auto_connect:
            self.ground.connect(0.0)
        self._record_truth()

    def reset(self) -> None:
        """Rebuild the whole session from scratch (same seed, same settings)."""
        self.close()
        self.run_state = RunState.PAUSED
        self._accumulator = 0.0
        self._build()

    def close(self) -> None:
        """Release transport resources (sockets)."""
        for link in (getattr(self, "downlink", None), getattr(self, "uplink", None)):
            if link is not None:
                link.close()

    # ----------------------------------------------------------- run control
    def start(self) -> None:
        self.run_state = RunState.RUNNING
        self.bus.publish(Layer.SIMULATION, MODULE, "SimulationEngine.start", "RUN", "Simulation started", EventStatus.OK)

    def pause(self) -> None:
        if self.run_state is RunState.RUNNING:
            self.run_state = RunState.PAUSED
            self.bus.publish(Layer.SIMULATION, MODULE, "SimulationEngine.pause", "PAUSE", "Simulation paused")

    @property
    def running(self) -> bool:
        return self.run_state is RunState.RUNNING

    def set_speed(self, speed: float) -> None:
        self.settings.speed = max(0.05, float(speed))

    def set_timestep(self, timestep_s: float) -> None:
        self.settings.timestep_s = self.clock.timestep_s = min(10.0, max(0.1, float(timestep_s)))

    @property
    def time_s(self) -> float:
        return self.clock.time_s

    # ------------------------------------------------------------- the step
    def step(self) -> float:
        """Advance the whole system by one timestep (see module docstring)."""
        dt = self.clock.timestep_s
        now = self.clock.advance()
        # 1. Environment
        env = self.environment.update(now)
        self.environment_state = env
        if env.in_sunlight != self._prev["sunlit"]:
            if self._prev["sunlit"] is not None:
                self.bus.publish(Layer.HARDWARE, "simulation/environment.py", "Environment.update", "ILLUMINATION",
                                 "Satellite entered sunlight — solar generation rises" if env.in_sunlight
                                 else "Satellite entered eclipse — solar generation falls to zero",
                                 EventStatus.INFO)
            self._prev["sunlit"] = env.in_sunlight
        # 2. Hardware physics
        watchdog_reset = self.hardware.step(dt, env)
        self._hardware_events()
        if watchdog_reset:
            self.firmware.handle_watchdog_reset(now)
        # 3 + 4. Firmware sampling, telemetry generation and transmission
        self.firmware.tick(now)
        # 5. Communication: uplink to firmware, then downlink to ground segment
        commands = self.uplink.deliver_due(now)
        if commands:
            self.firmware.receive_command_frames(commands, now)
        received = [self.ground_receiver.receive(frame, trace, now) for frame, trace in self.downlink.deliver_due(now)]
        # 6 + 7. Digital Twin (only when it is in the data path)
        if self.architecture is ArchitectureMode.DIGITAL_TWIN:
            for item in received:
                self.twin.ingest(item, now)
            self.twin.advance(now, dt)
        else:
            for item in received:
                self.ground.on_packet(item, now)
        # 8. Application software
        self.ground.update(now)
        # 9. Publish / notify
        self._record_truth()
        for listener in list(self.listeners):
            listener(self)
        return now

    def advance(self, real_elapsed_s: float) -> int:
        """Run as many steps as the speed setting asks for (bounded per call)."""
        if not self.running:
            return 0
        self._accumulator += max(0.0, real_elapsed_s) * self.settings.speed
        steps = 0
        dt = self.clock.timestep_s
        while self._accumulator >= dt and steps < self.settings.max_steps_per_frame:
            self.step()
            self._accumulator -= dt
            steps += 1
        self.lagging = self._accumulator >= dt
        if self.lagging:
            self._accumulator = 0.0  # drop the backlog instead of freezing the UI
        return steps

    def run_for(self, seconds: float) -> None:
        """Advance ``seconds`` of simulated time immediately (tests, experiments)."""
        target = self.clock.time_s + seconds
        while self.clock.time_s + 1e-9 < target:
            self.step()

    # --------------------------------------------------------- architecture
    def set_architecture(self, mode: ArchitectureMode) -> None:
        """Change the real data routing between Traditional and Digital Twin."""
        if mode is self.architecture:
            return
        self.architecture = mode
        if mode is ArchitectureMode.DIGITAL_TWIN:
            self.twin.reset()  # inserted into the data path: starts unsynchronized
            self.twin.in_data_path = True
            summary = "Digital Twin inserted between communication and application software"
        else:
            self.twin.in_data_path = False
            summary = "Digital Twin bypassed: application software talks to the satellite directly"
        if self.ground.session.connected:
            self.ground.connect(self.time_s)
        self.bus.publish(Layer.SIMULATION, MODULE, "SimulationEngine.set_architecture", "ARCHITECTURE",
                         f"{mode.value}: {summary}", EventStatus.OK)

    def set_transport(self, kind: str) -> None:
        """Switch both links between ``in_process`` and ``socket`` transports."""
        self.settings.transport = kind
        self.downlink.set_transport(create_transport(kind))
        self.uplink.set_transport(create_transport(kind))
        self.bus.publish(Layer.DOWNLINK, "communication/transport.py", "create_transport", "TRANSPORT",
                         f"Transport changed to {self.downlink.transport.description}", EventStatus.OK)

    # ------------------------------------------------------------- commands
    def _transmit_downlink(self, frame: bytes, packet, now: float) -> None:
        self.downlink.transmit(frame, packet, now)

    def send_uplink_command(self, code: CommandCode, params: dict, command_id: str, now: float,
                            source: NodeId = NodeId.GROUND_SEGMENT) -> bool:
        """Encode a command and put it on the uplink. Returns True when transmitted."""
        packet = build_command_packet(code, params, command_id, self._uplink_sequence, now, source)
        self._uplink_sequence += 1
        self.uplink.transmit(encode_frame(packet), packet, now)
        return True

    def _direct_route(self, code: CommandCode, params: dict, command_id: str, now: float) -> tuple[bool, str]:
        return self.send_uplink_command(code, params, command_id, now, NodeId.GROUND_SEGMENT), ""

    def _send_command_via_twin(self, code: CommandCode, params: dict, command_id: str, now: float) -> bool:
        return self.send_uplink_command(code, params, command_id, now, NodeId.DIGITAL_TWIN)

    # --------------------------------------------------------------- truth
    def _record_truth(self) -> None:
        snapshot = self.hardware.snapshot()
        self.truth_history.append(snapshot)
        self._truth_by_time[round(snapshot.time_s, 6)] = snapshot
        while len(self._truth_by_time) > self.truth_history.maxlen:
            self._truth_by_time.popitem(last=False)

    def truth_at(self, time_s: float) -> Optional[HardwareSnapshot]:
        """Ground-truth snapshot recorded at exactly ``time_s`` (if still in history)."""
        return self._truth_by_time.get(round(time_s, 6))

    def _hardware_events(self) -> None:
        hw = self.hardware
        state = hw.payload.state.name
        if state != self._prev["payload"]:
            if self._prev["payload"] is not None:
                self.bus.publish(Layer.HARDWARE, "hardware/payload.py", "Payload.step", "PAYLOAD_STATE",
                                 f"Payload {self._prev['payload']} → {state}", EventStatus.INFO)
            self._prev["payload"] = state
        if hw.eps.undervoltage_latched != self._prev["undervoltage"]:
            self._prev["undervoltage"] = hw.eps.undervoltage_latched
            self.bus.publish(Layer.HARDWARE, "hardware/eps.py", "ElectricalPowerSystem.distribute", "UNDERVOLTAGE",
                             "EPS under-voltage protection tripped — payload switch opened" if hw.eps.undervoltage_latched
                             else "EPS under-voltage protection released",
                             EventStatus.ERROR if hw.eps.undervoltage_latched else EventStatus.OK)

    # ---------------------------------------------------------------- views
    def create_bench(self) -> FirmwareBench:
        """Isolated copy of the current hardware with its own firmware (firmware window)."""
        return FirmwareBench(copy.deepcopy(self.hardware), self.time_s)

    def status_summary(self) -> dict[str, Any]:
        """Compact status for dashboards and the self-test."""
        snap = self.truth_history[-1]
        return {
            "time_s": self.time_s,
            "architecture": self.architecture.value,
            "running": self.running,
            "soc_true": snap.battery_soc_percent,
            "sunlit": snap.in_sunlight,
            "mode": self.firmware.mode.value,
            "telemetry_sent": self.firmware.telemetry_sent,
            "twin_sync": self.twin.sync.status(self.time_s).value,
            "faults": self.faults.active_faults(),
        }
