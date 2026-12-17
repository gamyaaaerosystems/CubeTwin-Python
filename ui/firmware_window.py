"""Workspace 02 — Embedded Firmware.

The firmware is an *educational emulation* of flight software running on the
onboard computer. It reaches the hardware only through the register-level
HardwareInterface (GPIO, ADC, I²C, SPI), samples sensors, validates readings,
applies safety rules, encodes telemetry, and validates and executes commands.

This window shows:

* the execution sequence, replayed from the firmware's real trace,
* drivers, registers, raw counts and conversions,
* an isolated firmware *bench* for step-by-step embedded operations,
* safety rules and the hardware watchdog,
* the command dictionary and onboard command history,
* the firmware source code.
"""

from __future__ import annotations

import json
import tkinter as tk
from collections import deque
from tkinter import ttk
from typing import Optional

from communication.icd import COMMAND_DICTIONARY, TELEMETRY_CHANNELS
from explorer.source_analysis import project_index
from firmware.bench import BenchResult, FirmwareBench
from firmware.embedded_controller import FIRMWARE_SEQUENCE, FIRMWARE_VERSION, FirmwareStage, TraceEntry
from firmware.safety_manager import SafetyLimits
from simulation.simulation_clock import format_duration, format_sim_time
from ui.overview import fit_text
from ui.fast_canvas import FastCanvas
from ui.code_view import CodeView
from ui.command_form import CommandForm
from ui.components import Card, KeyValueGrid, ReadOnlyText, ScrollFrame, Table, Tooltip, grid_columns, pretty_json
from ui.premium import RingGauge, Switch
from ui.theme import blend
from ui.workspace import WorkspaceWindow

STAGE_MODULE = {
    "EmbeddedController": "firmware/embedded_controller.py",
    "CommandHandler": "firmware/command_handler.py",
    "SafetyManager": "firmware/safety_manager.py",
}


def stage_module(stage: FirmwareStage) -> str:
    return STAGE_MODULE.get(stage.function.split(".")[0], "firmware/embedded_controller.py")


