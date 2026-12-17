"""Workspace 03 — Satellite Digital Twin.

The twin is a *separate* software model of the satellite. It never reads the
simulated hardware; it only receives validated telemetry through the
communication layer and keeps its own engineering models running.

Sections (the five kinds of value a twin engineer must never mix up):

A. Truth      — simulator ground truth, shown for learning only (a real mission cannot see it)
B. Observed   — what the latest telemetry said, with its age
C. Estimated  — the twin's propagated best estimate, with uncertainty
D. Predicted  — forecasts from the twin's models under stated assumptions
E. Comparison — how far each view is from the others, and how good past predictions were
"""

from __future__ import annotations

import copy
import tkinter as tk
from dataclasses import replace
from tkinter import ttk
from typing import Optional

from digital_twin.prediction import IlluminationScenario, PredictionResult, PredictionScenario, TwinModelParameters
from digital_twin.state_synchronization import Freshness
from simulation.engine import ArchitectureMode
from simulation.event_bus import EventStatus, Layer
from simulation.simulation_clock import format_duration, format_sim_time
from ui.charts import LineChart, Series, shade_intervals
from ui.components import (Card, KeyValueGrid, ScrollFrame, Segmented, Table, Tooltip, fmt, grid_columns, kind_tag_values,
                           labeled_scale, set_tag, tag_label)
from ui.hardware_window import downsample
from ui.premium import RingGauge
from ui.workspace import WorkspaceWindow

SECTIONS = (
    ("A", "Truth", "SIMULATED", "Simulator ground truth — not observable by a real mission. Shown only for learning."),
    ("B", "Observed", "RECEIVED", "Latest validated telemetry as received. It is already old when it arrives."),
    ("C", "Estimated", "ESTIMATED", "The twin's best estimate now: models propagated between telemetry, corrected by it."),
    ("D", "Predicted", "FORECAST", "Forecast from the twin's models under the stated scenario assumptions."),
    ("E", "Comparison", "COMPARE", "Differences between views, and how accurate past predictions turned out."),
)


class SectionCard(Card):
    """One of the A–E state sections."""

    def __init__(self, parent: tk.Misc, theme, letter: str, title: str, kind: str, note: str) -> None:
        token, tag_text = ("text2", "DIFFERENCES") if kind == "COMPARE" else (kind_tag_values(kind)[1], kind_tag_values(kind)[0])
        super().__init__(parent, theme, title=f"{letter}  ·  {title}", padding=1.5, accent=token)
        self.tag = tag_label(self.body, theme, tag_text, token)
        self.tag.pack(anchor="w", pady=(0, theme.pad(0.75)))
        self.kind = kind
        self.note_label = ttk.Label(self.body, text=note, style="Card.Caption.TLabel", wraplength=210, justify="left")
        self.note_label.pack(anchor="w", fill="x")
        self.note_label.wrap_managed = True
        self.grid_values = KeyValueGrid(self.body, theme, key_width=13, mono_values=True, wrap=150)
        self.grid_values.pack(fill="x", pady=(theme.pad(1), 0))
        self.body.bind("<Configure>", lambda e: self._wrap(e.width), add="+")

    def _wrap(self, width: int) -> None:
        self.note_label.configure(wraplength=max(140, width - 4))
        self.grid_values.wrap = max(100, width - 120)

    def set_kind(self, kind: str) -> None:
        if kind != self.kind and self.kind != "COMPARE":
            self.kind = kind
            text, token = kind_tag_values(kind)
            set_tag(self.tag, self.theme, text, token)


