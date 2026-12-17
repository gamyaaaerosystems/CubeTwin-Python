"""Traditional vs Digital Twin — the two architectures side by side.

* An animated routing diagram of both data paths (the active one in the main
  simulation is highlighted; switching it really re-routes the data).
* A feature-by-feature comparison table.
* A live head-to-head experiment: two isolated simulations with the same seed
  and the same loss of signal, showing what each ground display would claim
  compared with the truth.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Optional

from curriculum.concepts import COMPARISON
from experiments.framework import close, isolated_engine
from simulation.engine import ArchitectureMode
from ui.fast_canvas import FastCanvas
from ui.charts import LineChart, Series
from ui.components import Card, ScrollFrame, Table
from ui.premium import Switch
from ui.theme import blend
from ui.workspace import WorkspaceWindow

ROUTES = {
    ArchitectureMode.TRADITIONAL: ("Traditional", ["Hardware", "Firmware", "Uplink / Downlink", "Ground application"]),
    ArchitectureMode.DIGITAL_TWIN: ("Digital Twin", ["Hardware", "Firmware", "Uplink / Downlink", "Digital Twin", "Ground application"]),
}


class RouteDiagram(FastCanvas):
    """Two horizontal pipelines with flowing particles; the active architecture glows."""

    def __init__(self, parent: tk.Misc, window: "ComparisonWindow") -> None:
        theme = window.theme
        super().__init__(parent, height=theme.px(230), bg=theme.c("panel"), highlightthickness=0, bd=0)
        self.window, self.theme = window, theme
        self.phase = 0.0
        self.bind("<Configure>", lambda e: self.draw())

    def draw(self) -> None:
        c, theme, p = self, self.theme, self.theme.p
        c.delete("all")
        w = max(self.winfo_width(), 600)
        active = self.window.app.engine.architecture
        for row, (mode, (label, boxes)) in enumerate(ROUTES.items()):
            y = 62 + row * 110
            on = mode is active
            color = theme.c("twin" if mode is ArchitectureMode.DIGITAL_TWIN else "blue")
            c.create_text(16, y - 40, text=label.upper() + ("   ● ACTIVE IN THE SIMULATION" if on else ""), anchor="w",
                          fill=color if on else p.text3, font=theme.font("caption_bold"))
            n = len(boxes)
            span = (w - 40) / n
            centers = []
            for i, name in enumerate(boxes):
                x0 = 20 + i * span
                x1 = x0 + span - 34
                fill = blend(color, p.panel, 0.2 if on else 0.07)
                outline = color if on else p.border
                if name == "Digital Twin":
                    fill, outline = blend(p.twin, p.panel, 0.28 if on else 0.1), p.twin
                c.create_rectangle(x0, y - 22, x1, y + 22, fill=fill, outline=outline, width=2 if on else 1)
                c.create_text((x0 + x1) / 2, y, text=name, fill=p.text if on else p.text2, font=theme.font("small_bold"),
                              width=x1 - x0 - 8)
                centers.append((x0, x1))
                if i:
                    c.create_line(centers[i - 1][1], y, x0, y, fill=color if on else p.border_strong, width=2, arrow="last",
                                  arrowshape=(8, 9, 3), tags=(f"link_{row}",))
            c.create_text(w - 16, y + 36, anchor="e", fill=p.text3, font=theme.font("caption"),
                          text=("telemetry ⟶   ⟵ commands (firmware validates last)" if on else "inactive"))
            if on:
                self._particles(row, centers, y, color)

    def _particles(self, row: int, centers: list[tuple[float, float]], y: float, color: str) -> None:
        start, end = centers[0][1], centers[-1][0]
        for k in range(6):
            f = (self.phase + k / 6) % 1.0
            x = start + (end - start) * f
            self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline="", tags=("particle",))

    def animate(self) -> None:
        self.phase = (self.phase + 0.01) % 1.0
        self.delete("particle")
        active = self.window.app.engine.architecture
        for row, (mode, (_label, boxes)) in enumerate(ROUTES.items()):
            if mode is active:
                w = max(self.winfo_width(), 600)
                span = (w - 40) / len(boxes)
                centers = [(20 + i * span, 20 + i * span + span - 34) for i in range(len(boxes))]
                color = self.theme.c("twin" if mode is ArchitectureMode.DIGITAL_TWIN else "blue")
                self._particles(row, centers, 62 + row * 110, color)


class ComparisonWindow(WorkspaceWindow):
    key = "compare"
    number = "VS"
    title_text = "Traditional vs Digital Twin"
    subtitle = ("The same satellite and the same telemetry, two architectures. Switch the main simulation, compare the "
                "features, and run a head-to-head loss-of-signal test.")
    accent = "twin"
    groups = ()
    default_size = (1260, 880)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(parent, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        route = Card(body, theme, title="Data routing", overline="Live — follows the main simulation")
        route.pack(fill="x")
        self.twin_var = tk.BooleanVar(value=self.app.engine.architecture is ArchitectureMode.DIGITAL_TWIN)
        Switch(route.actions, theme, "Digital Twin architecture", self.twin_var, command=self._switch).pack(side="right")
        self.diagram = RouteDiagram(route.body, self)
        self.diagram.pack(fill="x")
        table = Card(body, theme, title="Feature comparison", overline="What changes")
        table.pack(fill="x", pady=(theme.pad(1.25), 0))
        t = Table(table.body, theme, [("aspect", "Aspect", 180, "w"), ("traditional", "Traditional", 300, "w"),
                                      ("twin", "Digital Twin", 460, "w")], height=len(COMPARISON))
        t.pack(fill="x")
        t.set_rows([((a, b, c), ()) for a, b, c in COMPARISON])
        test = Card(body, theme, title="Head-to-head: loss of signal", overline="Two isolated simulations, same seed",
                    subtitle="Both satellites lose contact after two minutes. The chart shows what each ground display "
                             "claims about the battery, compared with the truth.")
        test.pack(fill="x", pady=(theme.pad(1.25), 0))
        controls = ttk.Frame(test.body, style="CardFlat.TFrame")
        controls.pack(fill="x")
        ttk.Label(controls, text="Outage (minutes)", style="Card.Small.TLabel").pack(side="left")
        self.outage = tk.StringVar(value="40")
        ttk.Spinbox(controls, from_=5, to=120, increment=5, textvariable=self.outage, width=6).pack(side="left", padx=6)
        self.run_button = ttk.Button(controls, text="▶  Run head-to-head", style="Accent.TButton", command=self.run_test)
        self.run_button.pack(side="left", padx=6)
        self.test_status = ttk.Label(controls, text="", style="Card.Small.TLabel")
        self.test_status.pack(side="left", padx=6)
        self.chart = LineChart(test.body, theme, height=280, y_label="SOC (%)", empty_text="Press Run to compare.")
        self.chart.pack(fill="x", pady=(theme.pad(1), 0))
        self._job: Optional[threading.Thread] = None
        self._data: dict[str, Any] = {}
        self._last_arch = self.app.engine.architecture

    def _switch(self) -> None:
        mode = ArchitectureMode.DIGITAL_TWIN if self.twin_var.get() else ArchitectureMode.TRADITIONAL
        self.app.set_architecture(mode)

    def run_test(self) -> None:
        if self._job is not None and self._job.is_alive():
            return
        try:
            minutes = max(5.0, min(120.0, float(self.outage.get())))
        except ValueError:
            self.test_status.configure(text="Outage must be a number of minutes.", style="Card.Error.TLabel")
            return
        self.run_button.configure(state="disabled")
        self.test_status.configure(text="Running two isolated simulations…", style="Card.Small.TLabel")
        self._data = {}

        def work() -> None:
            curves: dict[str, list] = {}
            for mode in (ArchitectureMode.TRADITIONAL, ArchitectureMode.DIGITAL_TWIN):
                engine = isolated_engine(architecture=mode, timestep_s=2.0)
                times, shown, truth = [], [], []
                engine.run_for(120)
                engine.faults.set_link_connected(False)
                for step in range(int(minutes * 60 / 2)):
                    engine.step()
                    if step % 5:
                        continue
                    view = {v.key: v.value for v in engine.ground.current_view(engine.time_s)}
                    value = view.get("EST_SOC") if mode is ArchitectureMode.DIGITAL_TWIN else view.get("BATT_SOC")
                    times.append(engine.time_s)
                    shown.append(value if isinstance(value, (int, float)) else None)
                    truth.append(engine.truth_history[-1].battery_soc_percent)
                curves[mode.name] = [times, shown, truth]
                close(engine)
            self._data["curves"] = curves

        self._job = threading.Thread(target=work, daemon=True, name="architecture-head-to-head")
        self._job.start()
        self.after(100, self._poll)

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        if self._job is not None and self._job.is_alive():
            self.after(100, self._poll)
            return
        self.run_button.configure(state="normal")
        curves = self._data.get("curves")
        if not curves:
            self.test_status.configure(text="The comparison did not complete.", style="Card.Error.TLabel")
            return
        t_times, t_shown, truth = curves["TRADITIONAL"]
        d_times, d_shown, _ = curves["DIGITAL_TWIN"]
        self.chart.set([Series("Truth", t_times, truth, "truth", width=2, unit="%"),
                        Series("Traditional display", t_times, t_shown, "blue", width=2, dash=(5, 3), unit="%"),
                        Series("Digital Twin display", d_times, d_shown, "twin", width=2, unit="%")])
        t_err = abs((t_shown[-1] or 0) - truth[-1])
        d_err = abs((d_shown[-1] or 0) - truth[-1])
        self.test_status.configure(text=f"Error at the end — Traditional {t_err:.2f} %, Digital Twin {d_err:.2f} %",
                                   style="Card.Success.TLabel" if d_err < t_err else "Card.Warning.TLabel")

    def refresh(self) -> None:
        mode = self.app.engine.architecture
        if mode is not self._last_arch:
            self._last_arch = mode
            self.twin_var.set(mode is ArchitectureMode.DIGITAL_TWIN)
            self.diagram.draw()
        else:
            self.diagram.animate()
