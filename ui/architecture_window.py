"""Architecture & Source Explorer — read the code behind every behaviour.

Three panels:

1. **Project tree** — every module, grouped by architectural layer (found by
   parsing the files with :mod:`ast`; nothing is imported or executed).
2. **Workspace** — Overview · Source code · Classes & functions · Data flow ·
   Experiment · Tests.
3. **Context** — the selected function or class: signature, documentation,
   what it calls, who calls it, who imports the module.

The *Experiment* tab runs only hand-written, whitelisted experiments from
:mod:`explorer.function_registry` — never ``eval``/``exec`` on student text.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Optional

from explorer.function_registry import EXPERIMENTS, Experiment, experiments_for, run_experiment
from explorer.source_analysis import PACKAGES, FunctionInfo, ModuleInfo, project_index
from ui.code_view import CodeView
from ui.components import Card, KeyValueGrid, ReadOnlyText, ScrollFrame, Table, Tooltip, grid_columns
from ui.theme import blend
from ui.workspace import WorkspaceWindow

LAYER_ROWS = (("ui", "User interface"), ("software", "Application software"), ("digital_twin", "Digital Twin"),
              ("communication", "Communication"), ("firmware", "Firmware"), ("hardware", "Hardware"))
SIDE = (("simulation", "Simulation engine"), ("explorer", "Explorer"), ("experiments", "Experiments"),
        ("curriculum", "Curriculum"), ("tests", "Tests"))


class SourceExplorerWindow(WorkspaceWindow):
    key = "source"
    number = "{ }"
    title_text = "Architecture & Source Explorer"
    subtitle = ("Every module, class and function of CubeTwin — parsed, never executed. Follow data between layers, "
                "read the code behind each event, and run safe experiments on real functions.")
    accent = "blue"
    groups = ()
    default_size = (1320, 840)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.index = project_index()
        self.module_path: Optional[str] = None
        self.function: Optional[FunctionInfo] = None
        paned = ttk.PanedWindow(parent, orient="horizontal")
        paned.pack(fill="both", expand=True)
        # ---- panel 1: tree
        left = Card(paned, theme, title="Project", overline=self._stats_text(), padding=1.5)
        paned.add(left, weight=1)
        self.filter_var = tk.StringVar()
        entry = ttk.Entry(left.body, textvariable=self.filter_var)
        entry.pack(fill="x", pady=(0, theme.pad(1)))
        Tooltip(entry, theme, "Filter modules, classes and functions by name")
        self.filter_var.trace_add("write", lambda *a: self._fill_tree())
        tree_frame = ttk.Frame(left.body, style="CardFlat.TFrame")
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, show="tree", selectmode="browse")
        bar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for package, (_label, token, _role) in PACKAGES.items():
            self.tree.tag_configure(f"pkg_{package or 'root'}", foreground=theme.c(token))
        self.tree.bind("<<TreeviewSelect>>", self._tree_selected)
        # ---- panel 2: notebook
        center = ttk.Frame(paned, style="App.TFrame")
        paned.add(center, weight=4)
        self.notebook = ttk.Notebook(center)
        self.notebook.pack(fill="both", expand=True, padx=(theme.pad(1.25), theme.pad(1.25)))
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("overview", "Overview"), ("code", "Source code"), ("symbols", "Classes & functions"),
                           ("flow", "Data flow"), ("experiment", "Experiment"), ("tests", "Tests")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self._build_overview(self.tabs["overview"])
        self._build_code(self.tabs["code"])
        self._build_symbols(self.tabs["symbols"])
        self._build_flow(self.tabs["flow"])
        self._build_experiment(self.tabs["experiment"])
        self._build_tests(self.tabs["tests"])
        # ---- panel 3: context
        right_scroll = ScrollFrame(paned, theme)
        paned.add(right_scroll, weight=1)
        self._paned = paned
        self.after_idle(self._initial_panes)
        right = Card(right_scroll.interior, theme, title="—", overline="Context", padding=1.5)
        right.pack(fill="both", expand=True)
        self.context_title = right.title_label
        self.context = KeyValueGrid(right.body, theme, key_width=11)
        self.context.pack(fill="x")
        ttk.Label(right.body, text="CALLS", style="Card.Overline.TLabel").pack(anchor="w", pady=(theme.pad(1.25), 2))
        self.calls_list = tk.Listbox(right.body, height=7, activestyle="none", **self._listbox_style())
        self.calls_list.pack(fill="x")
        ttk.Label(right.body, text="CALLED BY", style="Card.Overline.TLabel").pack(anchor="w", pady=(theme.pad(1.25), 2))
        self.callers_list = tk.Listbox(right.body, height=7, activestyle="none", **self._listbox_style())
        self.callers_list.pack(fill="x")
        self.callers_list.bind("<Double-Button-1>", self._open_caller)
        ttk.Label(right.body, text="Double-click a caller to open it. Call links are found by name and are "
                                   "approximate.", style="Card.Caption.TLabel", wraplength=230, justify="left").pack(
            anchor="w", pady=(4, 0))
        self._callers: list[FunctionInfo] = []
        self._fill_tree()
        self.open("simulation/engine.py", "SimulationEngine.step", select_tab=False)
        self.notebook.select(self.tabs["overview"])

    def _initial_panes(self) -> None:
        """Start with a readable tree (left) and context panel (right); the centre takes the rest."""
        try:
            self.update_idletasks()
            total = self._paned.winfo_width()
            px = self.theme.px
            if total > px(700):  # tree and context keep a readable width; the centre always gets the most
                self._paned.sashpos(0, min(px(280), int(total * 0.24)))
                self._paned.sashpos(1, total - min(px(340), int(total * 0.27)))
        except tk.TclError:
            pass

    def _listbox_style(self) -> dict:
        p = self.theme.p
        return {"bg": p.panel, "fg": p.text2, "selectbackground": p.selection, "selectforeground": p.text,
                "highlightthickness": 0, "bd": 0, "font": self.theme.font("mono_small")}

    def _stats_text(self) -> str:
        s = self.index.statistics()
        return f"{s['modules']} modules · {s['classes']} classes · {s['functions']} functions · {s['lines']:,} lines"

    # ------------------------------------------------------------- tree
    def _fill_tree(self) -> None:
        query = self.filter_var.get().strip().lower()
        tree = self.tree
        tree.delete(*tree.get_children())
        grouped = self.index.packages()
        order = [k for k, _ in LAYER_ROWS[::-1]] + [k for k, _ in SIDE] + [""]
        for package in order + [p for p in grouped if p not in order]:
            modules = grouped.get(package)
            if not modules:
                continue
            label = PACKAGES.get(package, (package, "text2", ""))[0]
            tag = f"pkg_{package or 'root'}"
            node = tree.insert("", "end", iid=f"pkg::{package}", text=f"{label}", open=bool(query), tags=(tag,))
            shown = 0
            for info in sorted(modules, key=lambda m: m.path):
                names = [c.name for c in info.classes] + [f.qualname for f in info.all_functions()]
                if query and query not in info.path.lower() and not any(query in n.lower() for n in names):
                    continue
                shown += 1
                mnode = tree.insert(node, "end", iid=info.path, text=info.path.split("/")[-1], open=bool(query))
                for cls in info.classes:
                    if query and query not in cls.name.lower() and not any(query in m.name.lower() for m in cls.methods):
                        continue
                    cnode = tree.insert(mnode, "end", iid=f"{info.path}::{cls.name}", text=f"◆ {cls.name}")
                    for method in cls.methods:
                        if query and query not in method.qualname.lower() and query not in cls.name.lower():
                            continue
                        tree.insert(cnode, "end", iid=f"{info.path}::{method.qualname}", text=f"ƒ {method.name}")
                for fn in info.functions:
                    if query and query not in fn.name.lower() and query not in info.path.lower():
                        continue
                    tree.insert(mnode, "end", iid=f"{info.path}::{fn.qualname}", text=f"ƒ {fn.name}")
            if shown == 0:
                tree.delete(node)

    def _tree_selected(self, _e: tk.Event) -> None:
        selection = self.tree.selection()
        if not selection or selection[0].startswith("pkg::"):
            return
        module, _, name = selection[0].partition("::")
        self.open(module, name or None, select_tab=False, from_tree=True)

    # ---------------------------------------------------------- opening
    def open(self, module: str, function: Optional[str] = None, select_tab: bool = True, from_tree: bool = False) -> None:
        index = self.index
        info = index.find_function(module, function) if function else None
        cls = None
        if function and info is None:
            cls = index.find_class(function.split(".")[0], module)
        target = info.module if info else (cls.module if cls else module)
        if index.module(target) is None:
            return
        changed = target != self.module_path
        self.module_path = target
        self.function = info
        if changed:
            path = index.path_of(target)
            self.code.load(index.source(target), path)
            self._refresh_module_views()
        if info:
            self.code.show_lines(info.lineno, info.end_lineno, info.qualname)
        elif cls:
            self.code.show_lines(cls.lineno, cls.end_lineno, cls.name)
        self._refresh_context(cls)
        self._refresh_experiment()
        if not from_tree:
            iid = f"{target}::{info.qualname}" if info else target
            if self.tree.exists(iid):
                self.tree.see(iid)
                self.tree.selection_set(iid)
        if select_tab:
            self.notebook.select(self.tabs["code"])

    def navigate(self, module: Optional[str] = None, function: Optional[str] = None, **_kw) -> None:
        if module:
            self.open(module, function or None)

    # ---------------------------------------------------------- overview
    def _build_overview(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        arch = Card(body, theme, title="Layered architecture", overline="Package dependencies from the import graph",
                    subtitle="Arrows point from a package to the packages it imports. Hardware imports nothing above "
                             "it; the user interface sits on top. Click a layer to filter the tree.")
        arch.pack(fill="x")
        self.arch_canvas = tk.Canvas(arch.body, height=theme.px(370), bg=theme.c("panel"), highlightthickness=0, bd=0)
        self.arch_canvas.pack(fill="x")
        self.arch_canvas.bind("<Configure>", lambda e: self._draw_architecture())
        module = Card(body, theme, title="—", overline="Selected module")
        module.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.module_title = module.title_label
        self.module_grid = KeyValueGrid(module.body, theme, key_width=14)
        self.module_grid.pack(fill="x")

    def _package_edges(self) -> dict[tuple[str, str], int]:
        edges: dict[tuple[str, str], int] = {}
        for info in self.index.modules.values():
            for dotted in info.imports:
                target = dotted.split(".")[0]
                if target != info.package and target in PACKAGES and info.package in PACKAGES:
                    edges[(info.package, target)] = edges.get((info.package, target), 0) + 1
        return edges

    def _draw_architecture(self) -> None:
        c, theme, p = self.arch_canvas, self.theme, self.theme.p
        c.delete("all")
        w = max(c.winfo_width(), 500)
        h = int(c.cget("height"))
        grouped = self.index.packages()
        boxes: dict[str, tuple[float, float, float, float]] = {}
        main_w = w * 0.62
        row_h = (h - 20) / len(LAYER_ROWS)
        for i, (package, label) in enumerate(LAYER_ROWS):
            y0 = 10 + i * row_h + 4
            boxes[package] = (20, y0, 20 + main_w, y0 + row_h - 12)
        side_h = (h - 20) / len(SIDE)
        for i, (package, label) in enumerate(SIDE):
            y0 = 10 + i * side_h + 4
            boxes[package] = (main_w + 80, y0, w - 16, y0 + side_h - 12)
        edges = self._package_edges()
        for (src, dst), count in sorted(edges.items(), key=lambda e: e[1]):
            if src not in boxes or dst not in boxes:
                continue
            a, b = boxes[src], boxes[dst]
            same_column = (a[0] == b[0])
            if same_column and src in dict(LAYER_ROWS) and dst in dict(LAYER_ROWS):
                offset = 40 + 26 * abs([k for k, _ in LAYER_ROWS].index(dst) - [k for k, _ in LAYER_ROWS].index(src))
                x = a[0] + offset if a[1] < b[1] else a[2] - offset
                y_from = a[3] if a[1] < b[1] else a[1]
                y_to = b[1] if a[1] < b[1] else b[3]
                c.create_line(x, y_from, x, y_to, fill=blend(p.text3, p.panel, 0.7), width=1 + min(3, count // 4),
                              arrow="last", arrowshape=(8, 9, 3), tags=("edge",))
            else:
                c.create_line(a[2] if a[0] < b[0] else a[0], (a[1] + a[3]) / 2, b[0] if a[0] < b[0] else b[2],
                              (b[1] + b[3]) / 2, fill=blend(p.text3, p.panel, 0.35), width=1, arrow="last",
                              arrowshape=(7, 8, 3), smooth=True, tags=("edge",))
        for package, (x0, y0, x1, y1) in boxes.items():
            label, token, role = PACKAGES.get(package, (package, "text2", ""))
            color = theme.c(token)
            modules = grouped.get(package, [])
            lines = sum(m.line_count for m in modules)
            tag = f"box_{package}"
            c.create_rectangle(x0, y0, x1, y1, fill=blend(color, p.panel, 0.13), outline=blend(color, p.panel, 0.7),
                               width=1.5, tags=(tag,))
            c.create_text(x0 + 12, (y0 + y1) / 2 - 7, text=label, anchor="w", fill=p.text, font=theme.font("body_bold"),
                          tags=(tag,))
            c.create_text(x0 + 12, (y0 + y1) / 2 + 10, text=f"{package or '.'}/ · {len(modules)} modules · {lines:,} lines",
                          anchor="w", fill=p.text3, font=theme.font("caption"), tags=(tag,))
            if x1 - x0 > 380:
                c.create_text(x1 - 12, (y0 + y1) / 2, text=role, anchor="e", fill=p.text2, font=theme.font("caption"),
                              tags=(tag,))
            c.tag_bind(tag, "<Button-1>", lambda e, pk=package: self.filter_var.set(f"{pk}/" if pk else ""))
            c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))
        c.tag_raise("edge")

    def _refresh_module_views(self) -> None:
        info = self.index.module(self.module_path or "")
        if info is None:
            return
        layer = PACKAGES.get(info.package, (info.package, "text2", ""))
        if self.module_title is not None:
            self.module_title.configure(text=info.path)
        self.module_grid.set([
            ("Layer", f"{layer[0]} — {layer[2]}"), ("Summary", info.summary or "—"),
            ("Size", f"{info.line_count} lines · {len(info.classes)} classes · {len(info.all_functions())} functions"),
            ("Imports", ", ".join(info.imports) or "nothing from this project"),
            ("Imported by", ", ".join(self.index.importers_of(info.path)) or "—"),
            ("Experiments", ", ".join(e.title for e in experiments_for(info.path)) or "—"),
            ("Parse status", info.error or "OK (ast.parse)"),
        ])
        self._refresh_symbols()
        self._draw_flow()
        self._refresh_tests()

    # -------------------------------------------------------------- code
    def _build_code(self, tab: ttk.Frame) -> None:
        card = Card(tab, self.theme, title="", padding=1.5)
        card.pack(fill="both", expand=True)
        self.code = CodeView(card.body, self.theme)
        self.code.pack(fill="both", expand=True)

    # ----------------------------------------------------------- symbols
    def _build_symbols(self, tab: ttk.Frame) -> None:
        card = Card(tab, self.theme, title="Classes & functions", overline="Double-click to open in the code view")
        card.pack(fill="both", expand=True)
        self.symbol_table = Table(card.body, self.theme, [
            ("kind", "Kind", 80, "w"), ("name", "Name", 230, "w"), ("lines", "Lines", 90, "e"),
            ("sig", "Signature", 330, "w"), ("doc", "Summary", 360, "w")], height=20, on_select=self._symbol_selected)
        self.symbol_table.pack(fill="both", expand=True)
        self.symbol_table.tree.bind("<Double-Button-1>", lambda e: self.notebook.select(self.tabs["code"]), add="+")

    def _refresh_symbols(self) -> None:
        info = self.index.module(self.module_path or "")
        if info is None:
            return
        rows, iids = [], []
        for cls in info.classes:
            kind = "dataclass" if cls.is_dataclass else ("enum" if cls.is_enum else "class")
            rows.append(((kind, cls.name, f"{cls.lineno}–{cls.end_lineno}", f"({', '.join(cls.bases)})" if cls.bases
                          else "", cls.summary), ("text2",)))
            iids.append(f"C::{cls.name}")
            for m in cls.methods:
                rows.append((("  method", m.qualname, f"{m.lineno}–{m.end_lineno}", m.signature, m.summary), ()))
                iids.append(f"F::{m.qualname}")
        for fn in info.functions:
            rows.append((("function", fn.qualname, f"{fn.lineno}–{fn.end_lineno}", fn.signature, fn.summary), ()))
            iids.append(f"F::{fn.qualname}")
        self.symbol_table.set_rows(rows, iids)

    def _symbol_selected(self, iid: str) -> None:
        kind, _, name = iid.partition("::")
        self.open(self.module_path or "", name, select_tab=False)

    # -------------------------------------------------------------- flow
    def _build_flow(self, tab: ttk.Frame) -> None:
        card = Card(tab, self.theme, title="Data flow around the selected module",
                    overline="Imports (left) → module → imported by (right)",
                    subtitle="Static view from the import graph. For runtime flow, open the dashboard's live "
                             "architecture view or the event timeline and use “Inspect source”.")
        card.pack(fill="both", expand=True)
        self.flow_canvas = tk.Canvas(card.body, bg=self.theme.c("panel"), highlightthickness=0, bd=0,
                                    height=self.theme.px(420))
        self.flow_canvas.pack(fill="both", expand=True)
        self.flow_canvas.bind("<Configure>", lambda e: self._draw_flow())

    def _draw_flow(self) -> None:
        c, theme, p = self.flow_canvas, self.theme, self.theme.p
        c.delete("all")
        info = self.index.module(self.module_path or "")
        if info is None:
            return
        w, h = max(c.winfo_width(), 500), max(c.winfo_height(), 300)
        imports = sorted({d.replace(".", "/") + ".py" for d in info.imports})
        importers = self.index.importers_of(info.path)

        def column(items: list[str], x: float, anchor: str) -> list[tuple[float, float]]:
            points = []
            n = max(1, len(items))
            for i, item in enumerate(items[:16]):
                y = 30 + (h - 60) * (i + 0.5) / min(n, 16)
                pkg = item.split("/")[0] if "/" in item else ""
                color = theme.c(PACKAGES.get(pkg, ("", "text2", ""))[1])
                tag = f"mod_{i}_{x:.0f}"
                c.create_text(x, y, text=item, anchor=anchor, fill=color, font=theme.font("mono_small"), tags=(tag,))
                c.tag_bind(tag, "<Button-1>", lambda e, m=item: self.open(m, None, select_tab=False))
                c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
                c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))
                points.append((x, y))
            if len(items) > 16:
                c.create_text(x, h - 12, text=f"+ {len(items) - 16} more", anchor=anchor, fill=p.text3,
                              font=theme.font("caption"))
            return points

        cx, cy = w / 2, h / 2
        color = theme.c(PACKAGES.get(info.package, ("", "blue", ""))[1])
        bw = max(160, theme.font("body_bold").measure(info.path) + 30)
        left = column(imports, 20, "w")
        right = column(importers, w - 20, "e")
        for x, y in left:
            c.create_line(x + 200, y, cx - bw / 2, cy, fill=blend(p.text3, p.panel, 0.5), smooth=True, arrow="last",
                          arrowshape=(7, 8, 3))
        for x, y in right:
            c.create_line(cx + bw / 2, cy, x - 200, y, fill=blend(p.text3, p.panel, 0.5), smooth=True, arrow="last",
                          arrowshape=(7, 8, 3))
        c.create_rectangle(cx - bw / 2, cy - 30, cx + bw / 2, cy + 30, fill=blend(color, p.panel, 0.18), outline=color,
                           width=2)
        c.create_text(cx, cy - 8, text=info.path, fill=p.text, font=theme.font("body_bold"))
        c.create_text(cx, cy + 12, text=f"{len(info.classes)} classes · {len(info.all_functions())} functions",
                      fill=p.text3, font=theme.font("caption"))
        if not imports:
            c.create_text(20, cy, text="imports nothing from the project", anchor="w", fill=p.text3,
                          font=theme.font("caption"))
        if not importers:
            c.create_text(w - 20, cy, text="not imported by other modules", anchor="e", fill=p.text3,
                          font=theme.font("caption"))

    # -------------------------------------------------------- experiment
    def _build_experiment(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left_scroll = ScrollFrame(paned, theme)
        paned.add(left_scroll, weight=2)
        self.exp_card = Card(left_scroll.interior, theme, title="Safe function experiments",
                             overline="explorer/function_registry.py",
                             subtitle="Hand-written experiments around real project functions. Inputs are parsed as "
                                      "numbers or fixed choices — your text is never executed.")
        self.exp_card.pack(fill="both", expand=True)
        self.exp_picker = ttk.Combobox(self.exp_card.body, state="readonly",
                                       values=[f"{e.title}  ·  {e.function}" for e in EXPERIMENTS])
        self.exp_picker.pack(fill="x")
        self.exp_picker.bind("<<ComboboxSelected>>", lambda e: self._select_experiment(EXPERIMENTS[self.exp_picker.current()]))
        self.exp_question = ttk.Label(self.exp_card.body, text="", style="Card.Heading.TLabel", wraplength=380,
                                      justify="left")
        self.exp_question.pack(anchor="w", pady=(theme.pad(1.25), theme.pad(0.75)))
        self.exp_form = ttk.Frame(self.exp_card.body, style="CardFlat.TFrame")
        self.exp_form.pack(fill="x")
        buttons = ttk.Frame(self.exp_card.body, style="CardFlat.TFrame")
        buttons.pack(fill="x", pady=(theme.pad(1), 0))
        ttk.Button(buttons, text="Run experiment", style="Accent.TButton", command=self._run_experiment).pack(side="left")
        ttk.Button(buttons, text="Show the function", style="Ghost.TButton",
                   command=lambda: self.open(self.experiment.module, self.experiment.function)).pack(side="left", padx=6)
        right = Card(paned, theme, title="Result", overline="Function output vs hand calculation")
        paned.add(right, weight=3)
        self.exp_result = ttk.Label(right.body, text="", style="Card.Title.TLabel", wraplength=560, justify="left")
        self.exp_result.pack(anchor="w")
        self.exp_grid = KeyValueGrid(right.body, theme, key_width=13)
        self.exp_grid.pack(fill="x", pady=(theme.pad(1), theme.pad(1)))
        ttk.Label(right.body, text="STEPS", style="Card.Overline.TLabel").pack(anchor="w")
        self.exp_steps = ReadOnlyText(right.body, theme, mono=True, height=10, wrap="word")
        self.exp_steps.pack(fill="both", expand=True, pady=(2, 0))
        self.exp_vars: dict[str, tk.StringVar] = {}
        self.experiment: Experiment = EXPERIMENTS[0]
        self._select_experiment(EXPERIMENTS[0])

    def _select_experiment(self, experiment: Experiment) -> None:
        theme = self.theme
        self.experiment = experiment
        self.exp_picker.current(EXPERIMENTS.index(experiment))
        self.exp_question.configure(text=experiment.question)
        for child in self.exp_form.winfo_children():
            child.destroy()
        self.exp_vars = {}
        self.exp_form.columnconfigure(1, weight=1)
        for row, param in enumerate(experiment.params):
            label = param.label + (f" ({param.unit})" if param.unit else "")
            ttk.Label(self.exp_form, text=label, style="Card.Small.TLabel").grid(row=row, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=str(param.default))
            if param.kind == "choice":
                widget = ttk.Combobox(self.exp_form, textvariable=var, values=list(param.choices), state="readonly",
                                      width=18)
            else:
                widget = ttk.Entry(self.exp_form, textvariable=var, width=24 if param.kind in ("text", "numbers") else 12,
                                   font=theme.font("mono"))
                widget.bind("<Return>", lambda e: self._run_experiment())
            widget.grid(row=row, column=1, sticky="ew" if param.kind in ("text", "numbers") else "w", padx=(8, 0), pady=3)
            if param.minimum is not None and param.maximum is not None:
                Tooltip(widget, theme, f"{param.minimum:g} … {param.maximum:g} {param.unit}".strip())
            self.exp_vars[param.name] = var
        self._run_experiment()

    def _run_experiment(self) -> None:
        outcome = run_experiment(self.experiment, {k: v.get() for k, v in self.exp_vars.items()})
        self.exp_result.configure(text=outcome.result, style="Card.Title.TLabel" if outcome.ok else "Card.Error.TLabel")
        rows = [("Function", f"{self.experiment.module} › {self.experiment.function}")]
        if outcome.expected:
            rows.append(("Hand check", outcome.expected))
        rows.append(("Agreement", "✓ function and hand calculation agree" if outcome.ok and outcome.expected else
                     ("—" if outcome.ok else "see message")))
        rows += [(k, str(v)) for k, v in outcome.details.items()]
        if outcome.explanation:
            rows.append(("Why it matters", outcome.explanation))
        self.exp_grid.set(rows)
        self.exp_steps.set_text("\n".join(outcome.steps) or "—")

    def _refresh_experiment(self) -> None:
        if not self.module_path:
            return
        available = experiments_for(self.module_path, self.function.qualname if self.function else "")
        if available and available[0] is not self.experiment:
            self._select_experiment(available[0])

    # -------------------------------------------------------------- tests
    def _build_tests(self, tab: ttk.Frame) -> None:
        theme = self.theme
        card = Card(tab, theme, title="Tests for this module", overline="tests/ · unittest",
                    subtitle="Test files are found by what they import. Running them starts a separate Python process "
                             "with the standard unittest runner (nothing is sent anywhere).")
        card.pack(fill="both", expand=True)
        self.tests_table = Table(card.body, theme, [("file", "Test file", 220, "w"), ("tests", "Test methods", 90, "e"),
                                                    ("names", "Examples", 520, "w")], height=6)
        self.tests_table.pack(fill="x")
        row = ttk.Frame(card.body, style="CardFlat.TFrame")
        row.pack(fill="x", pady=(theme.pad(1), theme.pad(1)))
        self.run_tests_button = ttk.Button(row, text="Run these tests", style="Accent.TButton", command=self._run_tests)
        self.run_tests_button.pack(side="left")
        self.tests_status = ttk.Label(row, text="", style="Card.Small.TLabel")
        self.tests_status.pack(side="left", padx=theme.pad(1))
        self.tests_output = ReadOnlyText(card.body, theme, mono=True, height=14, wrap="none")
        self.tests_output.pack(fill="both", expand=True)
        self._test_files: list[str] = []
        self._test_job: Optional[threading.Thread] = None

    def _refresh_tests(self) -> None:
        info = self.index.module(self.module_path or "")
        if info is None:
            return
        dotted = info.dotted
        rows, files = [], []
        for module in sorted(self.index.modules.values(), key=lambda m: m.path):
            if module.package != "tests" or not module.path.split("/")[-1].startswith("test"):
                continue
            if dotted not in module.imports and not (info.package == "tests" and module.path == info.path):
                continue
            tests = [f.qualname for f in module.all_functions() if f.name.startswith("test")]
            rows.append(((module.path, str(len(tests)), ", ".join(t.split(".")[-1] for t in tests[:5])
                          + (" …" if len(tests) > 5 else "")), ()))
            files.append(module.path)
        self._test_files = files
        self.tests_table.set_rows(rows)
        self.run_tests_button.configure(state="normal" if files else "disabled")
        self.tests_status.configure(text=f"{len(files)} test file(s) import {dotted}" if files else
                                    f"No test file imports {dotted} directly.")

    def _run_tests(self) -> None:
        if not self._test_files or (self._test_job and self._test_job.is_alive()):
            return
        root = Path(self.index.root)
        names = [f[:-3].replace("/", ".") for f in self._test_files]
        self.tests_status.configure(text="Running… " + ", ".join(names))
        self.tests_output.set_text("")
        result: dict = {}

        def work() -> None:
            try:
                # UTF-8 both ways (Windows would otherwise decode with its ANSI code page), and no console
                # window flashing up on Windows.
                env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0
                proc = subprocess.run([sys.executable, "-m", "unittest", "-v", *names], cwd=root, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=300, env=env,
                                      creationflags=flags)
                result["text"] = (proc.stdout + proc.stderr).strip()
                result["code"] = proc.returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                result["text"], result["code"] = f"Could not run tests: {exc}", -1

        def poll() -> None:
            if self._test_job and self._test_job.is_alive():
                self.after(200, poll)
                return
            if not self.winfo_exists():
                return
            self.tests_output.set_text(result.get("text", ""))
            self.tests_status.configure(text="✓ all passed" if result.get("code") == 0 else
                                        f"✕ finished with exit code {result.get('code')}",
                                        style="Card.Success.TLabel" if result.get("code") == 0 else "Card.Error.TLabel")

        self._test_job = threading.Thread(target=work, daemon=True)
        self._test_job.start()
        self.after(200, poll)

    # ------------------------------------------------------------ context
    def _refresh_context(self, cls=None) -> None:
        info = self.function
        module = self.index.module(self.module_path or "")
        self.calls_list.delete(0, "end")
        self.callers_list.delete(0, "end")
        self._callers = []
        if info:
            if self.context_title is not None:
                self.context_title.configure(text=info.qualname)
            self.context.set([("Module", info.module), ("Lines", f"{info.lineno}–{info.end_lineno}"),
                              ("Signature", info.signature), ("Docs", info.docstring.strip()[:600] or "—"),
                              ("Decorators", ", ".join(info.decorators) or "—")])
            for call in info.calls[:40]:
                self.calls_list.insert("end", call)
            self._callers = self.index.callers_of(info.name)[:40]
            for caller in self._callers:
                self.callers_list.insert("end", f"{caller.module.split('/')[-1]} › {caller.qualname}")
        elif cls:
            if self.context_title is not None:
                self.context_title.configure(text=f"class {cls.name}")
            self.context.set([("Module", cls.module), ("Lines", f"{cls.lineno}–{cls.end_lineno}"),
                              ("Bases", ", ".join(cls.bases) or "object"), ("Docs", cls.docstring.strip()[:600] or "—"),
                              ("Methods", ", ".join(m.name for m in cls.methods) or "—")])
        elif module:
            if self.context_title is not None:
                self.context_title.configure(text=module.path.split("/")[-1])
            self.context.set([("Module", module.path), ("Docs", module.docstring.strip()[:600] or "—")])

    def _open_caller(self, _e: tk.Event) -> None:
        selection = self.callers_list.curselection()
        if selection:
            caller = self._callers[selection[0]]
            self.open(caller.module, caller.qualname)

    def refresh(self) -> None:
        """Static content — nothing to refresh on the simulation clock."""