class PipelineCanvas(FastCanvas):
    """Vertical execution pipeline that replays the firmware trace stage by stage."""

    ROW = 31

    def __init__(self, parent: tk.Misc, window: "FirmwareWindow") -> None:
        super().__init__(parent, bg=window.theme.c("panel"), highlightthickness=0, bd=0,
                         height=self.ROW * len(FIRMWARE_SEQUENCE) + 40)
        self.window, self.theme = window, window.theme
        self.queue: deque[TraceEntry] = deque()
        self.current: Optional[FirmwareStage] = None
        self.visited: set[FirmwareStage] = set()
        self._clock = 0.0
        self._pulse = 0.0
        self.rows: dict[FirmwareStage, tuple[int, int, int, int]] = {}
        self.detail_item: Optional[int] = None
        self.bind("<Configure>", lambda e: self.draw())
        self.theme.on_text_scale(lambda: self.winfo_exists() and self.draw())

    def draw(self) -> None:
        p, theme = self.theme.p, self.theme
        self.delete("all")
        # Row height and canvas height follow the fonts (text size, display scale, Tk version).
        self.ROW = max(theme.px(31), theme.font("body_bold").metrics("linespace") + 12)
        top = self.ROW // 2 + 2
        wanted = top + self.ROW * len(FIRMWARE_SEQUENCE) + 2 * theme.font("small").metrics("linespace") + 14
        if int(self.cget("height")) != wanted:
            self.configure(height=wanted)
        w = max(self.winfo_width(), 200)
        x = theme.px(26)
        self.create_line(x, top, x, top + self.ROW * (len(FIRMWARE_SEQUENCE) - 1), fill=p.border_strong, width=2)
        self.rows.clear()
        for i, stage in enumerate(FIRMWARE_SEQUENCE):
            y = top + i * self.ROW
            half = self.ROW / 2 - 2
            band = self.create_rectangle(8, y - half, w - 8, y + half, fill=p.panel, outline="", tags=(f"row{i}",))
            dot = self.create_oval(x - 6, y - 6, x + 6, y + 6, fill=p.panel, outline=p.border_strong, width=2,
                                   tags=(f"row{i}",))
            name = fit_text(theme.font("body_bold"), stage.label, w - x - 20 - 12)  # bold when current
            label = self.create_text(x + 20, y, text=name, anchor="w", fill=p.text2, font=theme.font("body"),
                                     tags=(f"row{i}",))
            func = self.create_text(w - 16, y, text=stage.function, anchor="e", fill=p.text3,
                                    font=theme.font("mono_small"), tags=(f"row{i}",))
            # Narrow panel: shorten the function to its method name, or hide it, rather than overlap the label.
            if self.bbox(label)[2] + 14 > self.bbox(func)[0]:
                self.itemconfigure(func, text=stage.function.rsplit(".", 1)[-1])
                if self.bbox(label)[2] + 14 > self.bbox(func)[0]:
                    self.itemconfigure(func, state="hidden")
            self.rows[stage] = (band, dot, label, func)
            self.tag_bind(f"row{i}", "<Button-1>", lambda e, s=stage: self.window.show_stage_source(s))
            self.tag_bind(f"row{i}", "<Enter>", lambda e: self.configure(cursor="hand2"))
            self.tag_bind(f"row{i}", "<Leave>", lambda e: self.configure(cursor=""))
        self.detail_item = self.create_text(16, top + self.ROW * len(FIRMWARE_SEQUENCE) + 4, anchor="nw",
                                            text="", fill=p.text2, font=theme.font("small"), width=w - 32)
        self._paint()

    def feed(self, entries: list[TraceEntry]) -> None:
        self.queue.extend(entries)
        while len(self.queue) > 80:
            self.queue.popleft()

    def _paint(self) -> None:
        p = self.theme.p
        for stage, (band, dot, label, func) in self.rows.items():
            if stage is self.current:
                color = self.theme.c("blue")
                self.itemconfigure(band, fill=blend(color, p.panel, 0.10 + 0.08 * self._pulse))
                self.itemconfigure(dot, fill=color, outline=color)
                self.itemconfigure(label, fill=p.text, font=self.theme.font("body_bold"))
                self.itemconfigure(func, fill=color)
            elif stage in self.visited:
                self.itemconfigure(band, fill=p.panel)
                self.itemconfigure(dot, fill=blend(self.theme.c("success"), p.panel, 0.6), outline=self.theme.c("success"))
                self.itemconfigure(label, fill=p.text, font=self.theme.font("body"))
                self.itemconfigure(func, fill=p.text3)
            else:
                self.itemconfigure(band, fill=p.panel)
                self.itemconfigure(dot, fill=p.panel, outline=p.border_strong)
                self.itemconfigure(label, fill=p.text2, font=self.theme.font("body"))
                self.itemconfigure(func, fill=p.text3)

    def animate(self, dt: float) -> None:
        slow = self.window.app.slow_motion
        interval = 0.45 if slow else 0.09
        self._clock += dt
        self._pulse = max(0.0, self._pulse - dt * 2)
        changed = False
        while self.queue and self._clock >= interval:
            self._clock -= interval
            entry = self.queue.popleft()
            if entry.stage in (FirmwareStage.BOOT, FirmwareStage.READ_SENSORS, FirmwareStage.RECEIVE_COMMAND):
                self.visited = set()
            if entry.stage is FirmwareStage.IDLE:
                if self.current:
                    self.visited.add(self.current)
                self.current = None
            else:
                if self.current:
                    self.visited.add(self.current)
                self.current = entry.stage
            if self.detail_item:
                self.itemconfigure(self.detail_item,
                                   text=f"SIM {format_sim_time(entry.time_s)}  ·  {entry.stage.label}: {entry.detail}")
            self._pulse = 1.0
            changed = True
            if len(self.queue) > 40:  # catching up at high speed
                interval = 0.0
        if not self.queue:
            self._clock = min(self._clock, interval)
        if changed or self._pulse > 0:
            self._paint()


