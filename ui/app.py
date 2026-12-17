"""CubeTwin application shell: Tk root, shared engine, window manager and main loop.

One :class:`~simulation.engine.SimulationEngine` is shared by every window, so
all workspaces always show the *same* simulated satellite. Workspaces are
independent native windows (``tk.Toplevel``); each one is created at most once
and can be closed without stopping the simulation.

Main loop
---------
``_tick`` runs about 30 times per second:

1. advance the engine according to the speed setting (bounded work per frame),
2. collect new engineering events,
3. animate (every frame) and refresh (~4 Hz) the dashboard and open windows.

Simulated time never depends on how fast the UI refreshes.
"""

from __future__ import annotations

import importlib
import sys
import time
import tkinter as tk
import traceback
import webbrowser
from tkinter import messagebox, ttk
from typing import Any, Iterable, Optional

from config import APP_TITLE, ASSETS_DIR, LINKS, SLOW_MOTION_THRESHOLD, SPEED_PRESETS, SimulationSettings
from simulation.engine import ArchitectureMode, SimulationEngine
from simulation.event_bus import EngineeringEvent
from ui.theme import Theme, apply_window_appearance, enable_high_dpi

# Fixed registry of workspaces: key → (module, class). No user input reaches importlib.
WORKSPACES: dict[str, tuple[str, str]] = {
    "hardware": ("ui.hardware_window", "HardwareWindow"),
    "firmware": ("ui.firmware_window", "FirmwareWindow"),
    "twin": ("ui.digital_twin_window", "DigitalTwinWindow"),
    "software": ("ui.software_window", "SoftwareWindow"),
    "communication": ("ui.communication_window", "CommunicationWindow"),
    "source": ("ui.architecture_window", "SourceExplorerWindow"),
    "lifecycle": ("ui.lifecycle_window", "LifecycleWindow"),
    "experiments": ("ui.experiments_window", "ExperimentsWindow"),
    "tutorial": ("ui.learning_window", "TutorialWindow"),
    "compare": ("ui.comparison_window", "ComparisonWindow"),
    "about": ("ui.about_cubetwin", "AboutWindow"),
    "legal": ("ui.legal_window", "LegalWindow"),
}

ENGINEERING_WINDOWS = ("hardware", "firmware", "twin", "software")
FRAME_MS = 33
REFRESH_S = 0.25


