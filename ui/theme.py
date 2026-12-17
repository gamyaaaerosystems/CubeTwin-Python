"""Theme — design tokens, fonts and ttk styles for a calm, premium engineering UI.

Design language
---------------
* Restrained dark theme by default (scientific-workstation feel) with a
  complementary light theme.
* One accent per meaning, used consistently everywhere:
    - engineering blue  → data, telemetry, received values
    - Digital Twin teal → twin, estimates
    - violet            → commands and forecasts
    - amber             → electrical power, warnings, stale data
    - red               → errors, invalid values
    - green             → success, acknowledgements
    - neutral silver    → simulator ground truth
* Native system fonts (SF Pro on macOS, Segoe UI on Windows, a good sans on
  Linux) and a monospace font for code, packets and numbers.
* Named fonts: changing the text size updates every widget live.

The ``clam`` ttk theme is used as the base on every platform because it honours
custom colours (the native macOS theme ignores most of them).
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import ttk
from typing import Callable


@dataclass(frozen=True)
class Palette:
    """Colour tokens."""

    name: str
    bg: str
    panel: str
    elevated: str
    hover: str
    selection: str
    text: str
    text2: str
    text3: str
    border: str
    border_strong: str
    blue: str
    twin: str
    violet: str
    amber: str
    success: str
    warning: str
    error: str
    truth: str
    code_bg: str
    code_text: str
    syn_keyword: str
    syn_string: str
    syn_comment: str
    syn_number: str
    syn_builtin: str
    syn_def: str
    syn_decorator: str
    chart_grid: str
    chart_axis: str
    shade: str


DARK = Palette(
    # Deep-space indigo: quiet surfaces, hairline borders, vivid status colours.
    name="dark", bg="#0B0E26", panel="#12163A", elevated="#191E48", hover="#20275A", selection="#28336F",
    text="#F1F2FB", text2="#A4AAD0", text3="#6C7299", border="#1D2350", border_strong="#2D3570",
    blue="#4E9BFF", twin="#4FD8C6", violet="#A98CFF", amber="#FFC94A", success="#3DD68C", warning="#FF9F45",
    error="#FF5D6C", truth="#D8DBF0", code_bg="#0E1232", code_text="#DCE0F6",
    syn_keyword="#C3A6FF", syn_string="#9BE3A6", syn_comment="#6C7299", syn_number="#FFB97A", syn_builtin="#7CC8FF",
    syn_def="#8AB4FF", syn_decorator="#FFC94A", chart_grid="#1A2049", chart_axis="#3A4378", shade="#151A42",
)

LIGHT = Palette(
    # Apple-like light: neutral greys, white cards, system blue.
    name="light", bg="#F5F5F7", panel="#FFFFFF", elevated="#F2F3F7", hover="#E9ECF3", selection="#DCE7FF",
    text="#1D1D1F", text2="#545A6E", text3="#8B90A3", border="#E4E6ED", border_strong="#C9CDD8",
    blue="#0071E3", twin="#0E9384", violet="#6E4BD8", amber="#B7791F", success="#1F9D55", warning="#C26A00",
    error="#D92D20", truth="#4B5366", code_bg="#F7F8FA", code_text="#1D2939",
    syn_keyword="#8A3FC2", syn_string="#2E7D32", syn_comment="#7B8A9C", syn_number="#B5520C", syn_builtin="#0B6BB0",
    syn_def="#2F5FD0", syn_decorator="#A0640B", chart_grid="#EEF0F4", chart_axis="#BFC5D2", shade="#F0F2F6",
)

# Provenance of values → colour token name and short tag.
KIND_STYLE = {
    "SIMULATED": ("truth", "GROUND TRUTH"),
    "RECEIVED": ("blue", "RECEIVED"),
    "ESTIMATED": ("twin", "ESTIMATED"),
    "FORECAST": ("violet", "FORECAST"),
    "STALE": ("amber", "STALE"),
    "INVALID": ("error", "INVALID"),
    "UNAVAILABLE": ("text3", "UNAVAILABLE"),
}

LAYER_COLOR = {
    "HARDWARE": "amber", "FIRMWARE": "blue", "DOWNLINK": "violet", "UPLINK": "violet", "COMMUNICATION": "violet",
    "TWIN": "twin", "SOFTWARE": "success", "SIMULATION": "text2",
}

STATUS_COLOR = {"INFO": "text2", "OK": "success", "WARNING": "warning", "ERROR": "error"}


def blend(color_a: str, color_b: str, amount: float) -> str:
    """Mix ``color_a`` into ``color_b``; ``amount`` 1.0 = only ``color_a``."""
    a = [int(color_a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(x * amount + y * (1 - amount)) for x, y in zip(a, b)]
    return "#" + "".join(f"{max(0, min(255, v)):02X}" for v in mixed)


# Base text sizes in *design pixels*. The whole layout is drawn on the same grid, so text and boxes stay in
# proportion on every platform; ``Theme.ui_scale`` turns design pixels into screen pixels.
BASE_SIZES = {"display": 27, "title": 19, "heading": 14, "body": 13, "small": 12, "caption": 11, "mono": 12,
              "metric": 21, "metric_small": 15}


def display_scale(root: tk.Misc) -> float:
    """Screen pixels per design pixel.

    macOS: one point is one logical pixel and Retina is handled by the system, so the scale is 1. Tk 9 reports
    ``tk scaling`` 1.333 there (Tk 8.6 reported 1.0), which made every font a third larger than native; it is
    pinned back to 1.0 so Python 3.10 → 3.14 all look the same.
    Windows / Linux: ``tk scaling`` is DPI / 72, so 96 DPI (100 %) gives 1.0, 120 DPI (125 %) 1.25, 144 DPI
    (150 %) 1.5 — fonts, spacing and the main sizes follow, and the window stays sharp.
    ``CUBETWIN_UI_SCALE`` overrides the value (e.g. 1.25) for very large or very small screens.
    """
    try:
        if root.tk.call("tk", "windowingsystem") == "aqua":
            root.tk.call("tk", "scaling", 1.0)
            scale = 1.0
        else:
            scale = float(root.tk.call("tk", "scaling")) * 72.0 / 96.0
    except (tk.TclError, ValueError):
        scale = 1.0
    override = os.environ.get("CUBETWIN_UI_SCALE", "").strip()
    if override:
        try:
            scale = float(override)
        except ValueError:
            pass
    return max(0.75, min(3.0, round(scale, 3)))


def font_compensation(root: tk.Misc, family: str) -> float:
    """Factor that makes a requested pixel size render at that size.

    Tk 9 on macOS draws every font 4/3 larger than requested (whatever ``tk scaling`` says), so a 13 px body
    came out at 17 px and every label outgrew its box. Measured, not assumed from the version: a UI font's line
    height is about 1.2 × its pixel size; well above that means the inflation is present.
    """
    if root.tk.call("tk", "windowingsystem") != "aqua":
        return 1.0
    try:
        probe = tkfont.Font(root=root, family=family, size=-100)
        ratio = probe.metrics("linespace") / 100.0
    except tk.TclError:
        return 1.0
    return 0.75 if ratio > 1.42 else 1.0


def _platform_fonts(available: set[str]) -> tuple[str, str, str, dict[str, int]]:
    """Choose UI, display and mono families for this platform (sizes are shared: ``BASE_SIZES``)."""

    def first(*names: str, default: str) -> str:
        for name in names:
            if name in available:
                return name
        return default

    if sys.platform == "darwin":
        ui = first("SF Pro Text", ".AppleSystemUIFont", "Helvetica Neue", default="TkDefaultFont")
        display = first("SF Pro Display", "SF Pro Text", "Helvetica Neue", default=ui)
        mono = first("SF Mono", "Menlo", "Monaco", default="TkFixedFont")
    elif sys.platform.startswith("win"):
        ui = first("Segoe UI Variable Text", "Segoe UI", default="TkDefaultFont")
        display = first("Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", default=ui)
        mono = first("Cascadia Mono", "Consolas", default="TkFixedFont")
    else:
        ui = first("Inter", "Cantarell", "Ubuntu", "Noto Sans", "DejaVu Sans", default="TkDefaultFont")
        display = ui
        mono = first("JetBrains Mono", "Ubuntu Mono", "Noto Sans Mono", "DejaVu Sans Mono", default="TkFixedFont")
    return ui, display, mono, dict(BASE_SIZES)


FONT_ROLES = {
    # role: (family key, size key, weight)
    "display": ("display", "display", "bold"),
    "title": ("display", "title", "bold"),
    "heading": ("ui", "heading", "bold"),
    "body": ("ui", "body", "normal"),
    "body_bold": ("ui", "body", "bold"),
    "body_italic": ("ui", "body", "normal", "italic"),
    "small": ("ui", "small", "normal"),
    "small_bold": ("ui", "small", "bold"),
    "caption": ("ui", "caption", "normal"),
    "caption_bold": ("ui", "caption", "bold"),
    "mono": ("mono", "mono", "normal"),
    "mono_small": ("mono", "caption", "normal"),
    "mono_bold": ("mono", "mono", "bold"),
    "metric": ("display", "metric", "bold"),
    "metric_small": ("display", "metric_small", "bold"),
}

SURFACES = {"App": "bg", "Card": "panel", "Elev": "elevated"}
LABEL_ROLES = {
    # role: (font role, colour token)
    "Display": ("display", "text"), "Title": ("title", "text"), "Heading": ("heading", "text"),
    "Body": ("body", "text"), "Strong": ("body_bold", "text"), "Muted": ("body", "text2"),
    "Small": ("small", "text2"), "SmallStrong": ("small_bold", "text"), "Caption": ("caption", "text3"),
    "Overline": ("caption_bold", "text3"), "Metric": ("metric", "text"), "MetricSmall": ("metric_small", "text"),
    "Mono": ("mono", "text"), "MonoMuted": ("mono_small", "text2"),
    "Blue": ("body_bold", "blue"), "Twin": ("body_bold", "twin"), "Violet": ("body_bold", "violet"),
    "Amber": ("body_bold", "amber"), "Success": ("body_bold", "success"), "Warning": ("body_bold", "warning"),
    "Error": ("body_bold", "error"),
}


class Theme:
    """Holds the active palette and fonts and configures ttk styles."""

    def __init__(self, root: tk.Misc, mode: str = "dark", text_scale: float = 1.0) -> None:
        self.root = root
        self.p: Palette = DARK if mode == "dark" else LIGHT
        self.text_scale = text_scale
        self.ui_scale = display_scale(root)
        available = set(tkfont.families(root))
        self.ui_family, self.display_family, self.mono_family, self.base_sizes = _platform_fonts(available)
        self.font_factor = font_compensation(root, self.ui_family)
        self.fonts: dict[str, tkfont.Font] = {}
        for role, spec in FONT_ROLES.items():
            family_key, size_key, weight = spec[:3]
            slant = spec[3] if len(spec) > 3 else "roman"
            family = {"ui": self.ui_family, "display": self.display_family, "mono": self.mono_family}[family_key]
            self.fonts[role] = tkfont.Font(root=root, name=f"cubetwin_{role}", family=family,
                                           size=self._size(size_key), weight=weight, slant=slant, exists=False)
        self.style = ttk.Style(root)
        self._listeners: list[Callable[[], None]] = []
        self.apply()

    # -------------------------------------------------------------- tokens
    def _size(self, key: str) -> int:
        """Negative = pixels, so the size is the same whatever ``tk scaling`` says."""
        pixels = max(8.0, self.base_sizes[key] * self.text_scale * self.ui_scale)
        return -max(6, round(pixels * self.font_factor))

    def px(self, value: float) -> int:
        """Design pixels → screen pixels (for fixed sizes such as gauges, columns and canvas heights)."""
        return int(round(value * self.ui_scale))

    def c(self, token: str) -> str:
        """Colour by token name, e.g. ``theme.c('twin')``."""
        return getattr(self.p, token)

    def font(self, role: str) -> tkfont.Font:
        return self.fonts[role]

    @property
    def dark(self) -> bool:
        return self.p.name == "dark"

    def set_mode(self, mode: str) -> None:
        self.p = DARK if mode == "dark" else LIGHT
        self.apply()

    def set_text_scale(self, scale: float) -> None:
        """Resize every named font (widgets update immediately)."""
        self.text_scale = max(0.8, min(1.5, scale))
        for role, spec in FONT_ROLES.items():
            self.fonts[role].configure(size=self._size(spec[1]))
        self.style.configure("Treeview", rowheight=self.row_height())
        for listener in list(self._listeners):
            listener()

    def on_text_scale(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def row_height(self) -> int:
        return int(self.fonts["body"].metrics("linespace") * 1.75)

    def pad(self, units: float = 1.0) -> int:
        """Spacing scale (8-point grid), in screen pixels."""
        return int(round(8 * units * self.ui_scale))

    # --------------------------------------------------------------- styles
    def apply(self) -> None:
        p, s = self.p, self.style
        s.theme_use("clam")
        root = self.root
        try:
            root.configure(bg=p.bg)
        except tk.TclError:
            pass
        root.option_add("*TCombobox*Listbox.background", p.elevated)
        root.option_add("*TCombobox*Listbox.foreground", p.text)
        root.option_add("*TCombobox*Listbox.selectBackground", p.selection)
        root.option_add("*TCombobox*Listbox.selectForeground", p.text)
        root.option_add("*TCombobox*Listbox.font", self.fonts["body"])
        root.option_add("*Menu.background", p.elevated)
        root.option_add("*Menu.foreground", p.text)

        s.configure(".", background=p.bg, foreground=p.text, font=self.fonts["body"], bordercolor=p.border,
                    lightcolor=p.border, darkcolor=p.border, troughcolor=p.elevated, focuscolor=p.blue,
                    selectbackground=p.selection, selectforeground=p.text, insertcolor=p.text, fieldbackground=p.elevated)
        for surface, token in SURFACES.items():
            bg = getattr(p, token)
            s.configure(f"{surface}.TFrame", background=bg)
            for role, (font_role, color_token) in LABEL_ROLES.items():
                s.configure(f"{surface}.{role}.TLabel", background=bg, foreground=getattr(p, color_token),
                            font=self.fonts[font_role])
            s.configure(f"{surface}.TCheckbutton", background=bg, foreground=p.text, font=self.fonts["body"],
                        indicatorbackground=p.elevated, indicatorforeground=p.blue, focuscolor=bg)
            s.map(f"{surface}.TCheckbutton", background=[("active", bg)], indicatorbackground=[("selected", p.blue)],
                  indicatorforeground=[("selected", p.panel)])
            s.configure(f"{surface}.TRadiobutton", background=bg, foreground=p.text, font=self.fonts["body"],
                        indicatorbackground=p.elevated, focuscolor=bg)
            s.map(f"{surface}.TRadiobutton", background=[("active", bg)], indicatorbackground=[("selected", p.blue)])
        s.configure("TLabel", background=p.bg, foreground=p.text)
        s.configure("Card.TFrame", background=p.panel, bordercolor=p.border, lightcolor=p.border, darkcolor=p.border,
                    relief="solid", borderwidth=1)
        s.configure("CardFlat.TFrame", background=p.panel)
        s.configure("Elev.TFrame", background=p.elevated, bordercolor=p.border, lightcolor=p.border,
                    darkcolor=p.border, relief="solid", borderwidth=1)
        s.configure("Divider.TFrame", background=p.border)
        s.configure("Highlight.TFrame", background=p.selection, bordercolor=p.blue, lightcolor=p.blue,
                    darkcolor=p.blue, relief="solid", borderwidth=1)

        # Buttons
        common = dict(font=self.fonts["body"], borderwidth=1, focusthickness=0, padding=(self.pad(1.5), self.pad(0.75)),
                      relief="flat")
        s.configure("TButton", background=p.elevated, foreground=p.text, bordercolor=p.border,
                    lightcolor=p.elevated, darkcolor=p.elevated, **common)
        s.map("TButton", background=[("disabled", p.panel), ("pressed", p.selection), ("active", p.hover)],
              foreground=[("disabled", p.text3)], bordercolor=[("active", p.border_strong)],
              lightcolor=[("active", p.hover)], darkcolor=[("active", p.hover)])
        for name, token in (("Accent", "blue"), ("Twin", "twin"), ("Danger", "error"), ("Violet", "violet"),
                            ("Success", "success"), ("Amber", "amber")):
            color = getattr(p, token)
            fg = "#FFFFFF" if (not self.dark or name in ("Accent", "Danger", "Violet")) else "#0B0E26"
            s.configure(f"{name}.TButton", background=color, foreground=fg, bordercolor=color, lightcolor=color,
                        darkcolor=color, **{**common, "font": self.fonts["body_bold"]})
            hover = blend(color, "#FFFFFF" if self.dark else "#000000", 0.85)
            s.map(f"{name}.TButton", background=[("disabled", p.elevated), ("pressed", hover), ("active", hover)],
                  foreground=[("disabled", p.text3)], lightcolor=[("active", hover)], darkcolor=[("active", hover)],
                  bordercolor=[("active", hover)])
        s.configure("Ghost.TButton", background=p.panel, foreground=p.text2, bordercolor=p.panel, lightcolor=p.panel,
                    darkcolor=p.panel, width=0, **{**common, "padding": (self.pad(1), self.pad(0.5))})
        s.map("Ghost.TButton", background=[("active", p.hover)], foreground=[("active", p.text)],
              bordercolor=[("active", p.hover)], lightcolor=[("active", p.hover)], darkcolor=[("active", p.hover)])
        s.configure("AppGhost.TButton", background=p.bg, foreground=p.text2, bordercolor=p.bg, lightcolor=p.bg,
                    darkcolor=p.bg, width=0, **{**common, "padding": (self.pad(1), self.pad(0.5))})
        s.map("AppGhost.TButton", background=[("active", p.hover)], foreground=[("active", p.text)],
              bordercolor=[("active", p.hover)], lightcolor=[("active", p.hover)], darkcolor=[("active", p.hover)])
        s.configure("Link.TButton", background=p.panel, foreground=p.blue, bordercolor=p.panel, lightcolor=p.panel,
                    darkcolor=p.panel, font=self.fonts["body"], padding=(0, 0), relief="flat", borderwidth=0)
        s.map("Link.TButton", foreground=[("active", p.twin)], background=[("active", p.panel)])
        s.configure("Segment.TButton", background=p.elevated, foreground=p.text2, bordercolor=p.border,
                    lightcolor=p.elevated, darkcolor=p.elevated, width=0, **{**common, "padding": (self.pad(1.25), self.pad(0.75))})
        s.map("Segment.TButton", background=[("active", p.hover)], foreground=[("active", p.text)])
        s.configure("SegmentOn.TButton", background=p.selection, foreground=p.text, bordercolor=p.blue,
                    lightcolor=p.selection, darkcolor=p.selection, width=0,
                    **{**common, "font": self.fonts["body_bold"], "padding": (self.pad(1.25), self.pad(0.75))})
        s.map("SegmentOn.TButton", background=[("active", p.selection)])
        s.configure("Tile.TButton", background=p.panel, foreground=p.text, bordercolor=p.border, lightcolor=p.panel,
                    darkcolor=p.panel, anchor="w", justify="left",
                    **{**common, "padding": (self.pad(1.5), self.pad(1.25))})
        s.map("Tile.TButton", background=[("active", p.hover), ("pressed", p.selection)],
              bordercolor=[("active", p.blue)], lightcolor=[("active", p.hover)], darkcolor=[("active", p.hover)])

        # Inputs
        s.configure("TEntry", fieldbackground=p.elevated, foreground=p.text, bordercolor=p.border,
                    lightcolor=p.elevated, darkcolor=p.elevated, padding=self.pad(0.5), insertcolor=p.text)
        s.map("TEntry", bordercolor=[("focus", p.blue)], lightcolor=[("focus", p.blue)])
        s.configure("TCombobox", fieldbackground=p.elevated, background=p.elevated, foreground=p.text,
                    arrowcolor=p.text2, bordercolor=p.border, lightcolor=p.elevated, darkcolor=p.elevated,
                    padding=self.pad(0.5))
        s.map("TCombobox", fieldbackground=[("readonly", p.elevated)], foreground=[("readonly", p.text)],
              bordercolor=[("focus", p.blue)], background=[("active", p.hover)], selectbackground=[("readonly", p.elevated)],
              selectforeground=[("readonly", p.text)])
        s.configure("TSpinbox", fieldbackground=p.elevated, background=p.elevated, foreground=p.text, arrowcolor=p.text2,
                    bordercolor=p.border, lightcolor=p.elevated, darkcolor=p.elevated, padding=self.pad(0.5))
        s.configure("Horizontal.TScale", background=p.blue, troughcolor=p.elevated, bordercolor=p.border,
                    lightcolor=p.blue, darkcolor=p.blue)
        s.configure("TScrollbar", background=p.elevated, troughcolor=p.panel, bordercolor=p.panel,
                    lightcolor=p.elevated, darkcolor=p.elevated, arrowcolor=p.text3, gripcount=0, arrowsize=11)
        s.map("TScrollbar", background=[("active", p.border_strong)])
        s.configure("TProgressbar", background=p.twin, troughcolor=p.elevated, bordercolor=p.border,
                    lightcolor=p.twin, darkcolor=p.twin)
        s.configure("Amber.Horizontal.TProgressbar", background=p.amber, lightcolor=p.amber, darkcolor=p.amber)
        s.configure("Error.Horizontal.TProgressbar", background=p.error, lightcolor=p.error, darkcolor=p.error)
        s.configure("TPanedwindow", background=p.bg)
        s.configure("Sash", sashthickness=self.pad(0.75), background=p.bg, bordercolor=p.bg, lightcolor=p.bg, darkcolor=p.bg)
        s.configure("TSeparator", background=p.border)

        # Notebook
        s.configure("TNotebook", background=p.bg, bordercolor=p.border, lightcolor=p.bg, darkcolor=p.bg,
                    tabmargins=(0, 0, 0, 0))
        s.configure("TNotebook.Tab", background=p.bg, foreground=p.text2, bordercolor=p.bg, lightcolor=p.bg,
                    darkcolor=p.bg, padding=(self.pad(1.75), self.pad(0.9)), font=self.fonts["body"])
        s.map("TNotebook.Tab", background=[("selected", p.panel), ("active", p.hover)],
              foreground=[("selected", p.text), ("active", p.text)],
              bordercolor=[("selected", p.border)], lightcolor=[("selected", p.blue)],
              expand=[("selected", (0, 0, 0, 0))])
        s.configure("Card.TNotebook", background=p.panel, bordercolor=p.border, lightcolor=p.panel, darkcolor=p.panel)
        s.configure("Card.TNotebook.Tab", background=p.panel, foreground=p.text2, bordercolor=p.panel,
                    lightcolor=p.panel, darkcolor=p.panel, padding=(self.pad(1.5), self.pad(0.75)))
        s.map("Card.TNotebook.Tab", background=[("selected", p.elevated), ("active", p.hover)],
              foreground=[("selected", p.text), ("active", p.text)], lightcolor=[("selected", p.twin)])

        # Treeview
        s.configure("Treeview", background=p.panel, fieldbackground=p.panel, foreground=p.text, bordercolor=p.border,
                    lightcolor=p.panel, darkcolor=p.panel, rowheight=self.row_height(), font=self.fonts["body"])
        s.map("Treeview", background=[("selected", p.selection)], foreground=[("selected", p.text)])
        s.configure("Treeview.Heading", background=p.elevated, foreground=p.text2, bordercolor=p.border,
                    lightcolor=p.elevated, darkcolor=p.elevated, font=self.fonts["small_bold"],
                    padding=(self.pad(1), self.pad(0.5)), relief="flat")
        s.map("Treeview.Heading", background=[("active", p.hover)])
        s.configure("Mono.Treeview", font=self.fonts["mono_small"])
        s.configure("TLabelframe", background=p.panel, bordercolor=p.border)
        s.configure("TLabelframe.Label", background=p.panel, foreground=p.text2, font=self.fonts["small_bold"])


def apply_window_appearance(window: tk.Misc, theme: Theme) -> None:
    """Match the native title bar to the theme: macOS (aqua / darkaqua) and Windows 10/11 (DWM dark mode)."""
    if sys.platform.startswith("win"):
        try:
            import ctypes

            window.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            value = ctypes.c_int(1 if theme.dark else 0)
            # DWMWA_USE_IMMERSIVE_DARK_MODE is 20 on Windows 11 / recent 10, 19 on older Windows 10 builds.
            for attribute in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                                              ctypes.sizeof(value)) == 0:
                    break
        except Exception:  # pragma: no cover - platform specific; the default title bar stays
            pass
        return
    if sys.platform != "darwin":
        return
    try:
        window.update_idletasks()
        window.tk.call("::tk::unsupported::MacWindowStyle", "appearance", window,
                       "darkaqua" if theme.dark else "aqua")
    except tk.TclError:
        pass


def enable_high_dpi() -> None:
    """Windows set-up before Tk starts: sharp text at 125 % / 150 % and CubeTwin's own taskbar entry.

    DPI awareness makes Windows hand Tk real pixels instead of stretching a blurry bitmap; the theme then
    scales fonts, spacing and the main sizes by ``tk scaling`` (see :func:`display_scale`). The explicit
    AppUserModelID lets the taskbar show CubeTwin's icon rather than the Python interpreter's.
    """
    if sys.platform.startswith("win"):
        try:
            import ctypes

            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)  # Windows 8.1+: system DPI aware
            except (AttributeError, OSError):
                ctypes.windll.user32.SetProcessDPIAware()  # Windows 7 / Vista
        except Exception:  # pragma: no cover - platform specific
            pass
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Gamyaa.CubeTwin.LearningLab")
        except Exception:  # pragma: no cover - platform specific
            pass


__all__ = ["Theme", "Palette", "DARK", "LIGHT", "blend", "KIND_STYLE", "LAYER_COLOR", "STATUS_COLOR",
           "apply_window_appearance", "enable_high_dpi", "display_scale", "BASE_SIZES"]