class FirmwareWindow(WorkspaceWindow):
    key = "firmware"
    number = "02"
    title_text = "Embedded Firmware"
    subtitle = ("Emulated flight software on the onboard computer: drivers and registers, sampling, validation, safety "
                "rules, telemetry encoding, command handling and the watchdog.")
    accent = "blue"
    groups = ("FIRMWARE",)

    @property
    def engine(self):
        return self.app.engine

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notice(parent, "Educational firmware emulation — not flight firmware. Python cannot run on this class of "
                            "microcontroller; the logic and structure mirror real embedded C/C++ so it can be studied.",
                    "amber", "NOT FLIGHT SOFTWARE").pack(fill="x", pady=(0, theme.pad(1.25)))
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("flow", "Execution flow"), ("drivers", "Drivers & measurements"),
                           ("bench", "Embedded operations"), ("safety", "Safety & watchdog"),
                           ("commands", "Commands"), ("source", "Firmware source")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self._last_entry: Optional[TraceEntry] = None
        self._build_flow(self.tabs["flow"])
        self._build_drivers(self.tabs["drivers"])
        self._build_bench(self.tabs["bench"])
        self._build_safety(self.tabs["safety"])
        self._build_commands(self.tabs["commands"])
        self._build_source(self.tabs["source"])
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh())

    # ---------------------------------------------------------- flow tab
    def _build_flow(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = Card(paned, theme, title="Execution sequence", overline="Replayed from the firmware trace",
                    subtitle="Boot once, then every sampling period: read → validate → update → telemetry → transmit. "
                             "Commands interrupt the idle loop. Click a stage to see its code.")
        self.pipeline = PipelineCanvas(left.body, self)
        self.pipeline.pack(fill="both", expand=True)
        right = ttk.Frame(paned, style="App.TFrame")
        paned.add(left, weight=1)
        paned.add(right, weight=1)
        status = Card(right, theme, title="Firmware status", overline=FIRMWARE_VERSION)
        status.pack(fill="x", padx=(theme.pad(1.25), 0))
        row = ttk.Frame(status.body, style="CardFlat.TFrame")
        row.pack(fill="x")
        self.status_grid = KeyValueGrid(row, theme, key_width=18, mono_values=True, wrap=300)
        self.status_grid.pack(side="left", fill="x", expand=True)
        self.watchdog_gauge = RingGauge(row, theme, "Watchdog timer", unit="s", size=92, maximum=12, token="success",
                                        decimals=1)
        self.watchdog_gauge.pack(side="right", anchor="n")
        trace = Card(right, theme, title="Execution trace", overline="EmbeddedController.trace")
        trace.pack(fill="both", expand=True, padx=(theme.pad(1.25), 0), pady=(theme.pad(1.25), 0))
        self.trace_table = Table(trace.body, theme, [("time", "SIM time", 116, "w"), ("stage", "Stage", 190, "w"),
                                                     ("detail", "Detail", 420, "w")], height=10)
        self.trace_table.pack(fill="both", expand=True)

    def _refresh_flow(self) -> None:
        fw, hw = self.engine.firmware, self.engine.hardware
        entries = list(fw.trace)
        new: list[TraceEntry] = []
        if entries:
            last = self._last_entry
            position = next((i for i in range(len(entries) - 1, -1, -1) if entries[i] is last), None)
            new = entries[-24:] if position is None else entries[position + 1:]
            self._last_entry = entries[-1]
        if new:
            self.pipeline.feed(new[-40:])
        rows = [((format_sim_time(e.time_s), e.stage.label, e.detail),
                 ("error",) if e.stage is FirmwareStage.HUNG else ())
                for e in entries[-120:]]
        self.trace_table.set_rows(rows[::-1])
        obc = hw.obc
        self.status_grid.set([
            ("Mode", fw.mode.value + ("  (HUNG)" if fw.hung else "")), ("Current stage", fw.stage.label),
            ("Boot count", str(fw.boot_count)), ("Uptime", format_duration(fw.now_s - fw.boot_time_s)),
            ("Last reset", fw.last_reset_reason), ("SAFE reason", fw.safe_mode_reason or "—"),
            ("Sampling period", f"{fw.sampling_period_s:g} s"), ("Next sample", f"SIM {format_sim_time(fw.next_sample_at)}"),
            ("Payload", f"{'enabled' if fw.payload_enabled else 'disabled'} · {fw.payload_status} · {fw.payload_images} images"),
            ("Telemetry sent", str(fw.telemetry_sent)), ("Last command", fw.last_command_id or "—"),
        ])
        remaining = obc.time_since_kick_s
        self.watchdog_gauge.set(remaining, token="error" if fw.hung else ("amber" if remaining > 6 else "success"),
                                text=f"{remaining:.1f}")

    def show_stage_source(self, stage: FirmwareStage) -> None:
        self.notebook.select(self.tabs["source"])
        self.show_function(stage_module(stage), stage.function)

    # ------------------------------------------------------- drivers tab
    def _build_drivers(self, tab: ttk.Frame) -> None:
        theme = self.theme
        card = Card(tab, theme, title="Sensor drivers — from register to engineering value", overline="Measurement chain",
                    subtitle="Each driver reads a raw register over its bus and converts counts to physical units. "
                             "Select a row to see the exact conversion.")
        card.pack(fill="both", expand=True)
        self.driver_table = Table(card.body, theme, [
            ("channel", "Channel", 100, "w"), ("driver", "Driver", 170, "w"), ("bus", "Bus", 55, "w"),
            ("device", "Device", 70, "w"), ("register", "Register", 95, "w"), ("raw", "Raw", 70, "e"),
            ("value", "Value", 90, "e"), ("unit", "Unit", 60, "w"), ("quality", "Quality", 95, "w"),
            ("time", "Sampled", 80, "e")], height=8, on_select=self._driver_selected, mono=False)
        self.driver_table.pack(fill="x")
        detail = ttk.Frame(card.body, style="CardFlat.TFrame")
        detail.pack(fill="both", expand=True, pady=(theme.pad(1.5), 0))
        self.driver_detail = KeyValueGrid(detail, theme, key_width=18, wrap=640)
        self.driver_detail.pack(side="left", fill="x", expand=True, anchor="n")
        ttk.Button(detail, text="Driver source ›", style="Accent.TButton", command=self._driver_source).pack(
            side="right", anchor="n")
        self._driver_channel = "BATT_V"
        gpio = Card(tab, theme, title="Payload control path (GPIO + SPI)", overline="Actuation")
        gpio.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.gpio_grid = KeyValueGrid(gpio.body, theme, key_width=26, mono_values=True)
        self.gpio_grid.pack(fill="x")

    def _driver_selected(self, channel: str) -> None:
        self._driver_channel = channel
        self._refresh_driver_detail()

    def _refresh_driver_detail(self) -> None:
        fw = self.engine.firmware
        channel = self._driver_channel
        driver = fw.drivers.get(channel)
        m = fw.measurements.get(channel)
        definition = TELEMETRY_CHANNELS.get(channel)
        self.driver_detail.set([
            ("Channel", f"{channel} — {definition.name if definition else ''}"),
            ("Driver class", type(driver).__name__ if driver else "—"),
            ("Source", m.describe_source() if m else "—"),
            ("Conversion", fw.conversions.get(channel, "not sampled yet")),
            ("Validation rule", f"valid range {definition.valid_min:g} … {definition.valid_max:g} {definition.unit}"
             if definition else "—"),
            ("Result", "—" if m is None else f"{'—' if m.value is None else f'{m.value:.4f}'} {m.unit} → {m.quality.value}"),
        ])

    def _driver_source(self) -> None:
        driver = self.engine.firmware.drivers.get(self._driver_channel)
        if driver is not None:
            self.show_source("firmware/device_drivers.py", type(driver).__name__)

    def _refresh_drivers(self) -> None:
        fw = self.engine.firmware
        rows, iids = [], []
        for channel, driver in fw.drivers.items():
            m = fw.measurements.get(channel)
            quality = m.quality.value if m else "—"
            tags = () if quality in ("VALID", "—") else ("warning",) if quality != "MISSING" else ("error",)
            rows.append(((channel, type(driver).__name__, m.bus if m else "", (f"0x{m.device:02X}" if m and m.device > 7
                          else str(m.device) if m else ""), m.register if m else "",
                          "—" if not m or m.raw is None else str(m.raw), "—" if not m or m.value is None else f"{m.value:.3f}",
                          m.unit if m else "", quality, f"{m.sampled_at:.0f}" if m else ""), tags))
            iids.append(channel)
        self.driver_table.set_rows(rows, iids)
        self._refresh_driver_detail()
        hw = self.engine.hardware
        self.gpio_grid.set([
            ("GPIO 5 PAYLOAD_EN (output)", "HIGH" if hw.obc.read_gpio_output(5) else "LOW"),
            ("GPIO 6 PAYLOAD_PG (input)", "HIGH" if hw.payload_powered else "LOW"),
            ("SPI CS0 STATUS register", f"{hw.payload.state.value} ({hw.payload.state.name})"),
            ("SPI CS0 IMAGE_COUNT register", str(hw.payload.images_captured & 0xFFFF)),
            ("Firmware view", f"enabled={fw.payload_enabled}  status={fw.payload_status}"),
        ])

    # --------------------------------------------------------- bench tab
    def _build_bench(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left_scroll = ScrollFrame(paned, theme)
        paned.add(left_scroll, weight=2)
        left = left_scroll.interior
        intro = Card(left, theme, title="Firmware bench", overline="Isolated test setup",
                     subtitle="A private copy of the current hardware with its own firmware instance — like a flat-sat "
                              "on a lab bench. Operations here never change the running simulation.")
        intro.pack(fill="x")
        self.bench_info = ttk.Label(intro.body, text="", style="Card.Caption.TLabel")
        self.bench_info.pack(anchor="w")
        ttk.Button(intro.body, text="Copy live hardware to bench", style="Accent.TButton", command=self._new_bench).pack(
            anchor="w", pady=(theme.pad(1), 0))
        ops = Card(left, theme, title="Operations", overline="Step by step")
        ops.pack(fill="x", pady=(theme.pad(1.25), 0))
        b = ops.body
        ttk.Button(b, text="Initialize firmware (boot)", command=lambda: self._bench(lambda bn: bn.initialize())).pack(
            fill="x", pady=2)
        sensor = ttk.Frame(b, style="CardFlat.TFrame")
        sensor.pack(fill="x", pady=2)
        self.bench_channel = ttk.Combobox(sensor, values=list(TELEMETRY_CHANNELS), state="readonly", width=12)
        self.bench_channel.set("BATT_V")
        self.bench_channel.pack(side="left")
        ttk.Button(sensor, text="Read sensor through driver",
                   command=lambda: self._bench(lambda bn: bn.read_channel(self.bench_channel.get()))).pack(
            side="left", fill="x", expand=True, padx=(6, 0))
        ttk.Button(b, text="Read payload status (GPIO + SPI)",
                   command=lambda: self._bench(lambda bn: bn.read_payload_status())).pack(fill="x", pady=2)
        ttk.Button(b, text="Generate telemetry packet",
                   command=lambda: self._bench(lambda bn: bn.generate_telemetry())).pack(fill="x", pady=2)
        ttk.Button(b, text="Encode telemetry frame (bytes + CRC)",
                   command=lambda: self._bench(lambda bn: bn.encode_telemetry())).pack(fill="x", pady=2)
        cmd = Card(left, theme, title="Receive a command", overline="Uplink → decode → validate → execute")
        cmd.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.bench_form = CommandForm(cmd.body, theme)
        self.bench_form.pack(fill="x")
        self.corrupt_var = tk.BooleanVar(value=False)
        Switch(cmd.body, theme, "Corrupt one bit in transit (CRC must catch it)", self.corrupt_var,
               token="error").pack(anchor="w", pady=(theme.pad(1), 0))
        steps = ttk.Frame(cmd.body, style="CardFlat.TFrame")
        steps.pack(fill="x", pady=(theme.pad(1), 0))
        grid_columns(steps, 2)
        for i, (text, fn) in enumerate((("1 · Prepare frame", self._bench_prepare),
                                        ("2 · Decode", lambda: self._bench(lambda bn: bn.decode_command())),
                                        ("3 · Validate", lambda: self._bench(lambda bn: bn.validate_command())),
                                        ("4 · Execute", lambda: self._bench(lambda bn: bn.execute_command())))):
            ttk.Button(steps, text=text, command=fn).grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
        right = Card(paned, theme, title="Result", overline="What the firmware did")
        paned.add(right, weight=3)
        head = ttk.Frame(right.body, style="CardFlat.TFrame")
        head.pack(fill="x")
        self.result_title = ttk.Label(head, text="Choose an operation", style="Card.Heading.TLabel")
        self.result_title.pack(side="left")
        self.result_source = ttk.Button(head, text="View source ›", style="Ghost.TButton", command=self._result_source,
                                        state="disabled")
        self.result_source.pack(side="right")
        self.result_grid = KeyValueGrid(right.body, theme, key_width=12, mono_values=True, wrap=560)
        self.result_grid.pack(fill="x", pady=(theme.pad(1), theme.pad(1)))
        ttk.Label(right.body, text="EXECUTION STEPS", style="Card.Overline.TLabel").pack(anchor="w")
        self.result_steps = ttk.Label(right.body, text="", style="Card.Body.TLabel", justify="left", wraplength=620)
        self.result_steps.pack(anchor="w", fill="x", pady=(2, theme.pad(1)))
        ttk.Label(right.body, text="OUTPUT", style="Card.Overline.TLabel").pack(anchor="w")
        self.result_text = ReadOnlyText(right.body, theme, mono=True, height=14, wrap="none")
        self.result_text.pack(fill="both", expand=True, pady=(2, 0))
        self.bench: Optional[FirmwareBench] = None
        self._last_result: Optional[BenchResult] = None

    def _new_bench(self) -> None:
        self.bench = self.engine.create_bench()
        self.bench_info.configure(text=f"Bench created from live hardware at SIM {format_sim_time(self.bench.time_s)}.")
        self._show_result(BenchResult("Bench ready", "SimulationEngine.create_bench", {"time_s": self.bench.time_s},
                                      "Hardware deep-copied. Boot the bench firmware or run any operation.",
                                      ["copy.deepcopy(engine.hardware)", "new SimulatedHardwareAdapter",
                                       "new EmbeddedController (not booted)"], "obc"))

    def _bench(self, operation) -> None:
        if self.bench is None:
            self._new_bench()
        assert self.bench is not None
        self._show_result(operation(self.bench))

    def _bench_prepare(self) -> None:
        if self.bench is None:
            self._new_bench()
        assert self.bench is not None
        frame = self.bench.prepare_command(self.bench_form.code, self.bench_form.params(), self.corrupt_var.get())
        from communication.protocol import hex_dump

        self._show_result(BenchResult("Prepare command frame", "FirmwareBench.prepare_command",
                                      {"code": self.bench_form.code.value, **self.bench_form.params(),
                                       "corrupted": self.corrupt_var.get()}, hex_dump(frame),
                                      ["Ground builds a COMMAND packet (command_id, code, params)",
                                       "encode_frame(): header + JSON + CRC-16",
                                       "Bit 4 of byte 24 flipped (simulated channel error)" if self.corrupt_var.get()
                                       else "Frame sent unchanged"], "transceiver"))

    def _show_result(self, result: BenchResult) -> None:
        self._last_result = result
        self.result_title.configure(text=("✓  " if result.ok else "✕  ") + result.operation,
                                    style="Card.Heading.TLabel")
        self.result_grid.set([("Function", result.function), ("Inputs", json.dumps(result.inputs, default=str)),
                              ("Component", result.component or "—"), ("Driver", result.driver or "—"),
                              ("Outcome", "success" if result.ok else "failed / rejected")])
        self.result_steps.configure(text="\n".join(result.trace))
        self.result_text.set_text(result.result if isinstance(result.result, str) else pretty_json(result.result))
        self.result_source.configure(state="normal")

    def _result_source(self) -> None:
        if self._last_result is None:
            return
        function = self._last_result.function.split("→")[0].split("/")[0].strip()
        module = {"CommandHandler": "firmware/command_handler.py", "TelemetryEncoder": "firmware/telemetry_encoder.py",
                  "protocol": "communication/protocol.py", "FirmwareBench": "firmware/bench.py",
                  "SimulationEngine": "simulation/engine.py"}.get(function.split(".")[0], "firmware/device_drivers.py")
        if function.startswith("EmbeddedController"):
            module = "firmware/embedded_controller.py"
        self.show_source(module, function.replace("protocol.", ""))

    # -------------------------------------------------------- safety tab
    def _build_safety(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        self.notice(body, "These simplified rules illustrate onboard protection logic. They are not flight-qualified "
                          "spacecraft protection mechanisms.", "error", "EDUCATIONAL RULES").grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, theme.pad(1.25)))
        grid_columns(body, 2)
        limits = Card(body, theme, title="Safety limits", overline="firmware/safety_manager.py › SafetyLimits")
        limits.grid(row=1, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        l = SafetyLimits()
        KeyValueGrid(limits.body, theme, key_width=26, mono_values=True).set([
            ("Payload ON needs SOC ≥", f"{l.payload_min_soc_percent:g} %"),
            ("Enter SAFE mode below SOC", f"{l.safe_mode_entry_soc_percent:g} %"),
            ("Leave SAFE mode needs SOC ≥", f"{l.mode_exit_min_soc_percent:g} %"),
            ("Minimum battery voltage", f"{l.battery_min_voltage_v:g} V"),
            ("Payload temperature range", f"{l.payload_min_temperature_c:g} … {l.payload_max_temperature_c:g} °C"),
        ])
        rules = Card(body, theme, title="What the firmware does", overline="Autonomous protection")
        rules.grid(row=1, column=1, sticky="nsew")
        ttk.Label(rules.body, style="Card.Body.TLabel", justify="left", wraplength=460, text=(
            "•  Every housekeeping cycle, SafetyManager.evaluate() checks the measured state.\n"
            "•  Low energy → enter SAFE mode and switch the payload off — without waiting for the ground.\n"
            "•  Over-temperature → payload off.\n"
            "•  Every command passes SafetyManager.check_command() before execution. The Digital Twin may advise, "
            "but the firmware keeps final authority.\n"
            "•  After every boot the payload switch is forced OFF (safe default).\n"
            "•  A watchdog reset reboots into SAFE mode.")).pack(anchor="w")
        wd = Card(body, theme, title="Hardware watchdog", overline="hardware/onboard_computer.py",
                  subtitle="The main loop must 'kick' the watchdog. If it stops (a hang), the watchdog expires after "
                           "12 s and resets the processor.")
        wd.grid(row=2, column=0, sticky="nsew", padx=(0, theme.pad(1)), pady=(theme.pad(1.25), 0))
        wd_row = ttk.Frame(wd.body, style="CardFlat.TFrame")
        wd_row.pack(fill="x")
        self.safety_gauge = RingGauge(wd_row, theme, "Since last kick", unit="s", size=104, maximum=12, token="success")
        self.safety_gauge.pack(side="left")
        self.wd_grid = KeyValueGrid(wd_row, theme, key_width=16, mono_values=True, wrap=260)
        self.wd_grid.pack(side="left", fill="x", expand=True, padx=(theme.pad(2), 0))
        hang = ttk.Button(wd.body, text="Inject firmware hang", style="Danger.TButton",
                          command=lambda: self.engine.faults.hang_firmware())
        hang.pack(anchor="w", pady=(theme.pad(1), 0))
        Tooltip(hang, theme, "Watch the timer climb to 12 s, the reset, and the reboot into SAFE mode.")
        decisions = Card(body, theme, title="Recent safety-relevant decisions", overline="From the event trace")
        decisions.grid(row=2, column=1, sticky="nsew", pady=(theme.pad(1.25), 0))
        self.decision_table = Table(decisions.body, theme, [("time", "SIM time", 116, "w"), ("event", "Event", 150, "w"),
                                                            ("summary", "Summary", 360, "w")], height=8)
        self.decision_table.pack(fill="both", expand=True)

    def _refresh_safety(self) -> None:
        fw, obc = self.engine.firmware, self.engine.hardware.obc
        since = obc.time_since_kick_s
        self.safety_gauge.set(since, token="error" if fw.hung else ("amber" if since > 6 else "success"))
        self.wd_grid.set([("State", "HUNG — not kicking" if fw.hung else "kicked every step"),
                          ("Timeout", f"{obc.watchdog_timeout_s:g} s"), ("Resets so far", str(obc.reset_count)),
                          ("Last reset reason", fw.last_reset_reason)])
        wanted = {"MODE_CHANGED", "PAYLOAD_SWITCH", "COMMAND_REJECTED", "WATCHDOG_RESET", "FIRMWARE_HUNG",
                  "FIRMWARE_BOOT", "MEASUREMENTS_VALIDATED"}
        events = [e for e in self.engine.bus.history(("FIRMWARE",)) if e.event_type in wanted
                  and (e.event_type != "MEASUREMENTS_VALIDATED" or e.status.value != "OK")][-80:]
        rows = [((format_sim_time(e.sim_time), e.event_type, e.summary),
                 ("error",) if e.status.value == "ERROR" else ("warning",) if e.status.value == "WARNING" else ())
                for e in reversed(events)]
        self.decision_table.set_rows(rows, iids=[str(e.event_id) for e in reversed(events)])

    # ------------------------------------------------------ commands tab
    def _build_commands(self, tab: ttk.Frame) -> None:
        theme = self.theme
        top = Card(tab, theme, title="Command dictionary (ICD)", overline="communication/icd.py",
                   subtitle="The only commands the firmware understands. Anything else is rejected.")
        top.pack(fill="x")
        table = Table(top.body, theme, [("code", "Code", 170, "w"), ("title", "Title", 200, "w"),
                                        ("params", "Parameters", 220, "w"), ("effect", "Expected effect", 380, "w")], height=6)
        rows = []
        for code, d in COMMAND_DICTIONARY.items():
            params = ", ".join(f"{p.name}" + (f" ∈ {{{', '.join(p.choices)}}}" if p.choices else
                                               f" {p.minimum:g}–{p.maximum:g} {p.unit}".rstrip()) for p in d.parameters) or "—"
            rows.append(((code.value, d.title, params, d.effect or "—"), ()))
        table.set_rows(rows)
        table.pack(fill="x")
        hist = Card(tab, theme, title="Onboard command history", overline="CommandHandler.history",
                    subtitle="What actually arrived at the satellite and what the firmware decided.")
        hist.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        self.command_table = Table(hist.body, theme, [
            ("id", "Command id", 100, "w"), ("code", "Code", 150, "w"), ("params", "Params", 150, "w"),
            ("received", "Received", 80, "e"), ("status", "Status", 90, "w"), ("reason", "Reason", 330, "w"),
            ("executed", "Executed", 80, "e")], height=8)
        self.command_table.pack(fill="both", expand=True)

    def _refresh_commands(self) -> None:
        history = list(self.engine.firmware.commands.history)[::-1]
        rows = [((r.command_id, r.code, json.dumps(r.params), f"{r.received_at:.0f}", r.status, r.reason,
                  "" if r.executed_at is None else f"{r.executed_at:.0f}"),
                 ("success",) if r.status == "EXECUTED" else ("error",) if r.status in ("REJECTED", "FAILED") else ())
                for r in history]
        self.command_table.set_rows(rows)

    # -------------------------------------------------------- source tab
    def _build_source(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = Card(paned, theme, title="Firmware modules", overline="firmware/*.py")
        paned.add(left, weight=1)
        self.source_tree = ttk.Treeview(left.body, show="tree", selectmode="browse")
        self.source_tree.pack(fill="both", expand=True)
        index = project_index()
        for path, info in sorted(index.modules.items()):
            if info.package != "firmware" or path.endswith("__init__.py"):
                continue
            node = self.source_tree.insert("", "end", iid=path, text=path.split("/")[-1], open=False)
            for cls in info.classes:
                cnode = self.source_tree.insert(node, "end", iid=f"{path}::{cls.name}", text=f"class {cls.name}")
                for method in cls.methods:
                    self.source_tree.insert(cnode, "end", iid=f"{path}::{method.qualname}", text=method.name + "()")
            for fn in info.functions:
                self.source_tree.insert(node, "end", iid=f"{path}::{fn.qualname}", text=fn.name + "()")
        self.source_tree.bind("<<TreeviewSelect>>", self._tree_selected)
        right = Card(paned, theme, title="", overline="Source")
        paned.add(right, weight=3)
        self.source_title = right.title_label
        self.source_doc = ttk.Label(right.body, text="", style="Card.Small.TLabel", wraplength=700, justify="left")
        self.source_doc.pack(anchor="w", fill="x", pady=(0, theme.pad(1)))
        self.code = CodeView(right.body, theme)
        self.code.pack(fill="both", expand=True)
        self._loaded_module = ""
        self.show_function("firmware/embedded_controller.py", "EmbeddedController.tick")

    def _tree_selected(self, _e: tk.Event) -> None:
        selection = self.source_tree.selection()
        if not selection:
            return
        iid = selection[0]
        module, _, name = iid.partition("::")
        self.show_function(module, name)

    def show_function(self, module: str, name: str) -> None:
        index = project_index()
        info = index.find_function(module, name) if name else None
        target_module = info.module if info else module
        if target_module != self._loaded_module:
            path = index.path_of(target_module)
            if path is None:
                return
            self.code.load(index.source(target_module), path)
            self._loaded_module = target_module
        if self.source_title is not None:
            self.source_title.configure(text=f"{target_module}" + (f"  ›  {info.qualname}" if info else ""))
        if info:
            self.code.show_lines(info.lineno, info.end_lineno, info.qualname)
            self.source_doc.configure(text=f"{info.signature}\n{info.summary}")
        else:
            self.source_doc.configure(text=index.module(target_module).summary if index.module(target_module) else "")

    # ------------------------------------------------------------- hooks
    def refresh(self) -> None:
        tab = self.notebook.index("current")
        if tab == 0:
            self._refresh_flow()
        elif tab == 1:
            self._refresh_drivers()
        elif tab == 3:
            self._refresh_safety()
        elif tab == 4:
            self._refresh_commands()

    def animate(self, dt: float) -> None:
        if self.notebook.index("current") == 0:
            self.pipeline.animate(dt)

    def on_reset(self) -> None:
        self._last_entry = None
        self.pipeline.queue.clear()
        self.bench = None

    def navigate(self, tab: Optional[str] = None, function: Optional[str] = None, module: Optional[str] = None,
                 **_kw) -> None:
        if tab in self.tabs:
            self.notebook.select(self.tabs[tab])
        if function:
            self.notebook.select(self.tabs["source"])
            self.show_function(module or "firmware/embedded_controller.py", function)
