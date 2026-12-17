"""Workspace 01 — Physical Hardware.

Shows the *simulated physical satellite* (ground truth): an interactive 3U
CubeSat schematic with animated power flow (amber) and data flow (blue), a
component inspector, live physical values, charts, environment controls,
fault injection and the register-level interfaces that firmware uses.

Everything here is simulator ground truth — values that a real mission could
never observe directly. They are tagged GROUND TRUTH throughout the app.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

from hardware.component_catalog import COMPONENTS
from hardware.interfaces import EMBEDDED_INTERFACES, REGISTER_MAP
from hardware.sensors import SENSOR_SPECS, SensorFault
from simulation.environment import IlluminationMode
from simulation.event_bus import EventStatus, Layer
from simulation.simulation_clock import format_duration
from ui.charts import LineChart, Series, shade_intervals
from ui.components import (Card, KeyValueGrid, MetricTile, ScrollFrame, Segmented, Table, Tooltip, grid_columns,
                           labeled_scale, set_tag, tag_label)
from ui.satellite_scene import SatelliteScene
from ui.theme import blend
from ui.workspace import WorkspaceWindow

# Virtual drawing size of the schematic (scaled to the canvas).


def downsample(items: list, limit: int = 500) -> list:
    """Evenly thin a list for plotting (keeps the last element)."""
    if len(items) <= limit:
        return items
    step = len(items) / limit
    picked = [items[int(i * step)] for i in range(limit)]
    picked[-1] = items[-1]
    return picked


SENSOR_CHOICES = [f.value for f in SensorFault]


class HardwareWindow(WorkspaceWindow):
    key = "hardware"
    number = "01"
    title_text = "Physical Hardware"
    subtitle = ("Simulated physics of the reference 3U CubeSat — ground truth that a real mission can only observe "
                "through sensors. Inspect components, watch power and data flow, change the environment, inject faults.")
    accent = "amber"
    groups = ("HARDWARE",)

    @property
    def engine(self):
        return self.app.engine

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("satellite", "Satellite & components"), ("power", "Power & thermal"),
                           ("environment", "Environment & faults"), ("interfaces", "Interfaces & registers")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self._build_satellite(self.tabs["satellite"])
        self._build_power(self.tabs["power"])
        self._build_environment(self.tabs["environment"])
        self._build_interfaces(self.tabs["interfaces"])
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh())

    # ------------------------------------------------------- satellite tab
    def _build_satellite(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = Card(paned, theme, title="Reference 3U CubeSat — cut-away schematic", overline="Ground truth",
                    subtitle="10 × 10 × 34 cm · ~4 kg · body-mounted/deployed solar array, UHF radio, imaging payload")
        self.schematic = SatelliteScene(left.body, self)
        self.schematic.pack(fill="both", expand=True)
        right = ttk.Frame(paned, style="App.TFrame")
        paned.add(left, weight=3)
        paned.add(right, weight=2)
        inspector = Card(right, theme, overline="Component inspector", title="—", padding=1.75)
        inspector.pack(fill="both", expand=True, padx=(theme.pad(1.25), 0))
        self.inspector_card = inspector
        self.inspector_status = tag_label(inspector.actions, theme, "", "twin")
        self.inspector_status.pack(side="right")
        scroll = ScrollFrame(inspector.body, theme, surface="panel")
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        ttk.Label(body, text="LIVE VALUES  ·  GROUND TRUTH", style="Card.Overline.TLabel").pack(anchor="w")
        self.live_grid = KeyValueGrid(body, theme, key_width=20, mono_values=True, wrap=300)
        self.live_grid.pack(fill="x", pady=(theme.pad(0.5), theme.pad(1.5)))
        ttk.Label(body, text="ENGINEERING DATASHEET", style="Card.Overline.TLabel").pack(anchor="w")
        self.sheet_grid = KeyValueGrid(body, theme, key_width=20, wrap=300)
        self.sheet_grid.pack(fill="x", pady=(theme.pad(0.5), theme.pad(1)))
        self.source_button = ttk.Button(body, text="Open Python model ›", style="Accent.TButton", command=self._open_model)
        self.source_button.pack(anchor="w", pady=(0, theme.pad(1)))
        self.inspect("battery")

    def inspect(self, key: str) -> None:
        info = COMPONENTS[key]
        self.selected_component = key
        if self.inspector_card.title_label:
            self.inspector_card.title_label.configure(text=info.name)
        lowered = info.simulated.lower()
        if "conceptual" in lowered and "simulated" in lowered:
            status, token = "PARTLY SIMULATED", "amber"
        elif "conceptual" in lowered or "not simulated" in lowered:
            status, token = "CONCEPTUAL", "text2"
        else:
            status, token = "SIMULATED", "twin"
        set_tag(self.inspector_status, self.theme, status, token)
        self.sheet_grid.set([
            ("Purpose", info.purpose), ("Physical principle", info.principle), ("Inputs", info.inputs),
            ("Outputs", info.outputs), ("Electrical interfaces", info.electrical_interfaces),
            ("Data interfaces", info.data_interfaces), ("Typical values", info.typical_values),
            ("Python model", f"{info.python_file} › {info.python_class}"), ("Model", info.model),
            ("Firmware interface", info.firmware_interface), ("Simulation status", info.simulated),
        ])
        self.schematic.highlight(key)
        self._refresh_live()

    def _open_model(self) -> None:
        info = COMPONENTS[self.selected_component]
        self.app.open_source(info.python_file, info.python_class.split(",")[0].strip())

    def _component_values(self, key: str) -> list[tuple[str, str]]:
        hw, snap = self.engine.hardware, self.engine.truth_history[-1]
        env = self.engine.environment_state
        fw = self.engine.firmware
        if key == "battery":
            b = hw.battery
            return [("State of charge", f"{snap.battery_soc_percent:.3f} %"), ("Terminal voltage", f"{snap.battery_voltage_v:.3f} V"),
                    ("Open-circuit voltage", f"{snap.battery_ocv_v:.3f} V"), ("Current (+charge)", f"{snap.battery_current_a:+.3f} A"),
                    ("Battery power", f"{snap.battery_power_w:+.2f} W"), ("Capacity", f"{b.capacity_wh:.1f} Wh"),
                    ("Stored energy", f"{b.capacity_wh * snap.battery_soc_percent / 100:.2f} Wh")]
        if key == "solar":
            a = hw.solar_array
            return [("Generated power", f"{snap.solar_power_w:.3f} W"), ("Irradiance", f"{snap.irradiance_w_m2:.0f} W/m²"),
                    ("Incidence angle", f"{env.incidence_angle_deg:.0f}°"), ("Cell efficiency", f"{a.efficiency:.1%}"),
                    ("Degradation", f"{a.degradation_fraction:.0%}"), ("Model mode", a.mode.value)]
        if key == "eps":
            return [("Consumed power", f"{snap.consumed_power_w:.3f} W"), ("Net power", f"{snap.net_power_w:+.3f} W"),
                    ("Shunted (excess) power", f"{snap.shunted_power_w:.3f} W"), ("Unmet demand", f"{snap.unmet_power_w:.3f} W"),
                    ("Under-voltage latch", "TRIPPED" if snap.undervoltage else "normal"),
                    ("Energy generated", f"{snap.energy_generated_wh:.3f} Wh"), ("Energy consumed", f"{snap.energy_consumed_wh:.3f} Wh")]
        if key == "obc":
            obc = hw.obc
            return [("Uptime", format_duration(snap.obc_uptime_s)), ("Reset count", str(snap.obc_reset_count)),
                    ("Watchdog", f"{obc.time_since_kick_s:.1f} s since kick (timeout {obc.watchdog_timeout_s:.0f} s)"),
                    ("GPIO 5 payload enable", "HIGH" if obc.read_gpio_output(5) else "LOW"),
                    ("Power", f"{obc.power_w:.2f} W"), ("Firmware", "HUNG" if fw.hung else fw.mode.value)]
        if key in ("payload",):
            pl = hw.payload
            return [("State", snap.payload_state), ("Switch powered", "yes" if snap.payload_powered else "no"),
                    ("Power draw", f"{snap.payload_power_w:.2f} W"), ("Time in state", format_duration(pl.time_in_state_s)),
                    ("Images captured", str(snap.images_captured))]
        if key in ("transceiver", "antenna"):
            down = self.engine.downlink
            return [("Average power", f"{hw.transceiver.average_power_w:.2f} W"), ("Band", hw.transceiver.band),
                    ("Antenna deployed", "yes" if hw.transceiver.antenna_deployed else "no"),
                    ("Radio link", "connected" if down.faults.connected else "DISCONNECTED"),
                    ("Frames sent (downlink)", str(down.stats.sent))]
        if key == "temp_sensors":
            return [("Lumped temperature", f"{snap.temperature_c:.3f} °C"), ("Heat absorbed + dissipated", f"{snap.heat_in_w:.3f} W"),
                    ("Heat radiated", f"{snap.heat_out_w:.3f} W"), ("Sink temperature", f"{env.sink_temperature_c:.0f} °C")] + \
                self._sensor_rows(("TEMP_BATT", "TEMP_OBC"))
        if key in ("voltage_sensor", "current_sensor", "attitude"):
            channels = {"voltage_sensor": ("BATT_V",), "current_sensor": ("SOLAR_P", "BATT_I", "LOAD_P"),
                        "attitude": ("SUN_SENSOR",)}[key]
            return self._sensor_rows(channels)
        if key == "adcs":
            return [("Power (modelled)", f"{hw.adcs_power_w:.2f} W"), ("Attitude dynamics", "conceptual — not simulated")]
        if key == "structure":
            return [("Loads on the bus", f"{len(snap.loads_w)}"), ("Total load", f"{snap.consumed_power_w:.2f} W")]
        if key == "pcb":
            return [(name, f"{watts:.2f} W") for name, watts in snap.loads_w.items()]
        return []

    def _sensor_rows(self, channels: tuple[str, ...]) -> list[tuple[str, str]]:
        hw = self.engine.hardware
        rows = []
        for channel in channels:
            sensor, spec = hw.sensors[channel], SENSOR_SPECS[channel]
            truth = hw.true_value(channel)
            last = self.engine.firmware.measurements.get(channel)
            measured = "—" if last is None or last.value is None else f"{last.value:.3f}"
            fault = "" if sensor.fault is SensorFault.NONE else f"  ⚠ {sensor.fault.value}"
            rows.append((channel, f"truth {truth:.3f} {spec.unit} · last measured {measured}{fault}"))
        return rows

    def _refresh_live(self) -> None:
        self.live_grid.set(self._component_values(getattr(self, "selected_component", "battery")))

    # ------------------------------------------------------------ power tab
    def _build_power(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        tiles = ttk.Frame(body, style="App.TFrame")
        tiles.pack(fill="x")
        specs = [("soc", "Battery SOC", "%", 2), ("voltage", "Battery voltage", "V", 3), ("current", "Battery current", "A", 3),
                 ("solar", "Solar power", "W", 2), ("load", "Load power", "W", 2), ("net", "Net power", "W", 2),
                 ("temp", "Temperature", "°C", 2), ("energy", "Energy balance", "Wh", 3)]
        self.tiles: dict[str, MetricTile] = {}
        for i, (key, label, unit, dec) in enumerate(specs):
            tile = MetricTile(tiles, theme, label, unit, "SIMULATED", dec, small=True)
            tile.grid(row=i // 4, column=i % 4, sticky="nsew", padx=(0 if i % 4 == 0 else theme.pad(1), 0),
                      pady=(0, theme.pad(1)))
            self.tiles[key] = tile
        grid_columns(tiles, 4)
        charts = ttk.Frame(body, style="App.TFrame")
        charts.pack(fill="both", expand=True)
        grid_columns(charts, 2)
        c1 = Card(charts, theme, title="Battery state of charge", overline="Ground truth · shaded = eclipse", padding=1.5)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)), pady=(0, theme.pad(1)))
        self.soc_chart = LineChart(c1.body, theme, y_label="SOC (%)", height=200, min_y_span=2)
        self.soc_chart.pack(fill="both", expand=True)
        c2 = Card(charts, theme, title="Power balance", overline="Ground truth", padding=1.5)
        c2.grid(row=0, column=1, sticky="nsew", pady=(0, theme.pad(1)))
        self.power_chart = LineChart(c2.body, theme, y_label="Power (W)", height=200, min_y_span=2)
        self.power_chart.pack(fill="both", expand=True)
        c3 = Card(charts, theme, title="Temperature (lumped thermal node)", overline="Ground truth", padding=1.5)
        c3.grid(row=1, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.temp_chart = LineChart(c3.body, theme, y_label="Temperature (°C)", height=200, min_y_span=2)
        self.temp_chart.pack(fill="both", expand=True)
        c4 = Card(charts, theme, title="Electrical loads on the power bus", overline="Ground truth", padding=1.5)
        c4.grid(row=1, column=1, sticky="nsew")
        self.load_table = Table(c4.body, theme, [("load", "Load", 200, "w"), ("power", "Power (W)", 90, "e"),
                                                 ("share", "Share", 80, "e")], height=7)
        self.load_table.pack(fill="both", expand=True)
        ttk.Label(c4.body, text="Energy model: SOC changes by (generated − consumed) × time ÷ capacity, with charge/"
                                "discharge efficiency 95 % and power limits. Not an electrochemical model.",
                  style="Card.Caption.TLabel", wraplength=420, justify="left").pack(anchor="w", pady=(theme.pad(1), 0))

    def _refresh_power(self) -> None:
        snap = self.engine.truth_history[-1]
        t = self.tiles
        t["soc"].set(snap.battery_soc_percent, note="fuel-gauge truth")
        t["voltage"].set(snap.battery_voltage_v, note=f"OCV {snap.battery_ocv_v:.3f} V")
        t["current"].set(snap.battery_current_a, note="+ = charging")
        t["solar"].set(snap.solar_power_w, note="sunlight" if snap.in_sunlight else "eclipse")
        t["load"].set(snap.consumed_power_w, note=f"{len(snap.loads_w)} loads")
        t["net"].set(snap.net_power_w, note="surplus" if snap.net_power_w >= 0 else "deficit")
        t["temp"].set(snap.temperature_c, note=f"in {snap.heat_in_w:.1f} W / out {snap.heat_out_w:.1f} W")
        t["energy"].set(snap.energy_generated_wh - snap.energy_consumed_wh,
                        note=f"gen {snap.energy_generated_wh:.2f} · used {snap.energy_consumed_wh:.2f}")
        history = downsample(list(self.engine.truth_history)[-3600:], 480)
        times = [s.time_s for s in history]
        shades = shade_intervals(times, [not s.in_sunlight for s in history])
        self.soc_chart.set([Series("SOC (truth)", times, [s.battery_soc_percent for s in history], "truth", unit="%")], shades)
        self.power_chart.set([Series("Solar", times, [s.solar_power_w for s in history], "amber", unit="W"),
                              Series("Load", times, [s.consumed_power_w for s in history], "error", unit="W"),
                              Series("Net", times, [s.net_power_w for s in history], "twin", width=1.5, unit="W")], shades)
        self.temp_chart.set([Series("Temperature", times, [s.temperature_c for s in history], "truth", unit="°C")], shades)
        total = sum(snap.loads_w.values()) or 1.0
        rows = [((name, f"{watts:.2f}", f"{watts / total:.0%}"), ("amber",) if "Injected" in name else ())
                for name, watts in sorted(snap.loads_w.items(), key=lambda kv: -kv[1])]
        self.load_table.set_rows(rows, iids=[name for name in sorted(snap.loads_w, key=lambda n: -snap.loads_w[n])])

    # ------------------------------------------------------ environment tab
    def _build_environment(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        grid_columns(body, 2)
        env_card = Card(body, theme, title="Space environment", overline="Simulation inputs",
                        subtitle="Change the conditions the satellite experiences. Changes apply from the next timestep.")
        env_card.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        e = env_card.body
        ttk.Label(e, text="Illumination", style="Card.Small.TLabel").pack(anchor="w")
        self.illumination = Segmented(e, theme, [(m.name, label) for m, label in (
            (IlluminationMode.ORBIT, "Orbit schedule"), (IlluminationMode.FORCE_SUNLIGHT, "Force sunlight"),
            (IlluminationMode.FORCE_ECLIPSE, "Force eclipse"))], self._set_illumination,
            self.engine.environment.illumination_mode.name, surface="CardFlat")
        self.illumination.pack(anchor="w", pady=(2, theme.pad(1.5)))
        env = self.engine.environment
        labeled_scale(e, theme, "Solar intensity in sunlight", "W/m²", 0, 1500, env.solar_intensity_w_m2,
                      lambda v: self._set_env("solar_intensity_w_m2", v, f"Solar intensity {v:.0f} W/m²"), 10,
                      tooltip="1361 W/m² is the solar constant near Earth.")
        labeled_scale(e, theme, "Sun incidence angle on the array", "°", 0, 89, env.incidence_angle_deg,
                      lambda v: self._set_env("incidence_angle_deg", v, f"Incidence angle {v:.0f}°"), 1,
                      tooltip="Power falls with cos(angle). 0° = Sun perpendicular to the panels.")
        labeled_scale(e, theme, "Radiative sink temperature", "°C", -80, 20, env.sink_temperature_c,
                      lambda v: self._set_env("sink_temperature_c", v, f"Sink temperature {v:.0f} °C"), 1,
                      tooltip="Effective temperature of the surroundings the satellite radiates to.")
        self.orbit_grid = KeyValueGrid(e, theme, key_width=22, mono_values=True)
        self.orbit_grid.pack(fill="x", pady=(theme.pad(1), 0))
        fault_card = Card(body, theme, title="Fault injection", overline="Test engineer tools",
                          subtitle="Faults change the simulated hardware. Watch how firmware, the link, the twin and the "
                                   "ground software detect — or miss — each one.", accent="error")
        fault_card.grid(row=0, column=1, sticky="nsew")
        f = fault_card.body
        row = ttk.Frame(f, style="CardFlat.TFrame")
        row.pack(fill="x", pady=(0, theme.pad(1)))
        ttk.Label(row, text="Sensor", style="Card.Small.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(row, text="Failure mode", style="Card.Small.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        ttk.Label(row, text="Bias", style="Card.Small.TLabel").grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.fault_channel = ttk.Combobox(row, values=list(SENSOR_SPECS), state="readonly", width=12)
        self.fault_channel.set("TEMP_OBC")
        self.fault_channel.grid(row=1, column=0, sticky="w")
        self.fault_mode = ttk.Combobox(row, values=SENSOR_CHOICES, state="readonly", width=20)
        self.fault_mode.set(SensorFault.BIAS.value)
        self.fault_mode.grid(row=1, column=1, sticky="w", padx=(8, 0))
        self.fault_bias = ttk.Spinbox(row, from_=-50, to=50, increment=0.5, width=7)
        self.fault_bias.set("5")
        self.fault_bias.grid(row=1, column=2, sticky="w", padx=(8, 0))
        ttk.Button(row, text="Apply", style="Danger.TButton", command=self._apply_sensor_fault).grid(row=1, column=3,
                                                                                                   padx=(8, 0))
        labeled_scale(f, theme, "Sensor noise multiplier (all sensors)", "×", 0, 10, 1.0,
                      lambda v: self.engine.faults.set_noise_scale(v), 0.5, 1)
        labeled_scale(f, theme, "Additional electrical load", "W", 0, 12, 0.0,
                      lambda v: self.engine.faults.set_additional_load(v), 0.5, 1,
                      tooltip="E.g. a heater stuck on or a latch-up. Expect faster discharge and a twin load-residual anomaly.")
        labeled_scale(f, theme, "Solar array degradation", "%", 0, 90, 0.0,
                      lambda v: self.engine.faults.set_solar_degradation(v / 100), 5, 0,
                      tooltip="Lost cells or contamination. The twin's prediction will disagree with reality until updated.")
        buttons = ttk.Frame(f, style="CardFlat.TFrame")
        buttons.pack(fill="x", pady=(theme.pad(0.5), theme.pad(1)))
        hang = ttk.Button(buttons, text="Hang firmware", style="Danger.TButton", command=self.engine_faults_hang)
        hang.pack(side="left")
        Tooltip(hang, theme, "Stops the main loop from kicking the watchdog. After 12 s the hardware watchdog resets the "
                             "OBC and the firmware reboots into SAFE mode.")
        ttk.Button(buttons, text="Clear all faults", style="Success.TButton",
                   command=lambda: self.engine.faults.clear_all()).pack(side="left", padx=(theme.pad(1), 0))
        ttk.Label(f, text="ACTIVE FAULTS", style="Card.Overline.TLabel").pack(anchor="w")
        self.active_faults = ttk.Label(f, text="none", style="Card.Body.TLabel", wraplength=420, justify="left")
        self.active_faults.pack(anchor="w", pady=(2, 0))
        # sensor status table
        sensors = Card(body, theme, title="Sensors — truth vs last firmware measurement", overline="Measurement chain",
                       subtitle="A sensor reports truth + noise (+ fault). The firmware converts raw register counts to "
                                "engineering units.")
        sensors.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(theme.pad(1.25), 0))
        self.sensor_table = Table(sensors.body, theme, [
            ("channel", "Channel", 110, "w"), ("sensor", "Sensor", 210, "w"), ("truth", "Truth", 100, "e"),
            ("measured", "Last measured", 110, "e"), ("raw", "Raw count", 90, "e"), ("quality", "Quality", 110, "w"),
            ("fault", "Injected fault", 160, "w")], height=8)
        self.sensor_table.pack(fill="both", expand=True)

    def engine_faults_hang(self) -> None:
        self.engine.faults.hang_firmware()

    def _set_illumination(self, name: str) -> None:
        self.engine.environment.illumination_mode = IlluminationMode[name]
        self.engine.bus.publish(Layer.SIMULATION, "simulation/environment.py", "Environment.update", "ENVIRONMENT",
                                f"Illumination: {IlluminationMode[name].value}", EventStatus.INFO)

    def _set_env(self, attribute: str, value: float, summary: str) -> None:
        setattr(self.engine.environment, attribute, float(value))
        self.engine.bus.publish(Layer.SIMULATION, "simulation/environment.py", "Environment.update", "ENVIRONMENT",
                                summary, EventStatus.INFO)

    def _apply_sensor_fault(self) -> None:
        fault = next(f for f in SensorFault if f.value == self.fault_mode.get())
        try:
            bias = float(self.fault_bias.get())
        except ValueError:
            bias = 0.0
        self.engine.faults.set_sensor_fault(self.fault_channel.get(), fault, bias)

    def _refresh_environment(self) -> None:
        env_state = self.engine.environment_state
        orbit = self.engine.environment.orbit
        if self.illumination.value != self.engine.environment.illumination_mode.name:
            self.illumination.set(self.engine.environment.illumination_mode.name)
        transition = env_state.time_to_transition_s
        self.orbit_grid.set([
            ("Orbit period", format_duration(orbit.period_s)), ("Eclipse per orbit", format_duration(orbit.eclipse_duration_s)),
            ("Orbit phase", f"{env_state.orbit_phase_fraction:.1%}"),
            ("Now", "sunlight" if env_state.in_sunlight else "eclipse"),
            ("Next transition", "manual override" if transition == float("inf") else f"in {format_duration(transition)}"),
            ("Altitude (descriptive)", f"{orbit.altitude_km:.0f} km"),
        ])
        faults = self.engine.faults.active_faults()
        self.active_faults.configure(text="\n".join(f"•  {f}" for f in faults) if faults else "none — nominal hardware")
        hw, fw = self.engine.hardware, self.engine.firmware
        rows, iids = [], []
        for channel, spec in SENSOR_SPECS.items():
            sensor = hw.sensors[channel]
            m = fw.measurements.get(channel)
            quality = m.quality.value if m else "—"
            tags = () if quality in ("VALID", "—") else ("warning",)
            if sensor.fault is not SensorFault.NONE:
                tags = ("error",)
            rows.append(((channel, spec.name, f"{hw.true_value(channel):.3f}",
                          "—" if m is None or m.value is None else f"{m.value:.3f}",
                          "—" if m is None or m.raw is None else str(m.raw), quality,
                          "" if sensor.fault is SensorFault.NONE else sensor.fault.value), tags))
            iids.append(channel)
        self.sensor_table.set_rows(rows, iids)

    # ------------------------------------------------------- interfaces tab
    def _build_interfaces(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = Card(paned, theme, title="Embedded interfaces", overline="How firmware reaches hardware",
                    subtitle="GPIO, ADC, I²C and SPI are executed register by register in this project; UART, CAN and "
                             "PWM are explained conceptually.")
        paned.add(left, weight=1)
        self.iface_table = Table(left.body, theme, [("bus", "Bus", 70, "w"), ("name", "Full name", 220, "w"),
                                                    ("status", "In this project", 120, "w")], height=7,
                                 on_select=self._select_interface)
        rows = [((b.value if hasattr(b, "value") else str(b), info.full_name,
                  "executed" if info.executable else "conceptual"), ("twin",) if info.executable else ("text3",))
                for b, info in EMBEDDED_INTERFACES.items()]
        self.iface_table.set_rows(rows, iids=[b.name for b in EMBEDDED_INTERFACES])
        self.iface_table.pack(fill="x")
        self.iface_detail = KeyValueGrid(left.body, theme, key_width=16, wrap=380)
        self.iface_detail.pack(fill="x", pady=(theme.pad(1.5), 0))
        right = ttk.Frame(paned, style="App.TFrame")
        paned.add(right, weight=1)
        regs = Card(right, theme, title="Register map", overline="Simulated devices",
                    subtitle="What each register holds and how the raw count is encoded.")
        regs.pack(fill="x", padx=(theme.pad(1.25), 0))
        reg_table = Table(regs.body, theme, [("bus", "Bus", 60, "w"), ("dev", "Device", 70, "w"), ("reg", "Register", 110, "w"),
                                             ("channel", "Channel", 110, "w"), ("enc", "Encoding", 260, "w")], height=6, mono=True)
        reg_table.set_rows([((r.bus.value if hasattr(r.bus, "value") else r.bus, f"0x{r.device:02X}" if r.device > 7 else str(r.device),
                              r.register, r.channel, r.encoding), ()) for r in REGISTER_MAP])
        reg_table.pack(fill="x")
        log = Card(right, theme, title="Live register access log", overline="Firmware ↔ hardware adapter",
                   subtitle="Every read and write the firmware performed through the HardwareInterface.")
        log.pack(fill="both", expand=True, padx=(theme.pad(1.25), 0), pady=(theme.pad(1.25), 0))
        self.access_table = Table(log.body, theme, [("time", "SIM s", 70, "e"), ("dir", "Dir", 60, "w"), ("bus", "Bus", 55, "w"),
                                                    ("dev", "Device", 65, "w"), ("reg", "Register", 100, "w"),
                                                    ("raw", "Raw", 70, "e"), ("channel", "Channel", 110, "w")],
                                  height=8, mono=True)
        self.access_table.pack(fill="both", expand=True)
        self._select_interface(next(iter(EMBEDDED_INTERFACES)).name)

    def _select_interface(self, iid: str) -> None:
        for bus, info in EMBEDDED_INTERFACES.items():
            if bus.name == iid:
                self.iface_detail.set([("What it does", info.what_it_does), ("How it works", info.how_it_works),
                                       ("Satellite uses", info.satellite_uses), ("In this project", info.in_this_project)])

    def _refresh_interfaces(self) -> None:
        log = list(self.engine.adapter.access_log)[-60:]
        rows = [((f"{a.time_s:.0f}", a.direction, a.bus.value if hasattr(a.bus, "value") else a.bus,
                  f"0x{a.device:02X}" if a.device > 7 else str(a.device), a.register,
                  "—" if a.raw is None else str(a.raw), a.channel), ("violet",) if a.direction == "WRITE" else ())
                for a in reversed(log)]
        self.access_table.set_rows(rows)

    # --------------------------------------------------------------- hooks
    def refresh(self) -> None:
        self.schematic.update_values()
        tab = self.notebook.index("current")
        if tab == 0:
            self._refresh_live()
        elif tab == 1:
            self._refresh_power()
        elif tab == 2:
            self._refresh_environment()
        else:
            self._refresh_interfaces()

    def animate(self, dt: float) -> None:
        if self.notebook.index("current") == 0:
            self.schematic.animate(dt)

    def navigate(self, tab: Optional[str] = None, component: Optional[str] = None, **_kw) -> None:
        if tab in self.tabs:
            self.notebook.select(self.tabs[tab])
        if component in COMPONENTS:
            self.notebook.select(self.tabs["satellite"])
            self.inspect(component)