class DigitalTwinWindow(WorkspaceWindow):
    key = "twin"
    number = "03"
    title_text = "Satellite Digital Twin"
    subtitle = ("A separate model of the satellite, synchronized only through telemetry. Compare truth, observation, "
                "estimate and forecast; tune the models; run isolated what-if analyses.")
    accent = "twin"
    groups = ("TWIN",)

    @property
    def engine(self):
        return self.app.engine

    @property
    def twin(self):
        return self.app.engine.twin

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.bypass_notice = self.notice(parent, "Traditional architecture is active: the Digital Twin is bypassed and "
                                                 "receives no telemetry. Switch to the Digital Twin architecture to put it "
                                                 "in the data path (it starts unsynchronized).", "amber", "TWIN BYPASSED")
        self.bypass_button = ttk.Button(self.bypass_notice, text="Switch to Digital Twin", style="Twin.TButton",
                                        command=lambda: self.app.set_architecture(ArchitectureMode.DIGITAL_TWIN))
        self.bypass_button.pack(side="right", padx=8, pady=4)
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("state", "Twin state  A–E"), ("whatif", "Prediction & what-if"), ("anomalies", "Anomalies"),
                           ("validation", "Validation & reconciliation"), ("model", "Model parameters")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self.whatif_params = copy.deepcopy(self.twin.params)
        self.scenario = PredictionScenario()
        self._build_state(self.tabs["state"])
        self._build_whatif(self.tabs["whatif"])
        self._build_anomalies(self.tabs["anomalies"])
        self._build_validation(self.tabs["validation"])
        self._build_model(self.tabs["model"])
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh())

    # ------------------------------------------------------------ state
    def _build_state(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        status = ttk.Frame(body, style="Card.TFrame", padding=1)
        status.pack(fill="x", pady=(0, theme.pad(1.25)))
        inner = ttk.Frame(status, style="CardFlat.TFrame", padding=(theme.pad(2), theme.pad(1.25)))
        inner.pack(fill="x")
        self.sync_gauge = RingGauge(inner, theme, "Estimated SOC", size=96, token="twin")
        self.sync_gauge.pack(side="left")
        Tooltip(self.sync_gauge, theme, "Teal arc: estimate. Wider pale band: ± uncertainty.")
        self.temp_gauge = RingGauge(inner, theme, "Estimated temp.", unit="°C", size=96, minimum=-40, maximum=60,
                                    token="twin")
        self.temp_gauge.pack(side="left", padx=(theme.pad(1.5), 0))
        info = ttk.Frame(inner, style="CardFlat.TFrame")
        info.pack(side="left", fill="both", expand=True, padx=(theme.pad(2.5), 0))
        ttk.Label(info, text="SYNCHRONIZATION", style="Card.Overline.TLabel").pack(anchor="w")
        self.sync_label = ttk.Label(info, text="—", style="Card.Title.TLabel")
        self.sync_label.pack(anchor="w")
        self.sync_detail = ttk.Label(info, text="", style="Card.Small.TLabel", wraplength=560, justify="left")
        self.sync_detail.pack(anchor="w", fill="x")
        fresh = ttk.Frame(info, style="CardFlat.TFrame")
        fresh.pack(fill="x", pady=(theme.pad(1), 0))
        ttk.Label(fresh, text="Data age", style="Card.Caption.TLabel").pack(side="left")
        self.age_bar = ttk.Progressbar(fresh, maximum=100, length=260)
        self.age_bar.pack(side="left", padx=(8, 8))
        self.age_label = ttk.Label(fresh, text="", style="Card.Caption.TLabel")
        self.age_label.pack(side="left")
        cards = ttk.Frame(body, style="App.TFrame")
        cards.pack(fill="x")
        grid_columns(cards, 5)
        self.sections: dict[str, SectionCard] = {}
        for i, (letter, title, kind, note) in enumerate(SECTIONS):
            card = SectionCard(cards, theme, letter, title, kind, note)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else theme.pad(1), 0))
            self.sections[letter] = card
        charts = ttk.Frame(body, style="App.TFrame")
        charts.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        grid_columns(charts, 2)
        c1 = Card(charts, theme, title="Battery state of charge — four views", overline="Truth · observed · estimate · forecast",
                  padding=1.5)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.soc_chart = LineChart(c1.body, theme, y_label="SOC (%)", height=240, min_y_span=2)
        self.soc_chart.pack(fill="both", expand=True)
        c2 = Card(charts, theme, title="Temperature — four views", overline="Truth · observed · estimate · forecast",
                  padding=1.5)
        c2.grid(row=0, column=1, sticky="nsew")
        self.temp_chart = LineChart(c2.body, theme, y_label="Temperature (°C)", height=240, min_y_span=2)
        self.temp_chart.pack(fill="both", expand=True)
        ttk.Label(body, style="App.Caption.TLabel", wraplength=1000, justify="left", text="Solid silver = ground truth · blue dots = received telemetry "
                  "(plotted at their on-board sample time) · teal = twin estimate with ± uncertainty band · dashed violet "
                  "= forecast · shaded = eclipse.").pack(anchor="w", pady=(theme.pad(0.75), 0))

    def _refresh_state(self) -> None:
        engine, twin = self.engine, self.twin
        now = engine.time_s
        snap = engine.truth_history[-1]
        est, obs = twin.estimate, twin.sync.latest
        status = twin.sync.status(now)
        freshness = twin.sync.freshness(now)
        age = twin.sync.age(now)
        stale_s = twin.sync.stale_threshold_s()
        self.sync_label.configure(text=status.value, style={"Synchronized": "Card.Twin.TLabel"}.get(
            status.value, "Card.Warning.TLabel" if status.value != "Not synchronized" else "Card.Title.TLabel"))
        self.sync_detail.configure(text=(
            f"{twin.telemetry_ingested} packets ingested · {twin.sync.late_packets} late packets kept in history only · "
            f"fresh ≤ {twin.sync.fresh_threshold_s():.0f} s, stale > {stale_s:.0f} s "
            f"({twin.sync.sampling_period_s:g} s sampling period). "
            + ("Estimate basis: " + est.basis if est else "Waiting for the first telemetry packet.")))
        self.age_bar.configure(value=0 if age is None else min(100, 100 * age / stale_s),
                               style="Amber.Horizontal.TProgressbar" if freshness is Freshness.AGING else
                               "Error.Horizontal.TProgressbar" if freshness is Freshness.STALE else "TProgressbar")
        self.age_label.configure(text="no data" if age is None else f"{age:.0f} s since sampled on board · {freshness.value}")
        if est:
            self.sync_gauge.set(est.soc_percent, band=est.soc_uncertainty_percent, token="twin")
            self.temp_gauge.set(est.temperature_c, band=est.temperature_uncertainty_c, token="twin")
        else:
            self.sync_gauge.set(None)
            self.temp_gauge.set(None)
        # A — truth
        self.sections["A"].grid_values.set([
            ("SOC", f"{snap.battery_soc_percent:.2f} %"), ("Temperature", f"{snap.temperature_c:.2f} °C"),
            ("Solar", f"{snap.solar_power_w:.2f} W"), ("Load", f"{snap.consumed_power_w:.2f} W"),
            ("Payload", snap.payload_state), ("Sunlight", "yes" if snap.in_sunlight else "no (eclipse)")])
        # B — observed
        if obs:
            obs_temp = twin._observed_temperature(obs)
            self.sections["B"].set_kind("STALE" if freshness is Freshness.STALE else "RECEIVED")
            self.sections["B"].grid_values.set([
                ("SOC", fmt(obs.value("BATT_SOC"), 2, "%")), ("Temperature", fmt(obs_temp, 2, "°C")),
                ("Solar", fmt(obs.value("SOLAR_P"), 2, "W")), ("Load", fmt(obs.value("LOAD_P"), 2, "W")),
                ("Payload", str(obs.status.get("payload_state", "—"))), ("Sequence", f"#{obs.sequence}"),
                ("Sampled", f"SIM {format_sim_time(obs.sampled_at)}"), ("Quality", obs.quality_summary)])
        else:
            self.sections["B"].set_kind("UNAVAILABLE")
            self.sections["B"].grid_values.set([("Status", "no telemetry received yet")])
        # C — estimated
        if est:
            self.sections["C"].grid_values.set([
                ("SOC", f"{est.soc_percent:.2f} ± {est.soc_uncertainty_percent:.2f} %"),
                ("Temperature", f"{est.temperature_c:.2f} ± {est.temperature_uncertainty_c:.2f} °C"),
                ("Voltage", f"{est.battery_voltage_v:.3f} V"), ("Net power", f"{est.net_power_w:+.2f} W"),
                ("Sunlit", "yes" if est.sunlit else "no"), ("Mode", est.mode), ("Payload", est.payload_state),
                ("Basis", "telemetry-driven" if "telemetry" in est.basis else "model-only")])
        else:
            self.sections["C"].grid_values.set([("Status", "not initialised")])
        # D — predicted
        pred = twin.last_prediction
        if pred:
            ttt = pred.time_to_threshold_s
            e = pred.eclipse
            self.sections["D"].grid_values.set([
                ("Horizon", format_duration(pred.times[-1] - pred.times[0])), ("Min SOC", f"{pred.min_soc:.2f} %"),
                ("Final SOC", f"{pred.final_soc:.2f} %"),
                (f"To {pred.threshold_percent:.0f} %", "not reached" if ttt is None else format_duration(ttt)),
                ("Eclipse DoD", fmt(e.depth_of_discharge_percent, 2, "%")),
                ("Temp range", f"{pred.min_temperature:.1f} … {pred.max_temperature:.1f} °C"),
                ("Energy deficit", f"{pred.energy_deficit_wh:.2f} Wh")])
        else:
            self.sections["D"].grid_values.set([("Status", "needs a synchronized estimate")])
        # E — comparison
        rows: list[tuple[str, str]] = []
        if est:
            rows.append(("Est − truth", f"{est.soc_percent - snap.battery_soc_percent:+.3f} % SOC"))
            rows.append(("", f"{est.temperature_c - snap.temperature_c:+.2f} °C"))
        if obs and obs.value("BATT_SOC") is not None:
            truth_then = engine.truth_at(obs.sampled_at)
            if truth_then:
                rows.append(("Obs − truth*", f"{obs.value('BATT_SOC') - truth_then.battery_soc_percent:+.3f} % SOC"))
            if est:
                rows.append(("Est − obs", f"{est.soc_percent - obs.value('BATT_SOC'):+.3f} % SOC"))
        validated = [r for r in twin.validator.records if r.status == "VALIDATED" and r.soc_error is not None]
        if validated:
            mae = sum(abs(r.soc_error) for r in validated) / len(validated)
            rows.append(("Forecast MAE", f"{mae:.3f} % ({len(validated)} checks)"))
            rows.append(("Last check", f"{validated[-1].soc_error:+.3f} %"))
        rows.append(("Anomalies", str(len(twin.detector.active)) + " active"))
        self.sections["E"].grid_values.set(rows if rows else [("Status", "nothing to compare yet")])
        self._refresh_state_charts()

    def _refresh_state_charts(self) -> None:
        engine, twin = self.engine, self.twin
        window_s = 3600.0
        now = engine.time_s
        truth = downsample([s for s in list(engine.truth_history)[-int(window_s / max(0.1, engine.clock.timestep_s)):]], 400)
        times = [s.time_s for s in truth]
        shades = shade_intervals(times, [not s.in_sunlight for s in truth])
        hist = downsample([h for h in twin.history if h[0] >= now - window_s], 400)
        observations = [o for o in twin.sync.history if o.sampled_at >= now - window_s][-300:]
        est_t = [h[0] for h in hist]
        soc_series = [Series("Truth", times, [s.battery_soc_percent for s in truth], "truth", width=1.5, unit="%")]
        temp_series = [Series("Truth", times, [s.temperature_c for s in truth], "truth", width=1.5, unit="°C")]
        if hist:
            soc_series.append(Series("Estimate", est_t, [h[2] for h in hist], "twin", width=2, unit="%",
                                     band=([h[2] - h[5] for h in hist], [h[2] + h[5] for h in hist])))
            temp_series.append(Series("Estimate", est_t, [h[4] for h in hist], "twin", width=2, unit="°C"))
        if observations:
            soc_series.append(Series("Observed", [o.sampled_at for o in observations],
                                     [o.value("BATT_SOC") for o in observations], "blue", width=0, markers=True, unit="%"))
            temp_series.append(Series("Observed", [o.sampled_at for o in observations],
                                      [twin._observed_temperature(o) for o in observations], "blue", width=0, markers=True,
                                      unit="°C"))
        pred = twin.last_prediction
        if pred:
            soc_series.append(Series("Forecast", pred.times, pred.soc, "violet", width=1.6, dash=(6, 4), unit="%"))
            temp_series.append(Series("Forecast", pred.times, pred.temperature, "violet", width=1.6, dash=(6, 4), unit="°C"))
            shades = shades + shade_intervals(pred.times, [not s for s in pred.sunlit])
        self.soc_chart.set(soc_series, shades)
        self.temp_chart.set(temp_series, shades)

    # ------------------------------------------------------------- what-if
    def _build_whatif(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        controls_scroll = ScrollFrame(paned, theme)
        paned.add(controls_scroll, weight=2)
        controls = controls_scroll.interior
        sc = Card(controls, theme, title="Scenario", overline="Assumptions",
                  subtitle="What-if runs use a deep copy of the twin's state and parameters. Neither the twin nor the "
                           "satellite is changed.")
        sc.pack(fill="x")
        b = sc.body
        ttk.Label(b, text="Future illumination", style="Card.Small.TLabel").pack(anchor="w")
        self.illum_box = ttk.Combobox(b, values=[s.value for s in IlluminationScenario], state="readonly")
        self.illum_box.set(IlluminationScenario.ORBIT_SCHEDULE.value)
        self.illum_box.pack(fill="x", pady=(2, theme.pad(1)))
        self.illum_box.bind("<<ComboboxSelected>>", lambda e: self.run_whatif())
        ttk.Label(b, text="Payload", style="Card.Small.TLabel").pack(anchor="w")
        self.payload_seg = Segmented(b, theme, [("keep", "Keep current"), ("on", "ON"), ("off", "OFF")],
                                     lambda v: self.run_whatif(), "on", surface="CardFlat")
        self.payload_seg.pack(anchor="w", pady=(2, theme.pad(1.25)))
        self.horizon = labeled_scale(b, theme, "Horizon", "min", 10, 300, 90, lambda v: self.run_whatif(), 5)[1]
        self.extra = labeled_scale(b, theme, "Additional load", "W", 0, 10, 0, lambda v: self.run_whatif(), 0.5, 1)[1]
        self.threshold = labeled_scale(b, theme, "SOC threshold", "%", 5, 80, 30, lambda v: self.run_whatif(), 1)[1]
        self.start_soc = labeled_scale(b, theme, "Start SOC (0 = use the twin's estimate)", "%", 0, 100, 0,
                                       lambda v: self.run_whatif(), 1,
                                       tooltip="Lets you explore before the twin is synchronized.")[1]
        pc = Card(controls, theme, title="Model parameters for this run", overline="Copy of the twin's parameters")
        pc.pack(fill="x", pady=(theme.pad(1.25), 0))
        p = self.whatif_params
        self.param_vars = {
            "solar": labeled_scale(pc.body, theme, "Solar generation in sunlight", "W", 0, 25, p.solar_generation_w,
                                   lambda v: self._set_param("solar_generation_w", v), 0.1, 1)[1],
            "base": labeled_scale(pc.body, theme, "Base consumption", "W", 0.5, 10, p.base_consumption_w,
                                  lambda v: self._set_param("base_consumption_w", v), 0.1, 1)[1],
            "payload": labeled_scale(pc.body, theme, "Payload active consumption", "W", 0, 15, p.payload_consumption_w,
                                     lambda v: self._set_param("payload_consumption_w", v), 0.1, 1)[1],
            "capacity": labeled_scale(pc.body, theme, "Battery capacity", "Wh", 5, 80, p.battery.capacity_wh,
                                      lambda v: self._set_battery("capacity_wh", v), 0.5, 1)[1],
        }
        buttons = ttk.Frame(pc.body, style="CardFlat.TFrame")
        buttons.pack(fill="x", pady=(theme.pad(0.5), 0))
        ttk.Button(buttons, text="Run what-if", style="Twin.TButton", command=self.run_whatif).pack(side="left")
        ttk.Button(buttons, text="Reset to twin parameters", command=self._reset_params).pack(side="left", padx=(6, 0))
        apply = ttk.Button(buttons, text="Use in twin", command=self._apply_params)
        apply.pack(side="left", padx=(6, 0))
        Tooltip(apply, theme, "Copy these model parameters into the running twin (calibration). The satellite is not "
                              "affected — only the twin's models.")
        right = Card(paned, theme, title="What-if result", overline="Baseline vs scenario")
        paned.add(right, weight=3)
        self.whatif_chart = LineChart(right.body, theme, y_label="SOC (%)", height=260, min_y_span=5,
                                      x_label="Time from now (min)")
        self.whatif_chart.pack(fill="both", expand=True)
        metrics = ttk.Frame(right.body, style="CardFlat.TFrame")
        metrics.pack(fill="x", pady=(theme.pad(1), 0))
        grid_columns(metrics, 2)
        self.whatif_grid = KeyValueGrid(metrics, theme, key_width=20, mono_values=True, wrap=260)
        self.whatif_grid.grid(row=0, column=0, sticky="nw")
        self.assumption_label = ttk.Label(metrics, text="", style="Card.Caption.TLabel", wraplength=360, justify="left")
        self.assumption_label.grid(row=0, column=1, sticky="nw", padx=(theme.pad(2), 0))

    def _set_param(self, name: str, value: float) -> None:
        setattr(self.whatif_params, name, float(value))
        self.run_whatif()

    def _set_battery(self, name: str, value: float) -> None:
        setattr(self.whatif_params.battery, name, float(value))
        self.run_whatif()

    def _reset_params(self) -> None:
        self.whatif_params = copy.deepcopy(self.twin.params)
        p = self.whatif_params
        self.param_vars["solar"].set(p.solar_generation_w)
        self.param_vars["base"].set(p.base_consumption_w)
        self.param_vars["payload"].set(p.payload_consumption_w)
        self.param_vars["capacity"].set(p.battery.capacity_wh)
        self.run_whatif()

    def _apply_params(self) -> None:
        self.twin.params = copy.deepcopy(self.whatif_params)
        self.engine.bus.publish(Layer.TWIN, "digital_twin/satellite_twin.py", "SatelliteTwin.params", "MODEL_UPDATED",
                                f"Twin model parameters updated by the engineer (solar {self.twin.params.solar_generation_w:.1f} W, "
                                f"base load {self.twin.params.base_consumption_w:.1f} W)", EventStatus.OK)

    def _scenario(self) -> PredictionScenario:
        illum = next(s for s in IlluminationScenario if s.value == self.illum_box.get())
        payload = {"keep": None, "on": True, "off": False}[self.payload_seg.value or "keep"]
        return PredictionScenario(horizon_s=round(self.horizon.get()) * 60.0, step_s=30.0, illumination=illum,
                                  payload_on=payload, additional_load_w=round(self.extra.get() * 2) / 2,
                                  soc_threshold_percent=float(round(self.threshold.get())))

    def run_whatif(self) -> None:
        scenario = self._scenario()
        start = round(self.start_soc.get())
        start_soc = None if start <= 0 else float(start)
        twin = self.twin
        if twin.estimate is None and start_soc is None:
            start_soc = 70.0
        baseline = twin.what_if(twin.params, replace(scenario, payload_on=None, additional_load_w=0.0), start_soc)
        result = twin.what_if(self.whatif_params, scenario, start_soc)
        self._show_whatif(baseline, result, scenario)

    def _show_whatif(self, baseline: PredictionResult, result: PredictionResult, scenario: PredictionScenario) -> None:
        t0 = result.times[0]
        rel = [t - t0 for t in result.times]
        rel_b = [t - t0 for t in baseline.times]
        threshold = scenario.soc_threshold_percent
        self.whatif_chart.set([
            Series("Baseline (twin model, current plan)", rel_b, baseline.soc, "violet", width=1.6, dash=(6, 4), unit="%"),
            Series("What-if", rel, result.soc, "amber", width=2.2, unit="%"),
            Series(f"Threshold {threshold:.0f} %", [rel[0], rel[-1]], [threshold, threshold], "error", width=1, dash=(2, 3),
                   unit="%"),
        ], shade_intervals(rel, [not s for s in result.sunlit]))
        ttt = result.time_to_threshold_s
        e = result.eclipse
        self.whatif_grid.set([
            ("Minimum SOC", f"{result.min_soc:.2f} %  (baseline {baseline.min_soc:.2f} %)"),
            ("Final SOC", f"{result.final_soc:.2f} %"),
            (f"Time to {threshold:.0f} %", "not reached in horizon" if ttt is None else format_duration(ttt)),
            ("Energy deficit", f"{result.energy_deficit_wh:.2f} Wh"),
            ("Next eclipse DoD", fmt(e.depth_of_discharge_percent, 2, "%")),
            ("Temperature range", f"{result.min_temperature:.1f} … {result.max_temperature:.1f} °C"),
            ("Verdict", "✓ stays above threshold" if ttt is None else "⚠ crosses the threshold"),
        ])
        self.assumption_label.configure(text="ASSUMPTIONS\n" + "\n".join(f"• {a}" for a in result.assumptions)
                                        + "\n\nLIMITATIONS\n" + "\n".join(f"• {l}" for l in result.limitations[:4]))

    # ----------------------------------------------------------- anomalies
    def _build_anomalies(self, tab: ttk.Frame) -> None:
        theme = self.theme
        active = Card(tab, theme, title="Active anomalies", overline="AnomalyDetector.active",
                      subtitle="Deterministic, explainable rules comparing telemetry with the twin's expectations.")
        active.pack(fill="x")
        cols = [("id", "#", 40, "e"), ("category", "Category", 110, "w"), ("severity", "Severity", 90, "w"),
                ("channel", "Channel", 100, "w"), ("title", "Anomaly", 300, "w"), ("since", "Since", 90, "e"),
                ("residual", "Residual", 90, "e")]
        self.active_table = Table(active.body, theme, cols, height=5, on_select=self._anomaly_selected)
        self.active_table.pack(fill="x")
        detail = Card(tab, theme, title="Explanation", overline="Selected anomaly")
        detail.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.anomaly_detail = KeyValueGrid(detail.body, theme, key_width=14, wrap=760)
        self.anomaly_detail.pack(fill="x")
        self.anomaly_detail.set([("", "Select an anomaly. Try: Hardware → Environment & faults → stuck TEMP_OBC sensor, "
                                      "an additional load, or disconnect the link in the Communication Explorer.")])
        log = Card(tab, theme, title="Anomaly log", overline="Raised and cleared")
        log.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        self.log_table = Table(log.body, theme, cols + [("cleared", "Cleared", 90, "e")], height=6,
                               on_select=self._anomaly_selected)
        self.log_table.pack(fill="both", expand=True)
        t = self.twin.detector.thresholds
        ttk.Label(log.body, style="Card.Caption.TLabel", wraplength=900, justify="left", text=(
            f"Rules: invalid/missing channel · redundant temperatures disagree > {t.temperature_disagreement_c:g} °C · "
            f"stuck sensor ({t.stuck_samples} identical samples while its physics says it must change) · "
            f"load residual > {t.load_residual_w:g} W for {t.persistence_samples} samples · SOC model divergence "
            f"> {t.soc_residual_percent:g} % · thermal divergence > {t.thermal_residual_c:g} °C · stale telemetry.")).pack(
            anchor="w", pady=(theme.pad(1), 0))

    def _anomaly_row(self, a, with_cleared: bool = False) -> tuple:
        values = [str(a.anomaly_id), a.category, a.severity, a.channel, a.title, f"{a.first_detected:.0f}",
                  "—" if a.residual is None else f"{a.residual:+.3f}"]
        if with_cleared:
            values.append("active" if a.active else f"{a.resolved_at:.0f}")
        tags = ("error",) if a.severity == "CRITICAL" and a.active else ("warning",) if a.active else ("text2",)
        return tuple(values), tags

    def _anomaly_selected(self, iid: str) -> None:
        for a in list(self.twin.detector.log):
            if str(a.anomaly_id) == iid:
                self.anomaly_detail.set([
                    ("Anomaly", f"#{a.anomaly_id} {a.title}"), ("Category", f"{a.category} · {a.severity}"),
                    ("Explanation", a.description), ("Observed", fmt(a.observed, 3)), ("Expected", fmt(a.expected, 3)),
                    ("Residual", fmt(a.residual, 3)), ("Threshold", fmt(a.threshold, 3)),
                    ("Detected", f"SIM {format_sim_time(a.first_detected)}"),
                    ("Status", "active" if a.active else f"cleared at SIM {format_sim_time(a.resolved_at or 0)}")])

    def _refresh_anomalies(self) -> None:
        detector = self.twin.detector
        active = list(detector.active.values())
        self.active_table.set_rows([self._anomaly_row(a) for a in active], [str(a.anomaly_id) for a in active])
        log = list(detector.log)[::-1]
        self.log_table.set_rows([self._anomaly_row(a, True) for a in log], [str(a.anomaly_id) for a in log])

    # ---------------------------------------------------------- validation
    def _build_validation(self, tab: ttk.Frame) -> None:
        theme = self.theme
        top = ttk.Frame(tab, style="App.TFrame")
        top.pack(fill="both", expand=True)
        grid_columns(top, 2)
        top.rowconfigure(0, weight=1)
        v = Card(top, theme, title="Prediction validation", overline="PredictionValidator",
                 subtitle="Every 2 minutes the twin stores a 10-minute forecast and scores it when telemetry sampled at "
                          "the target time arrives. This is how a twin earns trust.")
        v.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.validation_chart = LineChart(v.body, theme, y_label="SOC error (%)", height=170, min_y_span=0.2)
        self.validation_chart.pack(fill="x")
        self.validation_table = Table(v.body, theme, [
            ("made", "Made", 70, "e"), ("target", "Target", 70, "e"), ("matched", "Matched", 70, "e"),
            ("pred", "Pred. SOC", 85, "e"), ("obs", "Obs. SOC", 85, "e"), ("err", "Error", 75, "e"),
            ("status", "Status", 90, "w")], height=7)
        self.validation_table.pack(fill="both", expand=True, pady=(theme.pad(1), 0))
        r = Card(top, theme, title="Reconciliation after communication gaps", overline="SatelliteTwin.reconciliations",
                 subtitle="When telemetry returns after a stale period, the twin compares what its models predicted with "
                          "what actually happened, then corrects.")
        r.grid(row=0, column=1, sticky="nsew")
        self.recon_table = Table(r.body, theme, [("time", "Time", 80, "e"), ("gap", "Gap", 80, "e"),
                                                 ("model", "Model SOC", 90, "e"), ("obs", "Observed SOC", 100, "e"),
                                                 ("err", "Error", 80, "e")], height=5)
        self.recon_table.pack(fill="x")
        ttk.Label(r.body, text="COMMANDS ROUTED THROUGH THE TWIN", style="Card.Overline.TLabel").pack(
            anchor="w", pady=(theme.pad(1.5), 2))
        self.twin_cmd_table = Table(r.body, theme, [("id", "Command", 90, "w"), ("code", "Code", 130, "w"),
                                                    ("ack", "ACK", 90, "w"), ("rec", "Reconciled", 85, "e"),
                                                    ("adv", "Advisory", 260, "w")], height=6)
        self.twin_cmd_table.pack(fill="both", expand=True)

    def _refresh_validation(self) -> None:
        twin = self.twin
        records = list(twin.validator.records)
        rows = [((f"{r.made_at:.0f}", f"{r.target_time:.0f}", "—" if r.matched_time is None else f"{r.matched_time:.0f}",
                  fmt(r.predicted_soc, 3), fmt(r.observed_soc, 3), "—" if r.soc_error is None else f"{r.soc_error:+.3f}",
                  r.status), ("success",) if r.status == "VALIDATED" else ("text3",) if r.status == "EXPIRED" else ())
                for r in reversed(records)]
        self.validation_table.set_rows(rows)
        done = [r for r in records if r.status == "VALIDATED" and r.soc_error is not None]
        self.validation_chart.set([Series("SOC forecast error (observed − predicted)", [r.matched_time for r in done],
                                          [r.soc_error for r in done], "twin", markers=True, unit="%"),
                                   Series("zero", [r.matched_time for r in done][:1] + [r.matched_time for r in done][-1:],
                                          [0.0, 0.0][:min(2, len(done))], "text3", width=1, dash=(2, 3))])
        recs = list(twin.reconciliations)[::-1]
        self.recon_table.set_rows([((f"{x.time_s:.0f}", format_duration(x.gap_s), f"{x.model_soc:.2f}",
                                     fmt(x.observed_soc, 2), "—" if x.soc_error is None else f"{x.soc_error:+.2f} %"), ())
                                   for x in recs])
        cmds = list(twin.commands.values())[::-1]
        self.twin_cmd_table.set_rows([((c.command_id, c.code, c.ack_status or "pending",
                                        "—" if c.reconciled_at is None else f"{c.reconciled_at:.0f}", c.advisory or "—"),
                                       ("warning",) if c.advisory else ()) for c in cmds])

    # -------------------------------------------------------------- model
    def _build_model(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        grid_columns(body, 2)
        est = Card(body, theme, title="State estimator", overline="Observer gains",
                   subtitle="estimate ← estimate + K · (observation − model prediction at the sample time). "
                            "K = 1 trusts telemetry fully; K = 0 ignores it.")
        est.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        labeled_scale(est.body, theme, "SOC correction gain K", "", 0, 1, self.twin.soc_gain,
                      lambda v: self._set_twin("soc_gain", v), 0.05, 2)
        labeled_scale(est.body, theme, "Temperature correction gain K", "", 0, 1, self.twin.temperature_gain,
                      lambda v: self._set_twin("temperature_gain", v), 0.05, 2)
        labeled_scale(est.body, theme, "SOC uncertainty growth when stale", "%/h", 0, 10,
                      self.twin.uncertainty_growth_soc_per_hour,
                      lambda v: self._set_twin("uncertainty_growth_soc_per_hour", v), 0.5, 1)
        models = Card(body, theme, title="Engineering models", overline="digital_twin/*.py")
        models.grid(row=0, column=1, sticky="nsew")
        self.model_grid = KeyValueGrid(models.body, theme, key_width=26, mono_values=True, wrap=300)
        self.model_grid.pack(fill="x")
        links = ttk.Frame(models.body, style="CardFlat.TFrame")
        links.pack(fill="x", pady=(theme.pad(1), 0))
        for text, module, function in (("Battery model", "digital_twin/battery_model.py", "propagate_soc"),
                                       ("Thermal model", "digital_twin/thermal_model.py", "propagate_temperature"),
                                       ("Prediction", "digital_twin/prediction.py", "predict"),
                                       ("Synchronization", "digital_twin/state_synchronization.py", "StateSynchronizer.apply")):
            ttk.Button(links, text=f"{text} ›", style="Ghost.TButton",
                       command=lambda m=module, f=function: self.show_source(m, f)).pack(side="left")
        why = Card(body, theme, title="Twin, model or shadow?", overline="Concepts")
        why.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(theme.pad(1.25), 0))
        ttk.Label(why.body, style="Card.Body.TLabel", wraplength=980, justify="left", text=(
            "A simulation model on its own runs without data from the real asset. A digital shadow follows the asset "
            "one-way (data in, nothing out). A Digital Twin is synchronized with its asset, keeps its own models running "
            "between updates, estimates states it cannot measure, predicts, detects anomalies and feeds decisions back "
            "(here: command advisories). In this lab the twin never reads the simulated hardware — only telemetry — "
            "and the firmware keeps the final say on every command.")).pack(anchor="w")

    def _set_twin(self, attribute: str, value: float) -> None:
        setattr(self.twin, attribute, float(value))
        self.engine.bus.publish(Layer.TWIN, "digital_twin/satellite_twin.py", "SatelliteTwin", "MODEL_UPDATED",
                                f"Twin {attribute.replace('_', ' ')} = {value:g}", EventStatus.OK)

    def _refresh_model(self) -> None:
        p = self.twin.params
        self.model_grid.set([
            ("Battery capacity", f"{p.battery.capacity_wh:g} Wh"),
            ("Charge / discharge eff.", f"{p.battery.charge_efficiency:g} / {p.battery.discharge_efficiency:g}"),
            ("Solar in sunlight", f"{p.solar_generation_w:g} W"), ("Base consumption", f"{p.base_consumption_w:g} W"),
            ("Payload active / warm-up", f"{p.payload_consumption_w:g} / {p.payload_warmup_w:g} W"),
            ("Orbit / eclipse", f"{p.orbit_period_s:g} s / {p.eclipse_duration_s:g} s"),
            ("Thermal capacity", f"{p.thermal.heat_capacity_j_per_k:g} J/K"),
            ("Prediction interval", f"{self.twin.prediction_interval_s:g} s"),
        ])

    # --------------------------------------------------------------- hooks
    def refresh(self) -> None:
        bypassed = self.engine.architecture is ArchitectureMode.TRADITIONAL
        if bypassed and not self.bypass_notice.winfo_ismapped():
            self.bypass_notice.pack(fill="x", pady=(0, self.theme.pad(1.25)), before=self.notebook)
        elif not bypassed and self.bypass_notice.winfo_ismapped():
            self.bypass_notice.pack_forget()
        tab = self.notebook.index("current")
        if tab == 0:
            self._refresh_state()
        elif tab == 1:
            if not getattr(self, "_whatif_ran", False):
                self._whatif_ran = True
                self.run_whatif()
        elif tab == 2:
            self._refresh_anomalies()
        elif tab == 3:
            self._refresh_validation()
        elif tab == 4:
            self._refresh_model()

    def navigate(self, tab: Optional[str] = None, **_kw) -> None:
        if tab in self.tabs:
            self.notebook.select(self.tabs[tab])
