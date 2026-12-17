"""Engineering Experiments — a laboratory of 42 guided experiments.

Each experiment runs on its own isolated simulation in a background thread,
so the main workspaces keep running and the window never freezes. Results
come with the expected output, an explanation and verification checks
computed from the actual run.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Optional

from experiments.catalog import ALL_EXPERIMENTS, by_level
from experiments.framework import ExperimentDefinition, ExperimentResult, run
from explorer.source_analysis import project_index
from ui.charts import LineChart, Series
from ui.code_view import CodeView
from ui.components import Card, KeyValueGrid, MarkdownView, ScrollFrame, Table, Tooltip, tag_label, set_tag
from ui.workspace import WorkspaceWindow

LEVEL_TOKENS = {"Beginner": "success", "Intermediate": "blue", "Digital Twin": "twin", "Advanced": "violet"}
SERIES_TOKENS = ("twin", "amber", "blue", "violet", "success", "error")


def experiment_markdown(e: ExperimentDefinition) -> str:
    """All teaching content of one experiment as Markdown."""
    def bullets(items: list[str]) -> str:
        return "\n".join(f"- {item}" for item in items) or "- —"

    sources = "\n".join(f"- `{m}`" + (f" › `{f}`" if f else "") for m, f in e.sources)
    return (f"# {e.title}\n\n**Level:** {e.level}  ·  **Modules:** {', '.join(e.modules)}\n\n"
            f"## Learning objective\n{e.objective}\n\n## Engineering background\n{e.background}\n\n"
            f"## Prerequisites\n{bullets(e.prerequisites)}\n\n## Related files\n{bullets([f'`{f}`' for f in e.files])}\n\n"
            f"## Relevant equations\n" + "\n".join(f"- `{eq}`" for eq in e.equations) + "\n\n"
            f"## Procedure\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(e.procedure, 1)) + "\n\n"
            f"## Expected output\n{e.expected}\n\n## Source code\n{sources}\n\n"
            f"## Suggested student modifications\n{bullets(e.modifications)}\n\n"
            f"## Verification checks\n{bullets(e.verification)}\n\n## Limitations\n{bullets(e.limitations)}\n\n"
            "Every run uses an isolated simulation (own engine and seed); the main workspaces are never modified.")


class ExperimentsWindow(WorkspaceWindow):
    key = "experiments"
    number = "LAB"
    title_text = "Engineering Experiments"
    subtitle = ("Forty-two guided experiments from first measurements to Digital Twin validation. Each one runs on its "
                "own isolated simulation and checks its own results.")
    accent = "amber"
    groups = ()
    default_size = (1340, 860)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.current: ExperimentDefinition = ALL_EXPERIMENTS[0]
        self.vars: dict[str, tk.StringVar] = {}
        self._job: Optional[threading.Thread] = None
        self._result: dict[str, Any] = {}
        self._spin = 0
        self.passed: dict[str, bool] = {}
        paned = ttk.PanedWindow(parent, orient="horizontal")
        paned.pack(fill="both", expand=True)
        # ---------------------------------------------------------- list
        left = Card(paned, theme, title="Laboratory", overline=f"{len(ALL_EXPERIMENTS)} experiments · 4 levels", padding=1.5)
        paned.add(left, weight=1)
        self.search = tk.StringVar()
        entry = ttk.Entry(left.body, textvariable=self.search)
        entry.pack(fill="x", pady=(0, theme.pad(1)))
        Tooltip(entry, theme, "Filter experiments by title")
        self.search.trace_add("write", lambda *a: self._fill_list())
        frame = ttk.Frame(left.body, style="CardFlat.TFrame")
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, show="tree", selectmode="browse")
        self.tree.column("#0", width=self.theme.px(330))
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for level, token in LEVEL_TOKENS.items():
            self.tree.tag_configure(f"level_{token}", foreground=theme.c(token), font=theme.font("small_bold"))
        self.tree.tag_configure("pass", foreground=theme.c("success"))
        self.tree.tag_configure("fail", foreground=theme.c("error"))
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        # ---------------------------------------------------------- workspace
        right = ttk.Frame(paned, style="App.TFrame")
        paned.add(right, weight=4)
        head = ttk.Frame(right, style="App.TFrame")
        head.pack(fill="x", padx=theme.pad(1.5))
        self.level_tag = tag_label(head, theme, "", "success", "bg")
        self.level_tag.pack(side="left")
        self.title_label = ttk.Label(head, text="", style="App.Title.TLabel")
        self.title_label.pack(side="left", padx=theme.pad(1))
        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill="both", expand=True, padx=theme.pad(1.5), pady=(theme.pad(1), 0))
        self.tabs = {}
        for key, label in (("learn", "Learn"), ("run", "Run"), ("results", "Results"), ("source", "Source code")):
            tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(tab, text=label)
            self.tabs[key] = tab
        self.learn = MarkdownView(self.tabs["learn"], theme)
        self.learn.pack(fill="both", expand=True)
        self._build_run(self.tabs["run"])
        self._build_results(self.tabs["results"])
        self._build_source(self.tabs["source"])
        self._fill_list()
        self.select(ALL_EXPERIMENTS[0].key)

    # ----------------------------------------------------------------- list
    def _fill_list(self) -> None:
        query = self.search.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        for level, experiments in by_level().items():
            shown = [e for e in experiments if not query or query in e.title.lower() or query in e.objective.lower()]
            if not shown:
                continue
            node = self.tree.insert("", "end", iid=f"level::{level}", text=f"{level.upper()}  ·  {len(shown)}",
                                    open=True, tags=(f"level_{LEVEL_TOKENS[level]}",))
            for e in shown:
                mark = {True: "✓ ", False: "✕ "}.get(self.passed.get(e.key), "   ")
                tags = ("pass",) if self.passed.get(e.key) else (("fail",) if e.key in self.passed else ())
                self.tree.insert(node, "end", iid=e.key, text=f"{mark}{e.title}", tags=tags)

    def _selected(self, _e: tk.Event) -> None:
        selection = self.tree.selection()
        if selection and not selection[0].startswith("level::"):
            self.select(selection[0])

    def select(self, key: str) -> None:
        experiment = next((e for e in ALL_EXPERIMENTS if e.key == key), None)
        if experiment is None:
            return
        self.current = experiment
        set_tag(self.level_tag, self.theme, experiment.level.upper(), LEVEL_TOKENS[experiment.level], "bg")
        self.title_label.configure(text=experiment.title)
        self.learn.set_markdown(experiment_markdown(experiment))
        self._build_form(experiment)
        self._show_sources(experiment)
        self._clear_results()
        if self.tree.exists(key) and self.tree.selection() != (key,):
            self.tree.selection_set(key)
            self.tree.see(key)

    def navigate(self, experiment: Optional[str] = None, **_kw) -> None:
        if experiment:
            self.select(experiment)

    # ------------------------------------------------------------------ run
    def _build_run(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        self.form_card = Card(body, theme, title="Editable parameters", overline="Your inputs",
                              subtitle="Numbers and fixed choices only — inputs are parsed, never executed.")
        self.form_card.pack(fill="x")
        self.form = ttk.Frame(self.form_card.body, style="CardFlat.TFrame")
        self.form.pack(fill="x")
        buttons = ttk.Frame(self.form_card.body, style="CardFlat.TFrame")
        buttons.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.run_button = ttk.Button(buttons, text="▶  Run experiment", style="Accent.TButton", command=self.run_current)
        self.run_button.pack(side="left")
        ttk.Button(buttons, text="Reset parameters", style="Ghost.TButton", command=self.reset_parameters).pack(side="left", padx=6)
        self.status = ttk.Label(buttons, text="", style="Card.Small.TLabel")
        self.status.pack(side="left", padx=theme.pad(1))
        self.progress = ttk.Progressbar(self.form_card.body, mode="indeterminate")
        steps = Card(body, theme, title="Procedure", overline="Step by step")
        steps.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.procedure = ttk.Frame(steps.body, style="CardFlat.TFrame")
        self.procedure.pack(fill="x")

    def _build_form(self, e: ExperimentDefinition) -> None:
        theme = self.theme
        for child in list(self.form.winfo_children()) + list(self.procedure.winfo_children()):
            child.destroy()
        self.vars = {}
        self.form.columnconfigure(1, weight=1)
        for row, p in enumerate(e.parameters):
            label = p.label + (f" ({p.unit})" if p.unit else "")
            ttk.Label(self.form, text=label, style="Card.Body.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=str(p.default))
            if p.choices:
                widget = ttk.Combobox(self.form, textvariable=var, values=list(p.choices), state="readonly", width=16)
            else:
                widget = ttk.Spinbox(self.form, textvariable=var, from_=p.minimum if p.minimum is not None else -1e9,
                                     to=p.maximum if p.maximum is not None else 1e9,
                                     increment=1 if p.kind == "int" else max(0.01, ((p.maximum or 10) - (p.minimum or 0)) / 50),
                                     width=12, font=theme.font("mono"))
                widget.bind("<Return>", lambda _e: self.run_current())
                Tooltip(widget, theme, f"{p.minimum:g} … {p.maximum:g} {p.unit}".strip()
                        if p.minimum is not None and p.maximum is not None else p.label)
            widget.grid(row=row, column=1, sticky="w", padx=(theme.pad(1.5), 0), pady=4)
            self.vars[p.name] = var
        if not e.parameters:
            ttk.Label(self.form, text="This experiment has no parameters.", style="Card.Small.TLabel").grid(row=0, column=0)
        for i, step in enumerate(e.procedure, 1):
            row = ttk.Frame(self.procedure, style="CardFlat.TFrame")
            row.pack(fill="x", pady=3)
            badge = tk.Label(row, text=str(i), width=3, bg=theme.c("selection"), fg=theme.p.text, font=theme.font("small_bold"))
            badge.pack(side="left", anchor="n")
            step_label = ttk.Label(row, text=step, style="Card.Body.TLabel", wraplength=720, justify="left", anchor="w")
            step_label.pack(side="left", padx=theme.pad(1), fill="x", expand=True)
            step_label.bind("<Configure>", lambda e, w=step_label: w.configure(wraplength=max(120, e.width - 4)),
                            add="+")
        self.status.configure(text="", style="Card.Small.TLabel")

    def reset_parameters(self) -> None:
        for p in self.current.parameters:
            self.vars[p.name].set(str(p.default))
        self._clear_results()
        self.status.configure(text="Parameters reset to defaults.", style="Card.Small.TLabel")

    def run_current(self) -> None:
        if self._job is not None and self._job.is_alive():
            return
        experiment = self.current
        raw = {name: var.get() for name, var in self.vars.items()}
        self._result = {}
        self.run_button.configure(state="disabled")
        self.status.configure(text="Running on an isolated simulation…", style="Card.Small.TLabel")
        self.progress.pack(fill="x", pady=(self.theme.pad(1), 0))
        self.progress.start(12)

        def work() -> None:
            try:
                self._result["value"] = run(experiment, raw)
            except Exception as exc:  # reported, never hidden
                self._result["error"] = f"{type(exc).__name__}: {exc}"
            self._result["experiment"] = experiment

        self._job = threading.Thread(target=work, daemon=True, name=f"experiment-{experiment.key}")
        self._job.start()
        self.after(80, self._poll)

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        if self._job is not None and self._job.is_alive():
            self.after(80, self._poll)
            return
        self.progress.stop()
        self.progress.pack_forget()
        self.run_button.configure(state="normal")
        experiment = self._result.get("experiment")
        if "error" in self._result:
            self.status.configure(text=f"Experiment failed: {self._result['error']}", style="Card.Error.TLabel")
            return
        result: ExperimentResult = self._result["value"]
        self.passed[experiment.key] = result.passed
        self._fill_list()
        if experiment is self.current:
            self._show_result(result)
            self.notebook.select(self.tabs["results"])
        n_pass = sum(c.passed for c in result.checks)
        self.status.configure(text=f"Finished · {n_pass}/{len(result.checks)} checks passed",
                              style="Card.Success.TLabel" if result.passed else "Card.Warning.TLabel")

    # -------------------------------------------------------------- results
    def _build_results(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        top = ttk.Frame(body, style="App.TFrame")
        top.pack(fill="x")
        top.columnconfigure(0, weight=3, uniform="r")
        top.columnconfigure(1, weight=2, uniform="r")
        actual = Card(top, theme, title="Actual output", overline="From this run")
        actual.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.actual_grid = KeyValueGrid(actual.body, theme, key_width=22)
        self.actual_grid.pack(fill="x")
        side = Card(top, theme, title="Expected output", overline="Prediction before running")
        side.grid(row=0, column=1, sticky="nsew")
        self.expected_label = ttk.Label(side.body, text="", style="Card.Body.TLabel", wraplength=380, justify="left")
        self.expected_label.pack(anchor="w")
        ttk.Label(side.body, text="WHY", style="Card.Overline.TLabel").pack(anchor="w", pady=(theme.pad(1.5), 2))
        self.explanation = ttk.Label(side.body, text="", style="Card.Small.TLabel", wraplength=380, justify="left")
        self.explanation.pack(anchor="w")
        checks = Card(body, theme, title="Verification checks", overline="Computed from the actual run")
        checks.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.checks = Table(checks.body, theme, [("result", "Result", 80, "w"), ("check", "Check", 340, "w"),
                                                ("detail", "Detail", 420, "w")], height=5)
        self.checks.pack(fill="x")
        chart = Card(body, theme, title="Chart", overline="Series recorded during the run")
        chart.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.chart = LineChart(chart.body, theme, height=260, empty_text="Run the experiment to see its data.")
        self.chart.pack(fill="x")

    def _clear_results(self) -> None:
        self.actual_grid.set([("Status", "Not run yet — open the Run tab and press Run.")])
        self.expected_label.configure(text=self.current.expected)
        self.explanation.configure(text="")
        self.checks.set_rows([])
        self.chart.set([])

    def _show_result(self, result: ExperimentResult) -> None:
        self.actual_grid.set(result.actual)
        self.expected_label.configure(text=result.expected)
        self.explanation.configure(text=result.explanation)
        self.checks.set_rows([(("✓ PASS" if c.passed else "✕ FAIL", c.name, c.detail), ("success",) if c.passed else ("error",))
                              for c in result.checks])
        series = [Series(name, xs, ys, SERIES_TOKENS[i % len(SERIES_TOKENS)], width=2, unit=result.series_unit,
                         dash=(4, 3) if "uncertainty" in name else None)
                  for i, (name, (xs, ys)) in enumerate(result.series.items())]
        self.chart.set(series)

    # --------------------------------------------------------------- source
    def _build_source(self, tab: ttk.Frame) -> None:
        theme = self.theme
        row = ttk.Frame(tab, style="App.TFrame")
        row.pack(fill="x", pady=(0, theme.pad(1)))
        ttk.Label(row, text="Code used by this experiment:", style="App.Small.TLabel").pack(side="left")
        self.source_picker = ttk.Combobox(row, state="readonly", width=60)
        self.source_picker.pack(side="left", padx=theme.pad(1))
        self.source_picker.bind("<<ComboboxSelected>>", lambda e: self._load_source())
        ttk.Button(row, text="Open in Source Explorer ›", style="AppGhost.TButton",
                   command=self._open_explorer).pack(side="left")
        self.code = CodeView(tab, theme)
        self.code.pack(fill="both", expand=True)
        self._sources: list[tuple[str, str]] = []

    def _show_sources(self, e: ExperimentDefinition) -> None:
        self._sources = list(e.sources) + [(f, "") for f in e.files if f.endswith(".py") and f not in dict(e.sources)]
        self.source_picker.configure(values=[f"{m}  ›  {f}" if f else m for m, f in self._sources])
        if self._sources:
            self.source_picker.current(0)
            self._load_source()

    def _load_source(self) -> None:
        index = project_index()
        module, function = self._sources[self.source_picker.current()]
        path = index.path_of(module)
        if path is None:
            self.code.load(f"# {module} is not part of this installation yet.\n", None)
            return
        self.code.load(index.source(module), path)
        info = index.find_function(module, function) if function else None
        cls = index.find_class(function, module) if function and info is None else None
        if info:
            self.code.show_lines(info.lineno, info.end_lineno, info.qualname)
        elif cls:
            self.code.show_lines(cls.lineno, cls.end_lineno, cls.name)

    def _open_explorer(self) -> None:
        if self._sources:
            module, function = self._sources[self.source_picker.current()]
            self.app.open_source(module, function)

    def refresh(self) -> None:
        """Experiments run on isolated engines; nothing follows the main clock."""
