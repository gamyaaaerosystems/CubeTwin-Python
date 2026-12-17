"""Workspace window base class — every learning workspace is a native Toplevel window.

All workspaces share:

* a header with layer number, title, subtitle, architecture and run status,
* an *activity strip* showing the latest runtime event of this layer, with a
  one-click jump to the source file and function that produced it,
* ``refresh()`` (about 4× per second) and ``animate(dt)`` (every frame) hooks.

Windows never cache engine sub-objects: ``engine.reset()`` rebuilds them, so
windows always access ``self.engine.hardware`` etc. at use time.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Optional

from simulation.event_bus import EngineeringEvent
from simulation.simulation_clock import format_sim_time
from ui.components import FitScroll, Tooltip, fit_wraps, set_tag, tag_label
from ui.overview import fit_text
from ui.premium import fade_in, install_tab_bar
from ui.theme import LAYER_COLOR, STATUS_COLOR, apply_window_appearance, blend

if TYPE_CHECKING:
    from ui.app import CubeTwinApp


class WorkspaceWindow(tk.Toplevel):
    """Base class for all workspace windows."""

    key = "workspace"
    number = ""
    title_text = "Workspace"
    subtitle = ""
    accent = "blue"
    groups: tuple[str, ...] = ()
    default_size = (1220, 800)
    min_size = (780, 500)

    def __init__(self, app: "CubeTwinApp") -> None:
        super().__init__(app.root)
        self.app = app
        self.theme = app.theme
        self.configure(bg=self.theme.c("bg"))
        self.title(f"CubeTwin · {self.title_text}")
        px = self.theme.px  # sizes follow the display scale (e.g. 150 % on Windows), clamped to the screen
        width = min(px(self.default_size[0]), self.winfo_screenwidth() - 60)
        height = min(px(self.default_size[1]), self.winfo_screenheight() - px(90))
        self.geometry(f"{width}x{height}")
        self.minsize(min(px(self.min_size[0]), width), min(px(self.min_size[1]), height))
        self.protocol("WM_DELETE_WINDOW", self.close)
        apply_window_appearance(self, self.theme)
        if app.icon is not None:
            try:
                self.iconphoto(False, app.icon)
            except tk.TclError:
                pass
        self._latest_event: Optional[EngineeringEvent] = None
        self._build_header()
        # Content fills the window; if a small screen cannot fit it, the window scrolls instead of clipping.
        self.scroller = FitScroll(self, self.theme)
        self.scroller.pack(fill="both", expand=True)
        self.content = ttk.Frame(self.scroller.interior, style="App.TFrame",
                                 padding=(self.theme.pad(2.5), self.theme.pad(1.5), self.theme.pad(2.5), self.theme.pad(2)))
        self.content.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda e: self.close())
        self.bind("<Command-w>" if self.tk.call("tk", "windowingsystem") == "aqua" else "<Control-w>",
                  lambda e: self.close())
        self.build(self.content)
        fit_wraps(self.content)  # fixed design wrap widths → the width each label really gets
        notebook = getattr(self, "notebook", None)
        self.tab_bar = install_tab_bar(notebook, self.theme, self.accent) if isinstance(notebook, ttk.Notebook) else None
        fade_in(self)

    # ----------------------------------------------------------------- header
    def _build_header(self) -> None:
        theme, p = self.theme, self.theme.p
        header = ttk.Frame(self, style="App.TFrame", padding=(theme.pad(2.5), theme.pad(2), theme.pad(2.5), theme.pad(1)))
        header.pack(fill="x")
        # Status first, so it always keeps its room on the right.
        right = ttk.Frame(header, style="App.TFrame")
        right.pack(side="right", anchor="n", pady=(4, 0))
        self.time_label = ttk.Label(right, text="", style="App.Mono.TLabel")
        self.time_label.pack(side="right", padx=(theme.pad(1.25), 0))
        self.run_tag = tag_label(right, theme, "PAUSED", "text2", "bg")
        self.run_tag.pack(side="right", padx=(theme.pad(0.75), 0))
        self.arch_tag = tag_label(right, theme, "", "twin", "bg")
        self.arch_tag.pack(side="right")
        Tooltip(self.arch_tag, theme, "Active architecture. Switch it from the dashboard.")
        left = ttk.Frame(header, style="App.TFrame")
        left.pack(side="left", fill="x", expand=True)
        if self.number:
            color = theme.c(self.accent)
            d = max(theme.px(40), theme.font("small_bold").measure(self.number) + theme.pad(1.5))
            badge = tk.Canvas(left, width=d, height=d, bg=p.bg, highlightthickness=0, bd=0)
            badge.create_oval(1, 1, d - 1, d - 1, fill=blend(color, p.bg, 0.16), outline=blend(color, p.bg, 0.45))
            badge.create_text(d / 2, d / 2, text=self.number, fill=color, font=theme.font("small_bold"))
            badge.pack(side="left", padx=(0, theme.pad(1.5)), anchor="n", pady=(2, 0))
        titles = ttk.Frame(left, style="App.TFrame")
        titles.pack(side="left", fill="x", expand=True)
        title = ttk.Label(titles, text=self.title_text, style="App.Title.TLabel", justify="left")
        title.pack(anchor="w")
        title.wrap_managed = True
        titles.bind("<Configure>", lambda e: title.configure(wraplength=max(120, e.width - 8)), add="+")
        if self.subtitle:
            subtitle = ttk.Label(titles, text=self.subtitle, style="App.Small.TLabel", wraplength=760, justify="left")
            subtitle.pack(anchor="w", pady=(2, 0))
            subtitle.wrap_managed = True
            titles.bind("<Configure>", lambda e: subtitle.configure(
                wraplength=max(120, min(theme.px(900), e.width - 8))), add="+")
        # Activity strip: one quiet line that says what this layer just did.
        strip = tk.Frame(self, bg=p.panel)
        strip.pack(fill="x", padx=theme.pad(2.5), pady=(theme.pad(0.75), 0))
        self.activity_dot = tk.Label(strip, text="●", bg=p.panel, fg=p.text3, font=theme.font("small"))
        self.activity_dot.pack(side="left", padx=(theme.pad(1.5), 4), pady=7)
        tk.Label(strip, text="LIVE", bg=p.panel, fg=p.text3, font=theme.font("caption_bold")).pack(side="left")
        self.activity_source = ttk.Button(strip, text="View source ›", style="Ghost.TButton", command=self._open_activity_source)
        self.activity_source.pack(side="right", padx=4)
        self.activity_text = tk.Label(strip, text="Waiting for activity in this layer…", bg=p.panel, fg=p.text2,
                                      font=theme.font("small"), anchor="w")
        self.activity_text.pack(side="left", fill="x", expand=True, padx=theme.pad(1.25))
        self._activity_full = self.activity_text.cget("text")
        self.activity_text.bind("<Configure>", lambda e: self._fit_activity(), add="+")
        self._pulse = 0.0

    def _fit_activity(self) -> None:
        """One line, shortened with an ellipsis (never cut mid-word at the window edge)."""
        width = self.activity_text.winfo_width() - 6
        if width > 24:
            text = fit_text(self.theme.font("small"), self._activity_full, width)
            if self.activity_text.cget("text") != text:
                self.activity_text.configure(text=text)

    def _open_activity_source(self) -> None:
        if self._latest_event is not None:
            self.app.open_source(self._latest_event.module, self._latest_event.function)

    def refresh_common(self) -> None:
        """Update header status and the activity strip."""
        engine, theme = self.app.engine, self.theme
        from simulation.engine import ArchitectureMode

        arch = engine.architecture
        set_tag(self.arch_tag, theme, "DIGITAL TWIN ARCHITECTURE" if arch is ArchitectureMode.DIGITAL_TWIN
                else "TRADITIONAL ARCHITECTURE", "twin" if arch is ArchitectureMode.DIGITAL_TWIN else "blue", "bg")
        set_tag(self.run_tag, theme, "RUNNING" if engine.running else "PAUSED",
                "success" if engine.running else "text2", "bg")
        self.time_label.configure(text=f"SIM {format_sim_time(engine.time_s)}")
        if not self.groups:
            return
        event = self.app.latest_event_for(self.groups)
        if event is not None and event is not self._latest_event:
            self._latest_event = event
            self._activity_full = f"{format_sim_time(event.sim_time)}   {event.module} › {event.function}   —   {event.summary}"
            self.activity_text.configure(
                fg=theme.c(STATUS_COLOR.get(event.status.value, "text2")) if event.status.value in ("WARNING", "ERROR")
                else theme.c("text"))
            self._fit_activity()
            self._pulse = 1.0
            self.on_event_highlight(event)

    def animate_common(self, dt: float) -> None:
        if self._pulse > 0:
            self._pulse = max(0.0, self._pulse - dt * 1.6)
            group = self._latest_event.layer.group if self._latest_event else "SIMULATION"
            color = self.theme.c(LAYER_COLOR.get(group, "blue"))
            self.activity_dot.configure(fg=blend(color, self.theme.c("panel"), 0.25 + 0.75 * self._pulse))

    # ---------------------------------------------------------------- helpers
    def notice(self, parent: tk.Misc, text: str, token: str = "amber", title: str = "") -> tk.Frame:
        """A calm, full-width notice with a coloured edge (disclaimers, safety notes)."""
        p = self.theme.p
        color = self.theme.c(token)
        bg = blend(color, p.bg, 0.08)
        frame = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=blend(color, p.bg, 0.3))
        tk.Frame(frame, bg=color, width=3).pack(side="left", fill="y")
        head = None
        if title:
            head = tk.Label(frame, text=title, bg=bg, fg=color, font=self.theme.font("caption_bold"))
            head.pack(side="left", padx=(self.theme.pad(1.25), 0), pady=6, anchor="n")
        label = tk.Label(frame, text=text, bg=bg, fg=p.text2, font=self.theme.font("small"), anchor="w", justify="left")
        label.pack(side="left", fill="x", expand=True, padx=self.theme.pad(1.25), pady=6)

        def wrap(width: int) -> None:  # whatever is left beside the edge and the title, at any text size
            used = 3 + 2 + (head.winfo_reqwidth() + self.theme.pad(1.25) if head else 0) + 2 * self.theme.pad(1.25)
            label.configure(wraplength=max(160, width - used - 6))
        frame.bind("<Configure>", lambda e: wrap(e.width), add="+")
        return frame

    def show_source(self, module: str, function: str = "") -> None:
        self.app.open_source(module, function)

    # ------------------------------------------------------------------ hooks
    def build(self, parent: ttk.Frame) -> None:
        """Create the window content (override)."""

    def refresh(self) -> None:
        """Update live content (override); called ~4× per second."""

    def animate(self, dt: float) -> None:
        """Advance animations (override); called every frame."""

    def on_event_highlight(self, event: EngineeringEvent) -> None:
        """React to the newest event of this window's layers (override)."""

    def navigate(self, **kwargs) -> None:
        """Deep-link into the workspace (override)."""

    def close(self) -> None:
        self.app.window_closed(self.key)
        self.destroy()
