"""Satellite Engineering Lifecycle — from mission concept to end-of-life.

An interactive timeline of eighteen stages with illustrative review gates,
plus the engineering roles and how they collaborate. Selecting a stage shows
its purpose, activities, inputs/outputs, risks, review criteria, the Digital
Twin's contribution and the related modules of this project.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from curriculum.lifecycle import COLLABORATION, GATE_NOTE, GATES, ROLES, STAGES, Stage
from ui.fast_canvas import FastCanvas
from ui.components import Card, KeyValueGrid, ScrollFrame
from ui.premium import _Animator
from ui.theme import blend
from ui.workspace import WorkspaceWindow

PHASE_TOKENS = {"Pre-phase A": "violet", "Phase A": "blue", "Phase A/B": "blue", "Phase B": "twin", "Phase C": "twin",
                "Phase C/D": "amber", "Phase D": "amber", "Phase E": "success", "Phase F": "text2"}


class LifecycleTimeline(_Animator, FastCanvas):
    """Horizontal, scrollable timeline of stages with gate diamonds and an animated selection."""

    NODE_W = 118

    def __init__(self, parent: tk.Misc, window: "LifecycleWindow") -> None:
        theme = window.theme
        tk.Canvas.__init__(self, parent, height=150, bg=theme.c("panel"), highlightthickness=0, bd=0, takefocus=1)
        self.window, self.theme = window, theme
        self.selected = 0
        self._marker_x = None
        self._target_x = 0.0
        self.scrollbar = ttk.Scrollbar(parent, orient="horizontal", command=self.xview)
        self.configure(xscrollcommand=self.scrollbar.set)
        self._y = 62.0
        self._r = 13.0
        self._bottom = 140.0
        self.bind("<Configure>", lambda e: self.draw())
        theme.on_text_scale(lambda: self.winfo_exists() and self.draw())
        self.bind("<Left>", lambda e: self.window.select(max(0, self.selected - 1)))
        self.bind("<Right>", lambda e: self.window.select(min(len(STAGES) - 1, self.selected + 1)))

    def _x(self, i: int) -> float:
        return self.NODE_W / 2 + 10 + i * self.NODE_W  # half a node of margin: edge labels stay inside

    def _measure(self) -> None:
        """Spacing from the fonts: no word is split, and phase and gate labels never touch."""
        theme = self.theme
        cap, bold = theme.font("caption"), theme.font("caption_bold")
        longest_word = max(cap.measure(word) for s in STAGES for word in s.name.split())
        phase = max(cap.measure(s.phase) for s in STAGES)
        gate = max((bold.measure(s.gate.split(" ")[0]) for s in STAGES if s.gate), default=0)
        self.NODE_W = max(theme.px(118), longest_word + 18, phase + gate + 16)
        ls = cap.metrics("linespace")
        self._r = theme.px(13)
        self._y = 8 + ls + 8 + self._r
        self._bottom = self._y + self._r + 8 + 3 * ls + 8
        height = int(self._bottom + 12)
        if int(self.cget("height")) != height:
            self.configure(height=height)

    def draw(self) -> None:
        c, theme, p = self, self.theme, self.theme.p
        c.delete("all")
        self._measure()
        y, r = self._y, self._r
        total = self._x(len(STAGES) - 1) + self.NODE_W / 2 + 10
        c.configure(scrollregion=(0, 0, total, int(self.cget("height"))))
        c.create_line(self._x(0), y, self._x(len(STAGES) - 1), y, fill=p.border_strong, width=3, capstyle="round")
        for i, stage in enumerate(STAGES):
            x = self._x(i)
            color = theme.c(PHASE_TOKENS.get(stage.phase, "blue"))
            tag = f"stage_{i}"
            c.create_oval(x - r, y - r, x + r, y + r, fill=blend(color, p.panel, 0.22), outline=color, width=2, tags=(tag,))
            c.create_text(x, y, text=str(stage.number), fill=p.text, font=theme.font("small_bold"), tags=(tag,))
            c.create_text(x, y + r + 8, text=stage.name, fill=p.text2, font=theme.font("caption"), width=self.NODE_W - 12,
                          anchor="n", justify="center", tags=(tag,))
            c.create_text(x, y - r - 8, text=stage.phase, fill=blend(color, p.panel, 0.75), font=theme.font("caption"),
                          anchor="s", tags=(tag,))
            c.tag_bind(tag, "<Button-1>", lambda e, k=i: (self.focus_set(), self.window.select(k)))
            c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))
            if stage.gate:
                gx = x + self.NODE_W / 2
                d = theme.px(9)
                c.create_polygon(gx, y - d, gx + d, y, gx, y + d, gx - d, y, fill=p.amber, outline="", tags=(f"gate_{i}",))
                c.create_text(gx, y - r - 8, text=stage.gate.split(" ")[0], fill=p.amber, font=theme.font("caption_bold"),
                              anchor="s")
        self._marker_x = None
        self.highlight(self.selected, animate=False)

    def highlight(self, index: int, animate: bool = True) -> None:
        self.selected = index
        self._target_x = self._x(index)
        if self._marker_x is None or not animate:
            self._marker_x = self._target_x
            self._paint_marker()
            return
        self._start_animation()
        x0, x1 = self.canvasx(0), self.canvasx(self.winfo_width())
        if not x0 + 60 < self._target_x < x1 - 60:
            total = self._x(len(STAGES) - 1) + self.NODE_W / 2 + 10
            self.xview_moveto(max(0.0, (self._target_x - self.winfo_width() / 2) / total))

    def _tick(self) -> bool:
        self._marker_x += (self._target_x - self._marker_x) * 0.3
        done = abs(self._target_x - self._marker_x) < 0.5
        if done:
            self._marker_x = self._target_x
        self._paint_marker()
        return not done

    def _paint_marker(self) -> None:
        self.delete("marker")
        x, y, ring = self._marker_x, self._y, self._r + self.theme.px(6)
        accent = self.theme.c("amber")
        self.create_oval(x - ring, y - ring, x + ring, y + ring, outline=accent, width=2, tags=("marker",))
        self.create_line(x - 30, self._bottom, x + 30, self._bottom, fill=accent, width=3, capstyle="round",
                         tags=("marker",))


class LifecycleWindow(WorkspaceWindow):
    key = "lifecycle"
    number = "LC"
    title_text = "Satellite Engineering Lifecycle"
    subtitle = "From Mission Concept to End-of-Life — stages, review gates, roles and where the Digital Twin helps."
    accent = "amber"
    groups = ()
    default_size = (1300, 860)

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        stages_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        roles_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        gates_tab = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
        self.notebook.add(stages_tab, text="Lifecycle stages")
        self.notebook.add(gates_tab, text="Review gates")
        self.notebook.add(roles_tab, text="Engineering roles")
        # ---------------------------------------------------------- stages
        timeline_card = Card(stages_tab, theme, title="18 stages", overline="Click a stage · ← → to move", padding=1.25)
        timeline_card.pack(fill="x")
        self.timeline = LifecycleTimeline(timeline_card.body, self)
        self.timeline.pack(fill="x")
        self.timeline.scrollbar.pack(fill="x")
        scroll = ScrollFrame(stages_tab, theme)
        scroll.pack(fill="both", expand=True, pady=(theme.pad(1.25), 0))
        body = scroll.interior
        body.columnconfigure(0, weight=3, uniform="s")
        body.columnconfigure(1, weight=2, uniform="s")
        self.stage_card = Card(body, theme, title="—", overline="Selected stage")
        self.stage_card.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.stage_grid = KeyValueGrid(self.stage_card.body, theme, key_width=20)
        self.stage_grid.pack(fill="x")
        side = ttk.Frame(body, style="App.TFrame")
        side.grid(row=0, column=1, sticky="nsew")
        twin = Card(side, theme, title="Digital Twin contribution", overline="How the twin helps here", accent="twin")
        twin.pack(fill="x")
        self.twin_label = ttk.Label(twin.body, text="", style="Card.Body.TLabel", wraplength=420, justify="left")
        self.twin_label.pack(anchor="w")
        gate = Card(side, theme, title="Review gate", overline="At the end of this stage", accent="amber")
        gate.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.gate_label = ttk.Label(gate.body, text="", style="Card.Body.TLabel", wraplength=420, justify="left")
        self.gate_label.pack(anchor="w")
        modules = Card(side, theme, title="In this project", overline="Related modules — click to read the code")
        modules.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.module_links = ttk.Frame(modules.body, style="CardFlat.TFrame")
        self.module_links.pack(fill="x")
        roles = Card(side, theme, title="Who is involved", overline="Roles")
        roles.pack(fill="x", pady=(theme.pad(1.25), 0))
        self.roles_label = ttk.Label(roles.body, text="", style="Card.Body.TLabel", wraplength=420, justify="left")
        self.roles_label.pack(anchor="w")
        # ---------------------------------------------------------- gates
        self.notice(gates_tab, GATE_NOTE, "amber", "Illustrative").pack(fill="x", pady=(0, theme.pad(1.25)))
        gates = Card(gates_tab, theme, title="Illustrative aerospace review gates",
                     subtitle="No flight-readiness or certification results are generated by this application.")
        gates.pack(fill="both", expand=True)
        grid = KeyValueGrid(gates.body, theme, key_width=8)
        grid.pack(fill="x")
        stage_of = {s.gate.split(" ")[0]: s for s in STAGES if s.gate}
        rows = []
        for code, g in GATES.items():
            where = stage_of.get(code)
            rows.append((code, f"{g.name} — {g.question}" + (f"  (after stage {where.number}: {where.name})" if where else "")))
        grid.set(rows)
        # ---------------------------------------------------------- roles
        roles_scroll = ScrollFrame(roles_tab, theme)
        roles_scroll.pack(fill="both", expand=True)
        rb = roles_scroll.interior
        collab = Card(rb, theme, title="How engineers collaborate", accent="twin")
        collab.pack(fill="x")
        ttk.Label(collab.body, text=COLLABORATION, style="Card.Body.TLabel", wraplength=1000, justify="left").pack(anchor="w")
        grid_card = Card(rb, theme, title="Engineering roles", overline=f"{len(ROLES)} roles")
        grid_card.pack(fill="x", pady=(theme.pad(1.25), 0))
        role_grid = KeyValueGrid(grid_card.body, theme, key_width=26)
        role_grid.pack(fill="x")
        role_grid.set([(role, f"{text}  ·  Stages: " + ", ".join(str(s.number) for s in STAGES if role in s.roles))
                       for role, text in ROLES.items()])
        self.select(0)

    def select(self, index: int) -> None:
        stage: Stage = STAGES[index]
        self.timeline.highlight(index)
        if self.stage_card.title_label is not None:
            self.stage_card.title_label.configure(text=f"{stage.number:02d} · {stage.name}")
        join = "\n".join
        self.stage_grid.set([
            ("Phase", stage.phase), ("Purpose", stage.purpose), ("Activities", join(f"• {a}" for a in stage.activities)),
            ("Engineering responsibilities", stage.responsibilities), ("Inputs", join(f"• {a}" for a in stage.inputs)),
            ("Outputs", join(f"• {a}" for a in stage.outputs)), ("Deliverables", join(f"• {a}" for a in stage.deliverables)),
            ("Dependencies", join(f"• {a}" for a in stage.dependencies)), ("Required skillsets", ", ".join(stage.skills)),
            ("Typical tools", ", ".join(stage.tools)), ("Verification responsibilities", stage.verification),
            ("Risks", join(f"• {a}" for a in stage.risks)), ("Review criteria", join(f"• {a}" for a in stage.review_criteria)),
        ])
        self.twin_label.configure(text=stage.twin_contribution)
        if stage.gate:
            codes = [c.strip() for c in stage.gate.replace("(where applicable)", "").split("/")]
            text = "\n".join(f"{c} — {GATES[c].name}: {GATES[c].question}" for c in codes if c in GATES)
            self.gate_label.configure(text=text + ("\n(where applicable)" if "applicable" in stage.gate else ""))
        else:
            self.gate_label.configure(text="No formal gate — progress is reviewed within the phase.")
        for child in self.module_links.winfo_children():
            child.destroy()
        for module in stage.project_modules:
            target = module if module.endswith(".py") else None
            button = ttk.Button(self.module_links, text=f"{module} ›", style="Link.TButton",
                                command=(lambda m=target: self.app.open_source(m)) if target else
                                (lambda m=module: self.app.open_workspace("source") or
                                 self.app.windows["source"].filter_var.set(m)))
            button.pack(anchor="w")
        self.roles_label.configure(text="\n".join(f"• {r}" for r in stage.roles))

    def refresh(self) -> None:
        """Static teaching content."""
