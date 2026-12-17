"""Workspace 04 — Application Software (ground station).

The operator's view. The eight fundamental operations — CONNECT, DETECT, READ,
WRITE, DISPLAY, COLLECT, ANALYSE and CONTROL — each return an explanation of
what happened, which module and function did the work, the route the data
took through the architecture, the result and how errors are handled.

Values are always shown with their provenance: RECEIVED, STALE, ESTIMATED,
FORECAST, INVALID or UNAVAILABLE. The ground station never sees ground truth.
"""

from __future__ import annotations

import json
import math
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from communication.icd import COMMAND_DICTIONARY, TELEMETRY_CHANNELS
from simulation.engine import ArchitectureMode
from simulation.simulation_clock import format_duration, format_sim_time
from software.command_service import LIFECYCLE
from software.ground_station import OperationResult
from ui.fast_canvas import FastCanvas
from ui.charts import LineChart, Series
from ui.command_form import CommandForm
from ui.components import (Card, KeyValueGrid, MetricTile, ReadOnlyText, ScrollFrame, Table, Tooltip, fmt, grid_columns,
                           pretty_json)
from ui.hardware_window import downsample
from ui.premium import Switch, _Animator
from ui.theme import blend
from ui.workspace import WorkspaceWindow

OPERATIONS = (
    ("CONNECT", "Open an application session", "Demonstration token only — not real security."),
    ("DETECT", "Discover subsystems & channels", "What is on board, from the ICD and the last packet."),
    ("READ", "Read the current status", "Through the active architecture: direct or via the twin."),
    ("WRITE", "Request a configuration change", "Validated on the ground, re-validated by firmware."),
    ("DISPLAY", "Present telemetry & health", "Every value carries its provenance."),
    ("COLLECT", "Record telemetry locally", "Bounded memory store, optional SQLite file."),
    ("ANALYSE", "Statistics, trends, thresholds", "Deterministic analytics on collected data."),
    ("CONTROL", "Send a command", "Routed directly or through the Digital Twin."),
)

TILE_CHANNELS = ("BATT_SOC", "BATT_V", "TEMP_OBC", "SOLAR_P", "LOAD_P", "TEMP_BATT")