class CubeTwinApp:
    """Owns the root window, the shared engine, the theme and all workspace windows."""

    def __init__(self, root: Optional[tk.Tk] = None, settings: Optional[SimulationSettings] = None,
                 mode: str = "dark", start_loop: bool = True) -> None:
        if root is None:
            enable_high_dpi()
            root = tk.Tk(className="CubeTwin")
        self.root = root
        root.withdraw()
        root.title(APP_TITLE)
        root.option_add("*tearOff", False)
        self.aqua = root.tk.call("tk", "windowingsystem") == "aqua"
        self.mod = "Command" if self.aqua else "Control"
        self.mod_label = "⌘" if self.aqua else "Ctrl+"
        self.theme = Theme(root, mode)
        self.engine = SimulationEngine(settings)
        self.windows: dict[str, Any] = {}
        self.errors: list[str] = []
        self.session_serial = 0
        self.live_view = False
        self._latest_by_group: dict[str, EngineeringEvent] = {}
        self._last_event_id = 0
        self._refresh_accum = 0.0
        self._force_refresh = True
        self._refresh_cycle = 0
        self._frame_index = 0
        self._pending_dt: dict[int, float] = {}  # per view: animation time not yet applied
        self._pending_refresh: dict[int, bool] = {}  # per view: data refresh waiting for its turn
        self._last_tick = time.perf_counter()
        self._after_id: Optional[str] = None
        self._closing = False
        self.icon: Optional[tk.PhotoImage] = None
        self.logo: Optional[tk.PhotoImage] = None
        self.logo_large: Optional[tk.PhotoImage] = None
        self._load_images()
        root.report_callback_exception = self._report_callback_exception
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._build_menu()
        self._bind_shortcuts()
        self._build_dashboard()
        self._place_root()
        root.deiconify()
        apply_window_appearance(root, self.theme)
        if start_loop:
            self._after_id = root.after(FRAME_MS, self._tick)

    # ---------------------------------------------------------------- assets
    def _load_images(self) -> None:
        variant = "dark" if self.theme.dark else "light"
        try:
            mark = tk.PhotoImage(master=self.root, file=str(ASSETS_DIR / f"gamyaa_mark_{variant}.png"))
            self.icon = mark
            self.logo = mark.subsample(6, 6)
            self.logo_large = tk.PhotoImage(master=self.root, file=str(ASSETS_DIR / f"gamyaa_logo_{variant}.png")).subsample(2, 2)
            self.root.iconphoto(True, mark)
        except (tk.TclError, OSError):
            self.icon = self.logo = self.logo_large = None

    def _place_root(self) -> None:
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        px = self.theme.px  # sizes follow the display scale (e.g. 150 % on Windows), clamped to the screen
        width, height = min(px(1400), sw - 40), min(px(900), sh - px(70))
        x, y = max(0, (sw - width) // 2), max(0, (sh - height) // 2 - 10)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(min(px(980), sw - 40), min(px(640), sh - px(80)))

    def _build_dashboard(self) -> None:
        from ui.dashboard import Dashboard

        self.dashboard = Dashboard(self.root, self)
        self.dashboard.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ menu
    def _build_menu(self) -> None:
        root, m = self.root, self.mod_label
        menubar = tk.Menu(root)
        if self.aqua:
            app_menu = tk.Menu(menubar, name="apple")
            menubar.add_cascade(menu=app_menu)
            app_menu.add_command(label="About CubeTwin", command=lambda: self.open_workspace("about"))
            app_menu.add_command(label="License & Legal…", command=lambda: self.open_workspace("legal"))
            app_menu.add_separator()
            try:
                root.createcommand("tk::mac::Quit", self.quit)
                root.createcommand("tk::mac::ShowPreferences", lambda: self.open_workspace("about"))
            except tk.TclError:
                pass
        sim = tk.Menu(menubar)
        sim.add_command(label="Start / Pause", accelerator="Space", command=self.toggle_run)
        sim.add_command(label="Step one timestep", accelerator=f"{m}.", command=self.step_once)
        sim.add_command(label="Reset simulation", accelerator=f"{m}⇧R" if self.aqua else "Ctrl+Shift+R",
                        command=self.reset_simulation)
        speed = tk.Menu(sim)
        self.speed_var = tk.DoubleVar(value=self.engine.settings.speed)
        for value in SPEED_PRESETS:
            speed.add_radiobutton(label=f"{value:g}×" + ("  (slow-motion learning)" if value < SLOW_MOTION_THRESHOLD else ""),
                                  variable=self.speed_var, value=value, command=lambda v=value: self.set_speed(v))
        sim.add_cascade(label="Speed", menu=speed)
        self.arch_var = tk.StringVar(value=self.engine.architecture.name)
        sim.add_separator()
        sim.add_radiobutton(label="Traditional Architecture", variable=self.arch_var, value="TRADITIONAL",
                            command=lambda: self.set_architecture(ArchitectureMode.TRADITIONAL))
        sim.add_radiobutton(label="Digital Twin Architecture", variable=self.arch_var, value="DIGITAL_TWIN",
                            command=lambda: self.set_architecture(ArchitectureMode.DIGITAL_TWIN))
        menubar.add_cascade(label="Simulation", menu=sim)
        ws = tk.Menu(menubar)
        for index, (key, label) in enumerate((("hardware", "01  Physical Hardware"), ("firmware", "02  Embedded Firmware"),
                                              ("twin", "03  Satellite Digital Twin"), ("software", "04  Application Software")), 1):
            ws.add_command(label=label, accelerator=f"{m}{index}", command=lambda k=key: self.open_workspace(k))
        ws.add_separator()
        for key, label in (("communication", "Communication Explorer"), ("source", "Architecture & Source Explorer"),
                           ("lifecycle", "Satellite Development Lifecycle"), ("experiments", "Engineering Experiments"),
                           ("tutorial", "Build Your Own Digital Twin"), ("compare", "Traditional vs Digital Twin")):
            ws.add_command(label=label, command=lambda k=key: self.open_workspace(k))
        menubar.add_cascade(label="Workspaces", menu=ws)
        view = tk.Menu(menubar)
        view.add_command(label="Engineering Architecture Live View (2×2)", accelerator=f"{m}L", command=self.open_live_view)
        view.add_command(label="Open all four layers", command=self.open_all_four)
        view.add_command(label="Reset window layout", command=self.reset_layout)
        view.add_separator()
        view.add_command(label="Dark theme", command=lambda: self.set_theme("dark"))
        view.add_command(label="Light theme", command=lambda: self.set_theme("light"))
        view.add_separator()
        view.add_command(label="Larger text", accelerator=f"{m}+", command=lambda: self.change_text_size(+0.1))
        view.add_command(label="Smaller text", accelerator=f"{m}−", command=lambda: self.change_text_size(-0.1))
        view.add_command(label="Default text size", accelerator=f"{m}0", command=lambda: self.change_text_size(0))
        menubar.add_cascade(label="View", menu=view)
        help_menu = tk.Menu(menubar, name="help") if self.aqua else tk.Menu(menubar)
        help_menu.add_command(label="Build Your Own Digital Twin (tutorial)", command=lambda: self.open_workspace("tutorial"))
        help_menu.add_command(label="About CubeTwin", command=lambda: self.open_workspace("about"))
        help_menu.add_command(label="License, Terms & Privacy", command=lambda: self.open_workspace("legal"))
        help_menu.add_separator()
        help_menu.add_command(label="CubeTwin project website", command=lambda: webbrowser.open(LINKS["CubeTwin project"]))
        menubar.add_cascade(label="Help", menu=help_menu)
        root.configure(menu=menubar)
        self.menubar = menubar

    def _bind_shortcuts(self) -> None:
        root, mod = self.root, self.mod
        root.bind_all(f"<{mod}-Key-1>", lambda e: self.open_workspace("hardware"))
        root.bind_all(f"<{mod}-Key-2>", lambda e: self.open_workspace("firmware"))
        root.bind_all(f"<{mod}-Key-3>", lambda e: self.open_workspace("twin"))
        root.bind_all(f"<{mod}-Key-4>", lambda e: self.open_workspace("software"))
        root.bind_all(f"<{mod}-l>", lambda e: self.open_live_view())
        root.bind_all(f"<{mod}-period>", lambda e: self.step_once())
        root.bind_all(f"<{mod}-Shift-R>", lambda e: self.reset_simulation())
        root.bind_all(f"<{mod}-plus>", lambda e: self.change_text_size(+0.1))
        root.bind_all(f"<{mod}-equal>", lambda e: self.change_text_size(+0.1))
        root.bind_all(f"<{mod}-minus>", lambda e: self.change_text_size(-0.1))
        root.bind_all(f"<{mod}-Key-0>", lambda e: self.change_text_size(0))
        root.bind_all("<Key-space>", self._space, add="+")

    def _space(self, event: tk.Event) -> Optional[str]:
        widget = event.widget
        if isinstance(widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Button, tk.Button, ttk.Combobox, ttk.Spinbox,
                               ttk.Checkbutton, ttk.Radiobutton, tk.Spinbox)):
            return None
        if isinstance(widget, tk.Canvas) and str(widget.cget("takefocus")) == "1":
            return None  # switches, chips and tab bars handle Space themselves
        self.toggle_run()
        return "break"

    # ---------------------------------------------------------- run control
    def toggle_run(self) -> None:
        if self.engine.running:
            self.engine.pause()
        else:
            self._last_tick = time.perf_counter()
            self.engine.start()
        self._force_refresh = True

    def start(self) -> None:
        if not self.engine.running:
            self.toggle_run()

    def pause(self) -> None:
        if self.engine.running:
            self.toggle_run()

    def step_once(self) -> None:
        self.engine.pause()
        self.engine.step()
        self._force_refresh = True

    def reset_simulation(self) -> None:
        self.engine.reset()
        self.session_serial += 1
        self._latest_by_group.clear()
        self._last_event_id = 0
        self._force_refresh = True
        for window in list(self.windows.values()):
            hook = getattr(window, "on_reset", None)
            if hook:
                hook()
        self.dashboard.on_reset()

    def set_speed(self, speed: float) -> None:
        self.engine.set_speed(speed)
        self.speed_var.set(speed)
        self._force_refresh = True

    @property
    def slow_motion(self) -> bool:
        """Slow-motion learning mode: below real-time × 1, events are revealed one by one."""
        return self.engine.settings.speed < SLOW_MOTION_THRESHOLD

    def set_architecture(self, mode: ArchitectureMode) -> None:
        self.engine.set_architecture(mode)
        self.arch_var.set(mode.name)
        self._force_refresh = True

    # ---------------------------------------------------------------- events
    def _ingest_events(self) -> None:
        bus = self.engine.bus
        if bus.last_event_id < self._last_event_id:
            self._last_event_id = 0
        for event in bus.since(self._last_event_id):
            self._latest_by_group[event.layer.group] = event
        self._last_event_id = bus.last_event_id

    def latest_event_for(self, groups: Iterable[str]) -> Optional[EngineeringEvent]:
        """Newest event among ``groups`` (layer groups such as ``"FIRMWARE"``)."""
        best = None
        for group in groups:
            event = self._latest_by_group.get(group)
            if event is not None and (best is None or event.event_id > best.event_id):
                best = event
        return best

    # --------------------------------------------------------------- windows
    def open_workspace(self, key: str, **navigate: Any) -> Any:
        """Open (or focus) a workspace window; never creates duplicates."""
        window = self.windows.get(key)
        if window is not None and window.winfo_exists():
            # deiconify is a synchronous redisplay on macOS (≈1.7 s per window with Tk 9): only when needed.
            if window.state() != "normal":
                window.deiconify()
            window.lift()
            window.focus_force()
        else:
            module_name, class_name = WORKSPACES[key]
            cls = getattr(importlib.import_module(module_name), class_name)
            window = cls(self)
            self.windows[key] = window
            self._force_refresh = True
            try:
                window.refresh_common()
                window.refresh()
            except Exception:  # pragma: no cover - reported, not fatal
                self._record_error(traceback.format_exc())
        if navigate:
            window.navigate(**navigate)
        return window

    def window_closed(self, key: str) -> None:
        self.windows.pop(key, None)

    def open_source(self, module: str, function: str = "") -> None:
        """Jump to the source file and function that produced an event."""
        self.open_workspace("source", module=module, function=function)

    def open_all_four(self) -> None:
        for key in ENGINEERING_WINDOWS:
            self.open_workspace(key)

    def open_live_view(self) -> None:
        """Engineering Architecture Live View: the four layer windows tiled 2×2."""
        self.live_view = True
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        top = 32 if self.aqua else 0
        chrome = 30 if self.aqua else 38
        width = sw // 2
        height = (sh - top) // 2
        for index, key in enumerate(ENGINEERING_WINDOWS):
            window = self.open_workspace(key)
            window.minsize(520, 340)
            column, row = index % 2, index // 2
            window.geometry(f"{width - 2}x{height - chrome}+{column * width}+{top + row * height}")
            window.lift()

    def reset_layout(self) -> None:
        """Close every workspace and restore the dashboard to its default place."""
        for key in list(self.windows):
            self.windows[key].close()
        self.live_view = False
        self._place_root()
        self.root.lift()

    # ------------------------------------------------------------ appearance
    def set_theme(self, mode: str) -> None:
        """Switch dark/light; windows are rebuilt so every colour follows."""
        if (mode == "dark") == self.theme.dark:
            return
        open_keys = [k for k, w in self.windows.items() if w.winfo_exists()]
        geometries = {k: self.windows[k].geometry() for k in open_keys}
        for key in open_keys:
            self.windows[key].close()
        self.theme.set_mode(mode)
        self._load_images()
        self.dashboard.destroy()
        self._build_dashboard()
        apply_window_appearance(self.root, self.theme)
        for key in open_keys:
            window = self.open_workspace(key)
            window.geometry(geometries[key])
        self._force_refresh = True

    def change_text_size(self, delta: float) -> None:
        scale = 1.0 if delta == 0 else round(self.theme.text_scale + delta, 2)
        self.theme.set_text_scale(scale)
        self._force_refresh = True

    # ------------------------------------------------------------- main loop
    def _tick(self) -> None:
        if self._closing:
            return
        now = time.perf_counter()
        dt = min(0.25, max(0.0, now - self._last_tick))
        self._last_tick = now
        try:
            self.engine.advance(dt)
        except Exception:
            self.engine.pause()
            self._record_error(traceback.format_exc())
        self._ingest_events()
        self._refresh_accum += dt
        do_refresh = self._force_refresh or self._refresh_accum >= REFRESH_S
        if do_refresh:
            self._refresh_accum = 0.0
            self._force_refresh = False
        self._update_views(dt, do_refresh)
        # Deadline scheduling: aim for a steady frame period. Repainting happens while we wait,
        # so a fixed after(FRAME_MS) would add the paint time on top of every frame.
        done = time.perf_counter()
        due = getattr(self, "_frame_due", now) + FRAME_MS / 1000
        if due < done:
            due = done + 0.004  # running behind: never spiral, just yield briefly to the painter
        self._frame_due = due
        self._after_id = self.root.after(max(1, int((due - done) * 1000)), self._tick)

    def mark_dirty(self) -> None:
        """Refresh all views on the next frame (after a user action changed state)."""
        self._force_refresh = True

    def _focused_window(self) -> Optional[tk.Misc]:
        try:
            widget = self.root.focus_get()
            return widget.winfo_toplevel() if widget is not None else None
        except (KeyError, tk.TclError):
            return None

    def _update_views(self, dt: float, refresh: bool, stagger: bool = True) -> None:
        """Animate and refresh every open view.

        Every window that repaints in a frame costs a roughly fixed compositing price (on macOS about
        as much as all of our Python work), however small the change. So the focused window updates on
        every frame, while background windows take turns: each animates on every ``stride``-th frame
        with the time accumulated since its last turn (motion keeps its real speed), and applies data
        refreshes on its turn so a window repaints once per turn, not twice.
        """
        targets: list[Any] = [self.dashboard] + [w for w in self.windows.values()]
        focused = self._focused_window()
        if refresh:
            self._refresh_cycle += 1
        self._frame_index += 1
        background_count = sum(1 for view in targets if view is not focused)
        stride = 1 if not stagger or background_count == 0 else 2 if background_count <= 2 else 3
        live = {id(view) for view in targets}
        for table in (self._pending_dt, self._pending_refresh):
            for stale in [k for k in table if k not in live]:
                del table[stale]
        for index, view in enumerate(targets):
            try:
                if not view.winfo_exists():
                    continue
                key = id(view)
                background = view is not focused
                # Background workspace windows refresh their (expensive) charts at half rate.
                if refresh and not (background and view is not self.dashboard and focused is not None
                                    and self._refresh_cycle % 2):
                    self._pending_refresh[key] = True
                elapsed = self._pending_dt.get(key, 0.0) + dt
                if background and (self._frame_index + index) % stride:
                    self._pending_dt[key] = elapsed
                    continue
                self._pending_dt[key] = 0.0
                if view is not self.dashboard:
                    view.animate_common(elapsed)
                view.animate(elapsed)
                if self._pending_refresh.pop(key, False):
                    if view is not self.dashboard:
                        view.refresh_common()
                    view.refresh()
            except tk.TclError:
                continue
            except Exception:
                self._record_error(traceback.format_exc())

    def pump(self, seconds: float = 0.0, steps: int = 0) -> None:
        """Run the update cycle synchronously (used by GUI smoke tests); every view updates."""
        for _ in range(steps):
            self.engine.step()
        self._ingest_events()
        self._update_views(seconds, True, stagger=False)
        self.root.update_idletasks()
        self.root.update()

    # ----------------------------------------------------------------- errors
    def _record_error(self, text: str) -> None:
        if text in self.errors:
            return
        self.errors.append(text)
        sys.stderr.write(text)
        if hasattr(self, "dashboard"):
            last = text.strip().splitlines()[-1] if text.strip() else "unknown error"
            self.dashboard.show_error(last)

    def _report_callback_exception(self, exc: type, value: BaseException, tb: Any) -> None:
        self._record_error("".join(traceback.format_exception(exc, value, tb)))

    def quit(self) -> None:
        self._closing = True
        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
        self.engine.close()
        self.engine.ground.store.close()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def confirm(self, title: str, message: str) -> bool:
        return messagebox.askyesno(title, message, parent=self.root)


def run(mode: str = "dark") -> None:
    """Create the application and enter the Tk main loop."""
    app = CubeTwinApp(mode=mode)
    app.root.mainloop()