class RouteCanvas(_Animator, FastCanvas):
    """Draws the route an operation took as connected nodes with a travelling pulse."""

    def __init__(self, parent: tk.Misc, theme, surface: str = "panel") -> None:
        tk.Canvas.__init__(self, parent, height=theme.px(64), highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.surface = theme, surface
        self.route: list[str] = []
        self.ok = True
        self._t = 0.0
        self._pulse: Optional[int] = None
        self.bind("<Configure>", lambda e: self.draw())

    def show(self, route: list[str], ok: bool) -> None:
        self.route, self.ok, self._t = list(route), ok, 0.0
        self.draw()
        self._start_animation()

    def draw(self) -> None:
        theme, p = self.theme, self.theme.p
        self.delete("all")
        if not self.route:
            self.create_text(8, 32, text="Run an operation to see the route its data takes.", anchor="w",
                             fill=p.text3, font=theme.font("small"))
            return
        w = max(self.winfo_width(), 300)
        n = len(self.route)
        gap = (w - 24) / max(1, n)
        self.centers = []
        surface = theme.c(self.surface)
        for i, name in enumerate(self.route):
            cx = 12 + gap * (i + 0.5)
            self.centers.append(cx)
            token = {"Digital Twin": "twin", "Firmware": "blue", "Hardware": "amber"}.get(name, "success" if i == 0 else "text2")
            color = theme.c(token)
            if i:
                self.create_line(self.centers[i - 1] + 9, 22, cx - 9, 22, fill=blend(color, surface, 0.45), width=2,
                                 arrow="last", arrowshape=(7, 8, 3))
            self.create_oval(cx - 8, 14, cx + 8, 30, fill=blend(color, surface, 0.2), outline=color, width=2)
            self.create_text(cx, 46, text=name, fill=p.text2, font=theme.font("caption_bold"), width=gap - 6,
                             justify="center")
        color = theme.c("success" if self.ok else "error")
        self._pulse = self.create_oval(0, 0, 0, 0, fill=color, outline=blend(color, surface, 0.4), width=4)
        self._place()

    def _place(self) -> None:
        if self._pulse is None or not getattr(self, "centers", None):
            return
        span = self.centers[-1] - self.centers[0]
        x = self.centers[0] + span * min(1.0, self._t)
        self.coords(self._pulse, x - 4, 18, x + 4, 26)

    def _tick(self) -> bool:
        self._t += 0.025
        self._place()
        if self._t >= 1.0:
            if self._pulse is not None:
                self.itemconfigure(self._pulse, fill=self.theme.c("success" if self.ok else "error"))
            return False
        return True


class LifecycleStepper(FastCanvas):
    """Eight command lifecycle stages with times; the current stage glows."""

    def __init__(self, parent: tk.Misc, theme, surface: str = "panel") -> None:
        super().__init__(parent, height=theme.px(78), highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.surface = theme, surface
        self.record = None
        self._clock = 0.0
        self.bind("<Configure>", lambda e: self.draw())

    def show(self, record) -> None:
        self.record = record
        self.draw()

    def draw(self) -> None:
        theme, p = self.theme, self.theme.p
        self.delete("all")
        w = max(self.winfo_width(), 400)
        surface = theme.c(self.surface)
        gap = (w - 20) / len(LIFECYCLE)
        record = self.record
        stages = record.stages if record else {}
        failed = record is not None and record.outcome in ("REJECTED", "FAILED", "INVALID", "NOT_SENT")
        reached = [s for s in LIFECYCLE if s in stages]
        last = LIFECYCLE.index(reached[-1]) if reached else -1
        self.dots = []
        for i, stage in enumerate(LIFECYCLE):
            cx = 10 + gap * (i + 0.5)
            done = stage in stages
            color = theme.c("error") if (failed and i == last + 1) else theme.c("success" if done else "text3")
            if i:
                prev_done = LIFECYCLE[i - 1] in stages
                self.create_line(cx - gap + 10, 20, cx - 10, 20, width=3,
                                 fill=theme.c("success") if done and prev_done else blend(p.text3, surface, 0.4))
            dot = self.create_oval(cx - 9, 11, cx + 9, 29, fill=blend(color, surface, 0.25 if done else 0.08),
                                   outline=color, width=2)
            self.dots.append(dot)
            mark = "✓" if done else ("✕" if failed and i == last + 1 else str(i + 1))
            self.create_text(cx, 20, text=mark, fill=color if not done else theme.c("success"),
                             font=theme.font("caption_bold"))
            self.create_text(cx, 44, text=stage.title(), fill=p.text if done else p.text3, font=theme.font("caption_bold"))
            if done:
                self.create_text(cx, 60, text=f"{stages[stage]:.0f} s", fill=p.text3, font=theme.font("caption"))
        self.current = last

    def animate(self, dt: float) -> None:
        if not self.record or self.record.outcome != "PENDING" or not getattr(self, "dots", None):
            return
        nxt = self.current + 1
        if 0 <= nxt < len(self.dots):
            self._clock += dt
            level = 0.15 + 0.35 * (0.5 + 0.5 * math.sin(self._clock * 5))
            self.itemconfigure(self.dots[nxt], fill=blend(self.theme.c("blue"), self.theme.c(self.surface), level),
                               outline=self.theme.c("blue"))


class SoftwareWindow(WorkspaceWindow):
    key = "software"
    number = "04"
    title_text = "Application Software"
    subtitle = ("The ground station: connect, detect, read, write, display, collect, analyse and control — always "
                "through the active architecture, never by looking at the simulated hardware.")
    accent = "success"
    groups = ("SOFTWARE",)

    @property
    def engine(self):
        return self.app.engine

    @property
    def ground(self):
        return self.app.engine.ground

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("console", "Mission console"), ("operations", "Eight operations"),
                           ("commands", "Commands & lifecycle"), ("data", "Data, analysis & export")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self._build_console(self.tabs["console"])
        self._build_operations(self.tabs["operations"])
        self._build_commands(self.tabs["commands"])
        self._build_data(self.tabs["data"])
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh())

    # ----------------------------------------------------------- console
    def _build_console(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        session = ttk.Frame(body, style="Card.TFrame", padding=1)
        session.pack(fill="x")
        inner = ttk.Frame(session, style="CardFlat.TFrame", padding=(theme.pad(2), theme.pad(1.25)))
        inner.pack(fill="x")
        left = ttk.Frame(inner, style="CardFlat.TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="SESSION & DATA ROUTE", style="Card.Overline.TLabel").pack(anchor="w")
        self.session_label = ttk.Label(left, text="", style="Card.Title.TLabel")
        self.session_label.pack(anchor="w")
        self.route_label = ttk.Label(left, text="", style="Card.Small.TLabel", wraplength=640, justify="left")
        self.route_label.pack(anchor="w", fill="x")
        age = ttk.Frame(left, style="CardFlat.TFrame")
        age.pack(fill="x", pady=(theme.pad(0.75), 0))
        ttk.Label(age, text="Telemetry age", style="Card.Caption.TLabel").pack(side="left")
        self.age_bar = ttk.Progressbar(age, maximum=100, length=240)
        self.age_bar.pack(side="left", padx=8)
        self.age_text = ttk.Label(age, text="", style="Card.Caption.TLabel")
        self.age_text.pack(side="left")
        buttons = ttk.Frame(inner, style="CardFlat.TFrame")
        buttons.pack(side="right", anchor="n", before=left, padx=(self.theme.pad(1.5), 0))  # buttons keep their room
        self.connect_button = ttk.Button(buttons, text="Connect", style="Accent.TButton", command=self._toggle_connect)
        self.connect_button.pack(side="left")
        ttk.Button(buttons, text="Read now", command=lambda: self.run_operation("READ")).pack(side="left", padx=(6, 0))
        tiles = ttk.Frame(body, style="App.TFrame")
        tiles.pack(fill="x", pady=(theme.pad(1.25), 0))
        grid_columns(tiles, len(TILE_CHANNELS))
        self.tiles: dict[str, MetricTile] = {}
        for i, channel in enumerate(TILE_CHANNELS):
            d = TELEMETRY_CHANNELS[channel]
            tile = MetricTile(tiles, theme, d.name, d.unit, kind="UNAVAILABLE", decimals=d.decimals, small=True,
                              tooltip=d.description)
            tile.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else theme.pad(1), 0))
            self.tiles[channel] = tile
        mid = ttk.Frame(body, style="App.TFrame")
        mid.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        grid_columns(mid, 3)
        c1 = Card(mid, theme, title="Battery state of charge", overline="As the ground sees it", padding=1.5)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.soc_chart = LineChart(c1.body, theme, y_label="SOC (%)", height=190, min_y_span=2)
        self.soc_chart.pack(fill="both", expand=True)
        c2 = Card(mid, theme, title="Power", overline="Solar generation vs load", padding=1.5)
        c2.grid(row=0, column=1, sticky="nsew", padx=(0, theme.pad(1)))
        self.power_chart = LineChart(c2.body, theme, y_label="Power (W)", height=190, min_y_span=2)
        self.power_chart.pack(fill="both", expand=True)
        c3 = Card(mid, theme, title="Health & alerts", overline="mission_control.health_summary", padding=1.5)
        c3.grid(row=0, column=2, sticky="nsew")
        self.health_label = ttk.Label(c3.body, text="", style="Card.Title.TLabel")
        self.health_label.pack(anchor="w")
        self.health_detail = ttk.Label(c3.body, text="", style="Card.Caption.TLabel", wraplength=320, justify="left")
        self.health_detail.pack(anchor="w", fill="x")
        self.alert_table = Table(c3.body, theme, [("sev", "Severity", 80, "w"), ("ch", "Channel", 90, "w"),
                                                  ("msg", "Alert", 260, "w")], height=6, fixed=("sev", "ch"))
        self.alert_table.pack(fill="both", expand=True, pady=(theme.pad(0.75), 0))
        ttk.Label(body, style="App.Caption.TLabel", wraplength=1100, justify="left", text=(
            "Points are plotted at their on-board sample time. In the Traditional architecture the ground only knows "
            "the last packet; with the Digital Twin, values between packets are the twin's estimates and are labelled "
            "ESTIMATED.")).pack(anchor="w", pady=(theme.pad(0.75), 0))

    def _toggle_connect(self) -> None:
        self.run_operation("DISCONNECT" if self.ground.session.connected else "CONNECT")

    def _refresh_console(self) -> None:
        ground, engine = self.ground, self.engine
        now = engine.time_s
        session = ground.session
        twin_mode = engine.architecture is ArchitectureMode.DIGITAL_TWIN
        self.session_label.configure(
            text=(f"Connected · session {session.session_id}" if session.connected else "Not connected — press Connect"),
            style="Card.Success.TLabel" if session.connected else "Card.Warning.TLabel")
        self.connect_button.configure(text="Disconnect" if session.connected else "Connect")
        self.route_label.configure(text="Route: " + "  →  ".join(ground.route_description()) + (
            ".  The application asks the Digital Twin for observed, estimated and predicted state." if twin_mode else
            ".  The application decodes packets itself and only knows what the last packet said."))
        age = ground.data_age(now)
        stale_s = 6 * 5.0
        self.age_bar.configure(value=0 if age is None else min(100, 100 * age / stale_s))
        self.age_text.configure(text="no data" if age is None else f"{age:.0f} s since sampled on board")
        for value in ground.current_view(now):
            tile = self.tiles.get(value.key)
            if tile:
                tile.set(value.value, value.kind, note=value.note[:48], decimals=value.decimals)
        hist = downsample([h for h in ground.history if h[0] >= now - 3600], 400)
        t = [h[0] for h in hist]
        self.soc_chart.set([Series("SOC", t, [h[2] for h in hist], "success", width=2, unit="%", markers=len(t) < 60)])
        self.power_chart.set([Series("Solar", t, [h[5] for h in hist], "amber", width=2, unit="W"),
                              Series("Load", t, [h[6] for h in hist], "blue", width=2, unit="W")])
        alerts = list(ground.alerts.active.values())
        self.alert_table.set_rows([((a.severity, a.channel, a.message),
                                    ("error",) if a.severity in ("CRITICAL", "ERROR") else ("warning",)) for a in alerts])
        latest = ground.latest_observation()
        values = latest[1] if latest else {}
        from software.mission_control import health_summary

        health = health_summary(values, ground.alerts.active, ground.link_available(),
                                ground.is_fresh(now) and session.connected)
        order = ("ALERT", "CAUTION", "NOMINAL", "UNKNOWN")
        overall = next((level for level in order if level in health.values()), "UNKNOWN")
        if overall == "NOMINAL" and "UNKNOWN" in health.values():
            overall = "PARTIAL"
        detail = "   ".join(f"{name} {state.lower()}" for name, state in health.items())
        self.health_label.configure(text=f"Overall: {overall}", style={
            "NOMINAL": "Card.Success.TLabel", "CAUTION": "Card.Warning.TLabel", "ALERT": "Card.Error.TLabel"}.get(
            overall, "Card.Heading.TLabel"))
        self.health_detail.configure(text=detail)

    # -------------------------------------------------------- operations
    def _build_operations(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left_scroll = ScrollFrame(paned, theme)
        paned.add(left_scroll, weight=2)
        left = left_scroll.interior
        grid_columns(left, 2)
        for i, (name, title, note) in enumerate(OPERATIONS):
            card = ttk.Frame(left, style="Card.TFrame", padding=1)
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, theme.pad(1)), pady=(0, theme.pad(1)))
            inner = ttk.Frame(card, style="CardFlat.TFrame", padding=(theme.pad(1.5), theme.pad(1.1)))
            inner.pack(fill="both", expand=True)
            ttk.Label(inner, text=f"{i + 1:02d}  {name}", style="Card.Overline.TLabel").pack(anchor="w")
            ttk.Label(inner, text=title, style="Card.Heading.TLabel").pack(anchor="w")
            ttk.Label(inner, text=note, style="Card.Caption.TLabel", wraplength=230, justify="left").pack(anchor="w",
                                                                                                         fill="x")
            row = ttk.Frame(inner, style="CardFlat.TFrame")
            row.pack(fill="x", pady=(theme.pad(0.75), 0))
            if name == "WRITE":
                self.write_value = tk.StringVar(value="5")
                ttk.Label(row, text="period", style="Card.Small.TLabel").pack(side="left")
                ttk.Spinbox(row, from_=0, to=120, textvariable=self.write_value, width=5).pack(side="left", padx=4)
                ttk.Label(row, text="s", style="Card.Small.TLabel").pack(side="left")
            if name == "COLLECT":
                self.collect_var = tk.BooleanVar(value=self.ground.store.recording)
                Switch(row, theme, "Recording", self.collect_var, lambda: self.run_operation("COLLECT"),
                       token="success").pack(side="left")
            if name == "CONTROL":
                ttk.Button(row, text="Compose ›", style="Ghost.TButton",
                           command=lambda: self.notebook.select(self.tabs["commands"])).pack(side="right")
            else:
                ttk.Button(row, text="Run", style="Accent.TButton",
                           command=lambda n=name: self.run_operation(n)).pack(side="right")
        result = Card(paned, theme, title="Choose an operation", overline="Operation result")
        paned.add(result, weight=3)
        self.op_title = result.title_label
        self.op_what = ttk.Label(result.body, text="", style="Card.Small.TLabel", wraplength=600, justify="left")
        self.op_what.pack(anchor="w", fill="x")
        ttk.Label(result.body, text="DATA ROUTE", style="Card.Overline.TLabel").pack(anchor="w", pady=(theme.pad(1), 0))
        self.route_canvas = RouteCanvas(result.body, theme)
        self.route_canvas.pack(fill="x")
        self.op_grid = KeyValueGrid(result.body, theme, key_width=15, mono_values=True)
        self.op_grid.pack(fill="x", pady=(theme.pad(1), theme.pad(1)))
        head = ttk.Frame(result.body, style="CardFlat.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="RESULT", style="Card.Overline.TLabel").pack(side="left")
        self.op_source = ttk.Button(head, text="View source ›", style="Ghost.TButton", state="disabled",
                                    command=self._operation_source)
        self.op_source.pack(side="right")
        self.op_text = ReadOnlyText(result.body, theme, mono=True, height=12, wrap="word")
        self.op_text.pack(fill="both", expand=True, pady=(2, 0))
        self._last_op: Optional[OperationResult] = None

    def run_operation(self, name: str) -> None:
        ground, now = self.ground, self.engine.time_s
        if name == "CONNECT":
            result = ground.connect(now)
        elif name == "DISCONNECT":
            result = ground.disconnect(now)
        elif name == "DETECT":
            result = ground.detect(now)
        elif name == "READ":
            result = ground.read(now)
        elif name == "WRITE":
            result = ground.write("sampling_period_s", self.write_value.get(), now)
        elif name == "DISPLAY":
            result = ground.display(now)
        elif name == "COLLECT":
            result = ground.collect(self.collect_var.get(), now)
        elif name == "ANALYSE":
            result = ground.analyse(now)
        else:
            return
        self.show_operation(result)
        self.app.mark_dirty()

    def show_operation(self, result: OperationResult) -> None:
        self._last_op = result
        if self.op_title is not None:
            self.op_title.configure(text=("✓  " if result.ok else "✕  ") + result.operation)
        self.op_what.configure(text=result.what)
        self.route_canvas.show(result.route, result.ok)
        rows = [("Module", result.module), ("Function", result.function),
                ("Inputs", json.dumps(result.inputs, default=str) if result.inputs else "—"),
                ("SIM time", format_sim_time(result.time_s)), ("Outcome", "success" if result.ok else "failed")]
        if result.error:
            rows.append(("Error", result.error))
        if result.error_handling:
            rows.append(("Error handling", result.error_handling))
        self.op_grid.set(rows)
        self.op_text.set_text(pretty_json(result.result) if result.result is not None else "—")
        self.op_source.configure(state="normal")

    def _operation_source(self) -> None:
        if self._last_op:
            self.show_source(self._last_op.module, self._last_op.function.split("/")[0].strip())

    # ---------------------------------------------------------- commands
    def _build_commands(self, tab: ttk.Frame) -> None:
        theme = self.theme
        top = ttk.Frame(tab, style="App.TFrame")
        top.pack(fill="x")
        grid_columns(top, 2)
        compose = Card(top, theme, title="Compose a command", overline="CONTROL",
                       subtitle="Parameters are checked against the ICD on the ground before transmission. Try an "
                                "out-of-range value or enabling the payload at low battery to see who rejects it.")
        compose.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.form = CommandForm(compose.body, theme)
        self.form.pack(fill="x")
        actions = ttk.Frame(compose.body, style="CardFlat.TFrame")
        actions.pack(fill="x", pady=(theme.pad(1), 0))
        ttk.Button(actions, text="Send command", style="Accent.TButton", command=self._send).pack(side="left")
        self.send_note = ttk.Label(actions, text="", style="Card.Small.TLabel", wraplength=360, justify="left")
        self.send_note.pack(side="left", padx=(theme.pad(1), 0))
        life = Card(top, theme, title="Command lifecycle", overline="Selected command",
                    subtitle="REQUESTED → VALIDATED → TRANSMITTED → RECEIVED → ACCEPTED → EXECUTED → ACKNOWLEDGED → "
                             "RECONCILED (telemetry confirms the expected effect).")
        life.grid(row=0, column=1, sticky="nsew")
        self.stepper = LifecycleStepper(life.body, theme)
        self.stepper.pack(fill="x")
        self.cmd_grid = KeyValueGrid(life.body, theme, key_width=12, mono_values=True)
        self.cmd_grid.pack(fill="x", pady=(theme.pad(1), 0))
        hist = Card(tab, theme, title="Command history", overline="CommandService.records")
        hist.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        self.cmd_table = Table(hist.body, theme, [
            ("id", "Command id", 100, "w"), ("code", "Code", 150, "w"), ("params", "Params", 150, "w"),
            ("route", "Route", 110, "w"), ("state", "Stage", 110, "w"), ("outcome", "Outcome", 90, "w"),
            ("reason", "Reason / advisory", 360, "w")], height=8, on_select=self._command_selected)
        self.cmd_table.pack(fill="both", expand=True)
        self._selected_command: Optional[str] = None

    def _send(self) -> None:
        if not self.ground.session.connected:
            self.send_note.configure(text="Not connected — the application refuses to send. CONNECT first.",
                                     style="Card.Warning.TLabel")
            return
        record = self.ground.control(self.form.code, self.form.params(), self.engine.time_s)
        self._selected_command = record.command_id
        self.send_note.configure(text=f"{record.command_id}: {record.state} · {record.outcome}"
                                      + (f" — {record.reason}" if record.reason else ""),
                                 style="Card.Small.TLabel" if record.outcome == "PENDING" else "Card.Warning.TLabel")
        self.app.mark_dirty()
        self._refresh_commands()

    def _command_selected(self, command_id: str) -> None:
        self._selected_command = command_id
        self._refresh_commands()

    def _refresh_commands(self) -> None:
        records = self.ground.commands.records
        rows = []
        for r in reversed(list(records.values())):
            tags = ("success",) if r.outcome == "EXECUTED" else ("error",) if r.outcome in (
                "REJECTED", "FAILED", "INVALID", "NOT_SENT") else ()
            rows.append(((r.command_id, r.code, json.dumps(r.params), r.route, r.state, r.outcome,
                          r.advisory or r.reason or "—"), tags))
        self.cmd_table.set_rows(rows, [r.command_id for r in reversed(list(records.values()))])
        record = records.get(self._selected_command) if self._selected_command else (
            next(reversed(records.values())) if records else None)
        self.stepper.show(record)
        if record:
            definition = next((d for c, d in COMMAND_DICTIONARY.items() if c.value == record.code), None)
            self.cmd_grid.set([("Command", f"{record.command_id} · {record.code}"),
                               ("Expected", definition.effect if definition and definition.effect else "—"),
                               ("Outcome", record.outcome + (f" — {record.reason}" if record.reason else "")),
                               ("Advisory", record.advisory or "—"),
                               ("Result", json.dumps(record.result) if record.result else "—")])
        else:
            self.cmd_grid.set([("", "No commands yet.")])

    # -------------------------------------------------------------- data
    def _build_data(self, tab: ttk.Frame) -> None:
        theme = self.theme
        top = ttk.Frame(tab, style="App.TFrame")
        top.pack(fill="x")
        grid_columns(top, 2)
        export = Card(top, theme, title="Collect & export", overline="software/telemetry_store.py",
                      subtitle="Telemetry is stored in a bounded in-memory history; optionally also in a local SQLite "
                               "file. Exports contain only what the ground received — never ground truth.")
        export.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.store_grid = KeyValueGrid(export.body, theme, key_width=18, mono_values=True)
        self.store_grid.pack(fill="x")
        buttons = ttk.Frame(export.body, style="CardFlat.TFrame")
        buttons.pack(fill="x", pady=(theme.pad(1), 0))
        ttk.Button(buttons, text="Export CSV…", style="Accent.TButton", command=lambda: self._export("csv")).pack(side="left")
        ttk.Button(buttons, text="Export JSON…", command=lambda: self._export("json")).pack(side="left", padx=(6, 0))
        db = ttk.Button(buttons, text="Record to SQLite…", command=self._sqlite)
        db.pack(side="left", padx=(6, 0))
        Tooltip(db, theme, "Also append received telemetry to a local SQLite file of your choice (Python's built-in sqlite3).")
        analysis = Card(top, theme, title="Analysis", overline="ANALYSE · last 360 samples")
        analysis.grid(row=0, column=1, sticky="nsew")
        self.trend_table = Table(analysis.body, theme, [("ch", "Channel", 90, "w"), ("n", "Samples", 70, "e"),
                                                        ("min", "Min", 70, "e"), ("max", "Max", 70, "e"),
                                                        ("mean", "Mean", 70, "e"), ("trend", "Trend / h", 80, "e")],
                                 height=5)
        self.trend_table.pack(fill="x")
        self.analysis_note = ttk.Label(analysis.body, text="", style="Card.Small.TLabel", wraplength=520, justify="left")
        self.analysis_note.pack(anchor="w", pady=(theme.pad(0.75), 0))
        records = Card(tab, theme, title="Received telemetry records", overline="Newest first")
        records.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        self.record_table = Table(records.body, theme, [
            ("seq", "Seq", 60, "e"), ("sampled", "Sampled", 80, "e"), ("received", "Received", 80, "e"),
            ("source", "Source", 110, "w"), ("soc", "SOC %", 70, "e"), ("v", "BATT_V", 70, "e"),
            ("t", "TEMP_OBC", 80, "e"), ("solar", "SOLAR_P", 80, "e"), ("load", "LOAD_P", 80, "e"),
            ("q", "Quality", 160, "w")], height=10)
        self.record_table.pack(fill="both", expand=True)

    def _export(self, kind: str) -> None:
        store = self.ground.store
        path = filedialog.asksaveasfilename(parent=self, title=f"Export telemetry as {kind.upper()}",
                                            defaultextension=f".{kind}", initialfile=f"cubetwin_telemetry.{kind}",
                                            filetypes=[(kind.upper(), f"*.{kind}")])
        if not path:
            return
        try:
            count = store.export_csv(path) if kind == "csv" else store.export_json(path)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
            return
        messagebox.showinfo("Export complete", f"{count} records written to\n{path}", parent=self)

    def _sqlite(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, title="Record telemetry to SQLite", defaultextension=".sqlite",
                                            initialfile="cubetwin_telemetry.sqlite",
                                            filetypes=[("SQLite database", "*.sqlite *.db")])
        if not path:
            return
        try:
            self.ground.store.open_database(path)
        except Exception as exc:  # sqlite3.Error or OSError — show it, never hide it
            messagebox.showerror("SQLite", f"Could not open the database: {exc}", parent=self)

    def _refresh_data(self) -> None:
        store = self.ground.store
        self.store_grid.set([("Recording", "on" if store.recording else "off"),
                             ("Records in memory", f"{len(store.records)} (capacity {store.records.maxlen})"),
                             ("Events stored", str(len(store.events))),
                             ("SQLite rows", str(store.database_row_count()))])
        result = self.ground.analyse(self.engine.time_s) if len(self.ground.history) >= 2 else None
        if result and result.ok:
            trends = result.result["trends"]
            self.trend_table.set_rows([((ch, str(t["samples"]), fmt(t["min"]), fmt(t["max"]), fmt(t["mean"]),
                                         fmt(t["trend_per_hour"], 3)), ()) for ch, t in trends.items()])
            note = f"Net energy over the window: {result.result['net_energy_wh']:+.3f} Wh."
            if "twin_forecast" in result.result:
                f = result.result["twin_forecast"]
                note += f"  Twin forecast: minimum SOC {f['min_soc']} %, energy deficit {f['energy_deficit_wh']} Wh."
            self.analysis_note.configure(text=note)
        records = list(store.records)[-200:][::-1]
        rows = []
        for r in records:
            v = r.values
            bad = [k for k, q in r.qualities.items() if q != "VALID"]
            rows.append(((str(r.sequence), f"{r.sampled_at:.0f}", f"{r.received_at:.0f}", r.source,
                          fmt(v.get("BATT_SOC")), fmt(v.get("BATT_V"), 3), fmt(v.get("TEMP_OBC")),
                          fmt(v.get("SOLAR_P")), fmt(v.get("LOAD_P")), ", ".join(bad) if bad else "all valid"),
                         ("warning",) if bad else ()))
        self.record_table.set_rows(rows)

    # ------------------------------------------------------------- hooks
    def refresh(self) -> None:
        tab = self.notebook.index("current")
        if tab == 0:
            self._refresh_console()
        elif tab == 2:
            self._refresh_commands()
        elif tab == 3:
            self._refresh_data()

    def animate(self, dt: float) -> None:
        if self.notebook.index("current") == 2:
            self.stepper.animate(dt)

    def navigate(self, tab: Optional[str] = None, **_kw) -> None:
        if tab in self.tabs:
            self.notebook.select(self.tabs[tab])
