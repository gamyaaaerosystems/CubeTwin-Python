"""Reusable UI components built on Tkinter/ttk.

Cards, metric tiles, provenance tags, tables, segmented controls, collapsible
sections, scrollable areas, tooltips and a small Markdown viewer. Components
only *display* data that other layers compute — they contain no physics, no
hardware logic and no invented values.
"""

from __future__ import annotations

import json
import re
import sys
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Any, Callable, Iterable, Optional, Sequence

from ui.theme import KIND_STYLE, Theme, blend

# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def fmt(value: Optional[float], decimals: int = 2, unit: str = "", none: str = "—") -> str:
    """Format a number with a unit; ``None`` becomes an em dash."""
    if value is None:
        return none
    if isinstance(value, bool):
        return "yes" if value else "no"
    text = f"{value:,.{decimals}f}"
    return f"{text} {unit}".rstrip()


def pretty_json(value: Any) -> str:
    """Readable JSON for inspectors (falls back to ``repr``)."""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, indent=2, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)


def wheel_units(event: tk.Event) -> int:
    """Scroll units for a wheel event on any platform and Tk version.

    Tk 8.6 on macOS reports small deltas (±1…±10); Tk 9 and Windows report
    multiples of 120 per notch; X11 sends buttons 4 and 5 instead.
    """
    if getattr(event, "num", None) == 4:
        return -1
    if getattr(event, "num", None) == 5:
        return 1
    delta = getattr(event, "delta", 0) or 0
    if abs(delta) >= 120:
        return -int(delta / 120)
    if sys.platform == "darwin":
        return -delta
    return -1 if delta > 0 else (1 if delta < 0 else 0)


def bind_mousewheel(widget: tk.Misc, target: tk.Misc, horizontal: bool = False) -> None:
    """Scroll ``target`` with the mouse wheel while the pointer is over ``widget``."""

    def on_wheel(event: tk.Event) -> str:
        delta = wheel_units(event)
        if horizontal or (event.state & 0x1):
            target.xview_scroll(delta, "units")
        else:
            target.yview_scroll(delta, "units")
        return "break"

    def enter(_e: tk.Event) -> None:
        widget.bind_all("<MouseWheel>", on_wheel)
        widget.bind_all("<Button-4>", on_wheel)
        widget.bind_all("<Button-5>", on_wheel)

    def leave(_e: tk.Event) -> None:
        widget.unbind_all("<MouseWheel>")
        widget.unbind_all("<Button-4>")
        widget.unbind_all("<Button-5>")

    widget.bind("<Enter>", enter, add="+")
    widget.bind("<Leave>", leave, add="+")


# ---------------------------------------------------------------------------
# Small building blocks
# ---------------------------------------------------------------------------


class Tooltip:
    """Hover tooltip. ``text`` may be a string or a callable returning one."""

    def __init__(self, widget: tk.Misc, theme: Theme, text: str | Callable[[], str], delay_ms: int = 450) -> None:
        self.widget, self.theme, self.text, self.delay = widget, theme, text, delay_ms
        self._after: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e: tk.Event) -> None:
        self._cancel()
        self._after = self.widget.after(self.delay, self._show)

    def _cancel(self) -> None:
        if self._after:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self) -> None:
        text = self.text() if callable(self.text) else self.text
        if not text or not self.widget.winfo_exists():
            return
        p = self.theme.p
        self._tip = tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.configure(bg=p.border_strong)
        label = tk.Label(tip, text=text, justify="left", bg=p.elevated, fg=p.text, font=self.theme.font("small"),
                         wraplength=self.theme.px(360), padx=10, pady=7)
        label.pack(padx=1, pady=1)
        tip.update_idletasks()
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        sw, sh = self.widget.winfo_screenwidth(), self.widget.winfo_screenheight()
        x = max(4, min(self.widget.winfo_pointerx() - 16, sw - tw - 4))
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        if y + th > sh - 4:  # no room below: show it above the widget
            y = self.widget.winfo_rooty() - th - 6
        tip.wm_geometry(f"+{x}+{max(4, y)}")

    def rearm(self) -> None:
        """Hide the tip and show it again after the delay (for widgets whose hovered part changes)."""
        self._hide()
        self._after = self.widget.after(self.delay, self._show)

    def _hide(self, _e: Optional[tk.Event] = None) -> None:
        self._cancel()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


def tag_label(parent: tk.Misc, theme: Theme, text: str, token: str, surface: str = "panel") -> tk.Label:
    """A small coloured tag (pill) such as RECEIVED or ESTIMATED."""
    color = theme.c(token)
    bg = blend(color, theme.c(surface), 0.18)
    return tk.Label(parent, text=text, bg=bg, fg=color, font=theme.font("caption_bold"), padx=7, pady=1, bd=0)


def set_tag(label: tk.Label, theme: Theme, text: str, token: str, surface: str = "panel") -> None:
    """Update an existing tag label."""
    color = theme.c(token)
    label.configure(text=text, fg=color, bg=blend(color, theme.c(surface), 0.18))


def kind_tag_values(kind: str) -> tuple[str, str]:
    """(text, colour token) for a value provenance kind."""
    token, text = KIND_STYLE.get(kind, ("text3", kind))
    return text, token


class Divider(ttk.Frame):
    """A one-pixel horizontal rule."""

    def __init__(self, parent: tk.Misc, pady: int = 8) -> None:
        super().__init__(parent, style="Divider.TFrame", height=1)
        self._pady = pady

    def pack_line(self) -> "Divider":
        self.pack(fill="x", pady=self._pady)
        return self


class Card(ttk.Frame):
    """A bordered panel with an optional header (overline, title, subtitle, actions)."""

    def __init__(self, parent: tk.Misc, theme: Theme, title: Optional[str] = None, subtitle: Optional[str] = None,
                 overline: Optional[str] = None, accent: Optional[str] = None, padding: float = 2.0) -> None:
        super().__init__(parent, style="Card.TFrame", padding=1)
        self.theme = theme
        if accent:
            tk.Frame(self, bg=theme.c(accent), height=2).pack(fill="x", side="top")
        self.inner = ttk.Frame(self, style="CardFlat.TFrame", padding=theme.pad(padding))
        self.inner.pack(fill="both", expand=True)
        self.header = ttk.Frame(self.inner, style="CardFlat.TFrame")
        self.actions = ttk.Frame(self.header, style="CardFlat.TFrame")
        self.title_label: Optional[ttk.Label] = None
        self.subtitle_label: Optional[ttk.Label] = None
        if title or overline or subtitle:
            self.header.pack(fill="x", pady=(0, theme.pad(1.25)))
            self.actions.pack(side="right", anchor="ne")  # first, so actions keep their room in narrow cards
            text_box = ttk.Frame(self.header, style="CardFlat.TFrame")
            text_box.pack(side="left", fill="x", expand=True)
            if overline:
                over = ttk.Label(text_box, text=overline.upper(), style="Card.Overline.TLabel", justify="left")
                over.pack(anchor="w")
                over.wrap_managed = True
                text_box.bind("<Configure>", lambda e: over.configure(wraplength=max(120, e.width - 4)), add="+")
            if title:
                self.title_label = ttk.Label(text_box, text=title, style="Card.Heading.TLabel", justify="left")
                self.title_label.pack(anchor="w")
                heading = self.title_label
                heading.wrap_managed = True
                text_box.bind("<Configure>", lambda e: heading.configure(wraplength=max(120, e.width - 4)), add="+")
            if subtitle:
                self.subtitle_label = ttk.Label(text_box, text=subtitle, style="Card.Small.TLabel", wraplength=520,
                                                justify="left")
                self.subtitle_label.pack(anchor="w", pady=(2, 0))
                label = self.subtitle_label
                label.wrap_managed = True
                text_box.bind("<Configure>", lambda e: label.configure(
                    wraplength=max(180, min(theme.px(720), e.width - 4))), add="+")
        self.body = ttk.Frame(self.inner, style="CardFlat.TFrame")
        self.body.pack(fill="both", expand=True)


class MetricTile(ttk.Frame):
    """A live value with label, unit, provenance tag and note."""

    def __init__(self, parent: tk.Misc, theme: Theme, label: str, unit: str = "", kind: str = "RECEIVED",
                 decimals: int = 2, tooltip: Optional[str] = None, small: bool = False) -> None:
        super().__init__(parent, style="Card.TFrame", padding=1)
        self.theme, self.unit, self.decimals = theme, unit, decimals
        inner = ttk.Frame(self, style="CardFlat.TFrame", padding=(theme.pad(1.5), theme.pad(1.1)))
        inner.pack(fill="both", expand=True)
        top = ttk.Frame(inner, style="CardFlat.TFrame")
        top.pack(fill="x")
        self.label = ttk.Label(top, text=label.upper(), style="Card.Overline.TLabel", justify="left")
        self.label.pack(side="left")
        top.bind("<Configure>", lambda e: self.label.configure(wraplength=max(80, e.width - 2)), add="+")
        row = ttk.Frame(inner, style="CardFlat.TFrame")
        row.pack(fill="x", pady=(theme.pad(0.5), 0))
        self.value = ttk.Label(row, text="—", style="Card.MetricSmall.TLabel" if small else "Card.Metric.TLabel")
        self.value.pack(side="left")
        self.unit_label = ttk.Label(row, text=unit, style="Card.Small.TLabel")
        self.unit_label.pack(side="left", padx=(5, 0), pady=(6, 0), anchor="s")
        # Provenance tag and note share the bottom line, so a long label or value never squeezes them out.
        bottom = ttk.Frame(inner, style="CardFlat.TFrame")
        bottom.pack(fill="x", pady=(theme.pad(0.5), 0))
        text, token = kind_tag_values(kind)
        self.tag = tag_label(bottom, theme, text, token)
        self.tag.pack(side="left")
        self.note = ttk.Label(bottom, text="", style="Card.Caption.TLabel")
        self.note.pack(side="left", padx=(theme.pad(0.75), 0))
        if tooltip:
            Tooltip(self, theme, tooltip)

    def set(self, value: Optional[float] = None, kind: Optional[str] = None, note: str = "",
            text: Optional[str] = None, decimals: Optional[int] = None, unit: Optional[str] = None) -> None:
        shown = text if text is not None else fmt(value, self.decimals if decimals is None else decimals)
        if self.value.cget("text") != shown:
            self.value.configure(text=shown)
        if unit is not None:
            self.unit_label.configure(text=unit)
        if kind is not None and kind != getattr(self, "_kind", None):
            self._kind = kind
            tag_text, token = kind_tag_values(kind)
            set_tag(self.tag, self.theme, tag_text, token)
        if self.note.cget("text") != note:
            self.note.configure(text=note)


class Segmented(ttk.Frame):
    """Segmented control: a row of mutually exclusive buttons."""

    def __init__(self, parent: tk.Misc, theme: Theme, options: Sequence[tuple[str, str]],
                 command: Callable[[str], None], value: Optional[str] = None, surface: str = "App") -> None:
        super().__init__(parent, style=f"{surface}.TFrame")
        self.command = command
        self.buttons: dict[str, ttk.Button] = {}
        for key, label in options:
            button = ttk.Button(self, text=label, style="Segment.TButton", command=lambda k=key: self._clicked(k))
            self.buttons[key] = button
        self._rows: tuple = ()
        self._flow(0)
        parent.bind("<Configure>", lambda e: self._flow(e.width), add="+")
        self.value = value
        if value:
            self.set(value)

    def _flow(self, width: int) -> None:
        """One row when it fits the space it is given, otherwise as many rows as needed (never clipped)."""
        rows, x, row = [], 0, 0
        for button in self.buttons.values():
            w = button.winfo_reqwidth()
            start = x + (2 if x else 0)  # same 2-px gap the grid uses, so a self-sized parent never wraps
            if width >= 60 and x and start + w > width:
                row, start = row + 1, 0
            rows.append(row)
            x = start + w
        if tuple(rows) == self._rows:
            return
        self._rows = tuple(rows)
        column: dict[int, int] = {}
        for button, r in zip(self.buttons.values(), rows):
            c = column.get(r, 0)
            button.grid(row=r, column=c, padx=(0 if c == 0 else 2, 0), pady=(0 if r == 0 else 2, 0), sticky="ew")
            column[r] = c + 1

    def _clicked(self, key: str) -> None:
        self.set(key)
        self.command(key)

    def set(self, key: str) -> None:
        self.value = key
        for k, button in self.buttons.items():
            button.configure(style="SegmentOn.TButton" if k == key else "Segment.TButton")


class Collapsible(ttk.Frame):
    """Progressive disclosure: a header that shows or hides its body."""

    def __init__(self, parent: tk.Misc, theme: Theme, title: str, expanded: bool = False, surface: str = "Card") -> None:
        super().__init__(parent, style=f"{surface}.TFrame" if surface != "Card" else "CardFlat.TFrame")
        self.theme = theme
        self.expanded = expanded
        self.title = title
        self.toggle = ttk.Button(self, text=self._label(), style="Ghost.TButton", command=self.flip)
        self.toggle.pack(anchor="w")
        self.body = ttk.Frame(self, style="CardFlat.TFrame", padding=(theme.pad(2), theme.pad(0.5), 0, theme.pad(0.5)))
        if expanded:
            self.body.pack(fill="both", expand=True)

    def _label(self) -> str:
        return f"{'▾' if self.expanded else '▸'}  {self.title}"

    def flip(self) -> None:
        self.expanded = not self.expanded
        self.toggle.configure(text=self._label())
        if self.expanded:
            self.body.pack(fill="both", expand=True)
        else:
            self.body.pack_forget()


class KeyValueGrid(ttk.Frame):
    """Two-column key/value list that updates in place."""

    def __init__(self, parent: tk.Misc, theme: Theme, surface: str = "Card", key_width: int = 18,
                 mono_values: bool = False, wrap: int = 420) -> None:
        super().__init__(parent, style="CardFlat.TFrame" if surface == "Card" else f"{surface}.TFrame")
        self.theme, self.surface, self.key_width, self.wrap = theme, surface, key_width, wrap
        self.value_style = f"{surface}.Mono.TLabel" if mono_values else f"{surface}.Body.TLabel"
        self._rows: list[tuple[ttk.Label, ttk.Label]] = []
        self._auto_wrap = 0
        self._stacked = False
        self.columnconfigure(1, weight=1)
        self.bind("<Configure>", self._resized, add="+")

    def _resized(self, event: tk.Event) -> None:
        """Wrap values to the width actually available; in narrow columns put each value under its key."""
        if not self._rows:
            return
        key_column = self._rows[0][0].winfo_reqwidth() + 10
        stacked = event.width - key_column < 110
        if stacked != self._stacked:
            self._stacked = stacked
            for r, (key, value) in enumerate(self._rows):
                self._place(r, key, value)
        wrap = max(60, event.width - 12) if stacked else max(80, event.width - key_column - 8)
        if abs(wrap - self._auto_wrap) > 3:
            self._auto_wrap = wrap
            for _key, value in self._rows:
                value.configure(wraplength=wrap)

    def _place(self, r: int, key: ttk.Label, value: ttk.Label) -> None:
        if self._stacked:
            key.grid(row=2 * r, column=0, columnspan=2, sticky="nw", pady=(4, 0), padx=0)
            value.grid(row=2 * r + 1, column=0, columnspan=2, sticky="nw", pady=(0, 2), padx=(10, 0))
        else:
            key.grid(row=r, column=0, columnspan=1, sticky="nw", pady=2, padx=(0, 10))
            value.grid(row=r, column=1, columnspan=1, sticky="nw", pady=2, padx=0)

    def set(self, items: Iterable[tuple[str, Any]] | dict[str, Any]) -> None:
        pairs = list(items.items()) if isinstance(items, dict) else list(items)
        while len(self._rows) < len(pairs):
            r = len(self._rows)
            key = ttk.Label(self, style=f"{self.surface}.Small.TLabel", width=self.key_width, anchor="nw")
            value = ttk.Label(self, style=self.value_style, wraplength=self._auto_wrap or self.wrap, justify="left",
                              anchor="w")
            self._place(r, key, value)
            self._rows.append((key, value))
        while len(self._rows) > len(pairs):
            key, value = self._rows.pop()
            key.destroy()
            value.destroy()
        for (key_label, value_label), (k, v) in zip(self._rows, pairs):
            text = v if isinstance(v, str) else pretty_json(v) if isinstance(v, (dict, list)) else str(v)
            if key_label.cget("text") != k:
                key_label.configure(text=k)
            if value_label.cget("text") != text:
                value_label.configure(text=text)


def fit_wraps(root: tk.Misc) -> None:
    """Make wrapped labels under ``root`` wrap at the width they are actually given.

    Many labels were written with a fixed design wrap width (``wraplength=480``). With larger text, display
    scaling (Windows 125 % / 150 %) or a narrow window that width can exceed the room the label gets, and the
    line is cut off. Packed (top/bottom) labels are switched to fill their row and re-wrap on every resize, so
    they shrink and grow with the window. Labels that manage their own wrapping set ``wrap_managed``.
    """
    stack = [root]
    while stack:
        widget = stack.pop()
        stack.extend(widget.winfo_children())
        if not isinstance(widget, (ttk.Label, tk.Label)) or getattr(widget, "wrap_managed", False):
            continue
        try:
            wrap = float(str(widget.cget("wraplength")) or 0)
            if wrap <= 0 or widget.winfo_manager() != "pack" or widget.pack_info().get("side") not in ("top", "bottom"):
                continue
            widget.wrap_managed = True
            if isinstance(widget, ttk.Label) and not str(widget.cget("anchor")):
                widget.configure(anchor="w")
            elif isinstance(widget, tk.Label) and str(widget.cget("anchor")) == "center" \
                    and str(widget.cget("justify")) == "left":
                widget.configure(anchor="w")
            widget.pack_configure(fill="x")
            widget.bind("<Configure>", lambda e, w=widget: _rewrap(w, e.width), add="+")
        except tk.TclError:
            continue


def _rewrap(label: tk.Misc, width: int) -> None:
    new = max(80, width - 4)
    try:
        if abs(float(str(label.cget("wraplength")) or 0) - new) > 2:
            label.configure(wraplength=new)
    except tk.TclError:
        pass


class ScrollFrame(ttk.Frame):
    """A vertically scrollable container; put children in ``.interior``."""

    def __init__(self, parent: tk.Misc, theme: Theme, surface: str = "bg", horizontal: bool = False) -> None:
        super().__init__(parent, style="App.TFrame" if surface == "bg" else "CardFlat.TFrame")
        bg = theme.c(surface)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.interior = ttk.Frame(self.canvas, style="App.TFrame" if surface == "bg" else "CardFlat.TFrame")
        self._window = self.canvas.create_window(0, 0, window=self.interior, anchor="nw")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        if horizontal:
            self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
            self.canvas.configure(xscrollcommand=self.hbar.set)
            self.hbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.horizontal = horizontal
        self.interior.bind("<Configure>", self._on_interior)
        self.canvas.bind("<Configure>", self._on_canvas)
        bind_mousewheel(self.canvas, self.canvas)
        bind_mousewheel(self.interior, self.canvas)

    def _on_interior(self, _e: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: tk.Event) -> None:
        if not self.horizontal:
            self.canvas.itemconfigure(self._window, width=event.width)
        else:
            needed = self.interior.winfo_reqwidth()
            self.canvas.itemconfigure(self._window, width=max(event.width, needed))

    def scroll_top(self) -> None:
        self.canvas.yview_moveto(0)


class FitScroll(ttk.Frame):
    """Fills its space like a frame, and scrolls only when the content is taller.

    The interior is stretched to the visible height when there is room (so
    ``expand=True`` layouts behave exactly as before) and keeps its natural
    height when there is not, with a slim scrollbar that appears only then.
    Wheel events anywhere in the window scroll it, unless the pointer is over a
    widget that scrolls by itself (tables, text, inner scroll areas).
    """

    SELF_SCROLLING = ("Treeview", "Text", "Listbox")

    def __init__(self, parent: tk.Misc, theme: Theme, surface: str = "bg") -> None:
        style = "App.TFrame" if surface == "bg" else "CardFlat.TFrame"
        super().__init__(parent, style=style)
        self.canvas = tk.Canvas(self, bg=theme.c(surface), highlightthickness=0, bd=0, yscrollincrement=24)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.interior = ttk.Frame(self.canvas, style=style)
        self._window = self.canvas.create_window(0, 0, window=self.interior, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self._bar_shown = False
        self._sizing = False
        self.interior.bind("<Configure>", lambda e: self._fit(), add="+")
        self.canvas.bind("<Configure>", lambda e: self._fit(), add="+")
        self.winfo_toplevel().bind("<MouseWheel>", self._wheel, add="+")
        self.winfo_toplevel().bind("<Button-4>", self._wheel, add="+")
        self.winfo_toplevel().bind("<Button-5>", self._wheel, add="+")

    def _fit(self) -> None:
        if self._sizing:
            return
        self._sizing = True
        try:
            width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
            needed = self.interior.winfo_reqheight()
            self.canvas.itemconfigure(self._window, width=width, height=max(height, needed))
            self.canvas.configure(scrollregion=(0, 0, width, max(height, needed)))
            overflow = needed > height + 1
            if overflow != self._bar_shown:
                self._bar_shown = overflow
                if overflow:
                    self.vbar.pack(side="right", fill="y", before=self.canvas)
                else:
                    self.vbar.pack_forget()
                    self.canvas.yview_moveto(0)
        finally:
            self._sizing = False

    def _on_scroll(self, first: str, last: str) -> None:
        self.vbar.set(first, last)

    @property
    def scrollable(self) -> bool:
        return self._bar_shown

    def _wheel(self, event: tk.Event) -> Optional[str]:
        if not self._bar_shown or not self.winfo_exists():
            return None
        widget = event.widget if isinstance(event.widget, tk.Misc) else None
        while widget is not None and widget is not self.canvas:
            cls = widget.winfo_class()
            if cls in self.SELF_SCROLLING:
                return None
            if cls == "Canvas" and widget.cget("yscrollcommand") and widget is not self.canvas:
                return None
            widget = widget.master
        if widget is None:
            return None  # outside this scroll area
        self.canvas.yview_scroll(wheel_units(event), "units")
        return "break"

    def scroll_top(self) -> None:
        self.canvas.yview_moveto(0)


class Table(ttk.Frame):
    """Treeview with scrollbar, coloured tags and flicker-free updates."""

    TAG_TOKENS = ("success", "warning", "error", "text2", "text3", "twin", "blue", "violet", "amber", "truth")

    def __init__(self, parent: tk.Misc, theme: Theme, columns: Sequence[tuple[str, str, int, str]], height: int = 8,
                 mono: bool = False, on_select: Optional[Callable[[str], None]] = None, show_tree: bool = False,
                 fixed: Sequence[str] = ("time",)) -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        self.theme = theme
        ids = [c[0] for c in columns]
        self.tree = ttk.Treeview(self, columns=ids, show="tree headings" if show_tree else "headings", height=height,
                                 style="Mono.Treeview" if mono else "Treeview", selectmode="browse")
        for cid, heading, width, anchor in columns:
            self.tree.heading(cid, text=heading, anchor=anchor)
            keep = cid in fixed  # short columns (timestamps, codes) keep their width; the rest share the space
            width = theme.px(width)
            self.tree.column(cid, width=width, minwidth=width if keep else theme.px(40), anchor=anchor, stretch=not keep)
        if show_tree:
            self.tree.column("#0", width=theme.px(28), stretch=False)
        vbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        for token in self.TAG_TOKENS:
            self.tree.tag_configure(token, foreground=theme.c(token))
        self.tree.tag_configure("bold", font=theme.font("body_bold"))
        self.tree.tag_configure("highlight", background=theme.c("selection"))
        self._on_select = on_select
        if on_select:
            self.tree.bind("<<TreeviewSelect>>", self._selected)
        self._ids: list[str] = []

    def _selected(self, _e: tk.Event) -> None:
        selection = self.tree.selection()
        if selection and self._on_select:
            self._on_select(selection[0])

    def set_rows(self, rows: Sequence[tuple[Sequence[Any], Sequence[str]]], iids: Optional[Sequence[str]] = None) -> None:
        """Replace content; rows are (values, tags). Updates in place when the shape is unchanged."""
        tree = self.tree
        new_ids = list(iids) if iids is not None else [str(i) for i in range(len(rows))]
        if new_ids == self._ids:
            for iid, (values, tags) in zip(new_ids, rows):
                values = tuple("" if v is None else v for v in values)
                if tree.item(iid, "values") != values:
                    tree.item(iid, values=values)
                if tuple(tree.item(iid, "tags")) != tuple(tags):
                    tree.item(iid, tags=tuple(tags))
            return
        selected = tree.selection()
        tree.delete(*tree.get_children())
        for iid, (values, tags) in zip(new_ids, rows):
            tree.insert("", "end", iid=iid, values=tuple("" if v is None else v for v in values), tags=tuple(tags))
        self._ids = new_ids
        for iid in selected:
            if tree.exists(iid):
                tree.selection_set(iid)

    def append_rows(self, rows: Sequence[tuple[str, Sequence[Any], Sequence[str]]], limit: int = 600,
                    autoscroll: bool = True) -> None:
        """Append (iid, values, tags) rows, dropping the oldest above ``limit``."""
        tree = self.tree
        for iid, values, tags in rows:
            if not tree.exists(iid):
                tree.insert("", "end", iid=iid, values=tuple("" if v is None else v for v in values), tags=tuple(tags))
                self._ids.append(iid)
        excess = len(self._ids) - limit
        if excess > 0:
            tree.delete(*self._ids[:excess])
            self._ids = self._ids[excess:]
        if autoscroll and rows and self._ids:
            tree.see(self._ids[-1])

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._ids = []


class ReadOnlyText(ttk.Frame):
    """Scrollable, selectable, non-editable text."""

    def __init__(self, parent: tk.Misc, theme: Theme, mono: bool = False, height: int = 10, wrap: str = "word",
                 surface: str = "panel") -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        p = theme.p
        self.text = tk.Text(self, height=height, wrap=wrap, bg=getattr(p, "code_bg" if mono else surface),
                            fg=p.code_text if mono else p.text, insertbackground=p.text, relief="flat", bd=0,
                            highlightthickness=0, padx=theme.pad(1.5), pady=theme.pad(1), selectbackground=p.selection,
                            font=theme.font("mono" if mono else "body"), cursor="arrow")
        bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        if wrap == "none":
            hbar = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
            self.text.configure(xscrollcommand=hbar.set)
            hbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        make_read_only(self.text)

    def set_text(self, value: Any) -> None:
        text = pretty_json(value)
        if self.text.get("1.0", "end-1c") == text:
            return
        position = self.text.yview()[0]
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.yview_moveto(position)


def make_read_only(text: tk.Text) -> None:
    """Block edits but keep selection, copy and keyboard navigation."""
    allowed = {"Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next", "Shift_L", "Shift_R",
               "Control_L", "Control_R", "Meta_L", "Meta_R", "Alt_L", "Alt_R", "Tab"}

    def on_key(event: tk.Event) -> Optional[str]:
        if event.keysym in allowed:
            return None
        if (event.state & 0x4 or event.state & 0x8 or event.state & 0x10) and event.keysym.lower() in ("c", "a"):
            return None
        return "break"

    text.bind("<Key>", on_key)
    text.bind("<<Paste>>", lambda e: "break")
    text.bind("<<Cut>>", lambda e: "break")


class MarkdownView(ttk.Frame):
    """Lightweight Markdown renderer for documentation and learning text.

    Supports headings (#, ##, ###), paragraphs, bullet and numbered lists,
    fenced code blocks, inline ``code``, **bold**, [links](https://…),
    blockquotes and simple pipe tables (shown monospaced).
    """

    INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")

    def __init__(self, parent: tk.Misc, theme: Theme, height: int = 20, surface: str = "panel") -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        self.theme = theme
        p = theme.p
        self.text = tk.Text(self, height=height, wrap="word", bg=getattr(p, surface), fg=p.text, relief="flat", bd=0,
                            highlightthickness=0, padx=theme.pad(3), pady=theme.pad(2), selectbackground=p.selection,
                            font=theme.font("body"), cursor="arrow", spacing1=2, spacing3=2)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        make_read_only(self.text)
        t = self.text
        t.tag_configure("h1", font=theme.font("title"), spacing1=14, spacing3=8)
        t.tag_configure("h2", font=theme.font("heading"), spacing1=16, spacing3=6, foreground=p.text)
        t.tag_configure("h3", font=theme.font("body_bold"), spacing1=10, spacing3=4, foreground=p.text)
        t.tag_configure("bold", font=theme.font("body_bold"))
        t.tag_configure("italic", font=theme.font("body_italic"))
        t.tag_configure("code", font=theme.font("mono_small"), background=p.elevated, foreground=p.code_text)
        t.tag_configure("codeblock", font=theme.font("mono_small"), background=p.code_bg, foreground=p.code_text,
                        lmargin1=theme.pad(2), lmargin2=theme.pad(2), spacing1=0, spacing3=0)
        t.tag_configure("bullet", lmargin1=theme.pad(1.5), lmargin2=theme.pad(4))
        t.tag_configure("quote", foreground=p.text2, lmargin1=theme.pad(2), lmargin2=theme.pad(2))
        t.tag_configure("muted", foreground=p.text2)
        t.tag_configure("table", font=theme.font("mono_small"), foreground=p.text)
        t.tag_configure("link", foreground=p.blue, underline=True)
        t.tag_bind("link", "<Enter>", lambda e: t.configure(cursor="hand2"))
        t.tag_bind("link", "<Leave>", lambda e: t.configure(cursor="arrow"))
        self._links: dict[str, str] = {}

    @staticmethod
    def _join_paragraphs(markdown: str) -> list[str]:
        """Markdown semantics: a hard-wrapped line continues the paragraph or list item above it.

        Without this, the second half of a wrapped bullet was shown as a separate, unindented paragraph.
        """
        out: list[str] = []
        in_code = False
        joinable = False
        for raw in markdown.splitlines():
            stripped = raw.strip()
            if stripped.startswith("```"):
                in_code = not in_code
                out.append(raw)
                joinable = False
                continue
            starts_block = (not stripped or in_code or stripped.startswith(("#", "- ", "* ", ">", "|"))
                            or re.match(r"^\d+\.\s", stripped) is not None)
            if joinable and not starts_block:
                out[-1] = out[-1].rstrip() + " " + stripped
                continue
            out.append(raw)
            joinable = bool(stripped) and not in_code and not stripped.startswith(("#", "|"))
        return out

    def set_markdown(self, markdown: str) -> None:
        t = self.text
        t.delete("1.0", "end")
        self._links.clear()
        in_code = False
        for raw in self._join_paragraphs(markdown):
            line = raw.rstrip("\n")
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                t.insert("end", line + "\n", "codeblock")
                continue
            stripped = line.strip()
            if not stripped:
                t.insert("end", "\n")
                continue
            if stripped.startswith("### "):
                self._inline(stripped[4:], ("h3",))
            elif stripped.startswith("## "):
                self._inline(stripped[3:], ("h2",))
            elif stripped.startswith("# "):
                self._inline(stripped[2:], ("h1",))
            elif stripped.startswith(("- ", "* ")):
                t.insert("end", "•  ", ("bullet",))
                self._inline(stripped[2:], ("bullet",))
            elif re.match(r"^\d+\.\s", stripped):
                number, rest = stripped.split(".", 1)
                t.insert("end", f"{number}.  ", ("bullet",))
                self._inline(rest.strip(), ("bullet",))
            elif stripped.startswith(">"):
                self._inline(stripped.lstrip("> "), ("quote",))
            elif stripped.startswith("|"):
                if set(stripped.replace("|", "").strip()) <= set("-: "):
                    continue
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                t.insert("end", "  " + "  │  ".join(cells) + "\n", ("table",))
            else:
                self._inline(stripped, ())
        t.yview_moveto(0)

    def _inline(self, text: str, tags: tuple[str, ...]) -> None:
        t = self.text
        for part in self.INLINE.split(text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**"):
                t.insert("end", part[2:-2], tags + ("bold",))
            elif len(part) > 2 and part.startswith("*") and part.endswith("*"):
                t.insert("end", part[1:-1], tags + ("italic",))
            elif part.startswith("`") and part.endswith("`"):
                t.insert("end", part[1:-1], tags + ("code",))
            elif part.startswith("[") and "](" in part:
                label, url = part[1:-1].split("](", 1)
                link_tag = f"link{len(self._links)}"
                self._links[link_tag] = url
                t.tag_bind(link_tag, "<Button-1>", lambda e, u=url: webbrowser.open(u))
                t.insert("end", label, tags + ("link", link_tag))
            else:
                t.insert("end", part, tags)
        t.insert("end", "\n", tags)


def section_title(parent: tk.Misc, text: str, subtitle: Optional[str] = None, surface: str = "App",
                  pady: tuple[int, int] = (0, 8)) -> ttk.Frame:
    """Heading + optional subtitle used to structure pages."""
    frame = ttk.Frame(parent, style=f"{surface}.TFrame")
    ttk.Label(frame, text=text, style=f"{surface}.Heading.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(frame, text=subtitle, style=f"{surface}.Small.TLabel", wraplength=900, justify="left").pack(anchor="w")
    frame.pack(fill="x", pady=pady)
    return frame


def labeled_scale(parent: tk.Misc, theme: Theme, label: str, unit: str, from_: float, to: float, value: float,
                  command: Callable[[float], None], resolution: float = 1.0, decimals: int = 0,
                  tooltip: Optional[str] = None) -> tuple[ttk.Scale, tk.DoubleVar]:
    """A slider with its label and live value; ``command`` fires on release."""
    frame = ttk.Frame(parent, style="CardFlat.TFrame")
    frame.pack(fill="x", pady=(0, theme.pad(1)))
    head = ttk.Frame(frame, style="CardFlat.TFrame")
    head.pack(fill="x")
    ttk.Label(head, text=label, style="Card.Small.TLabel").pack(side="left")
    var = tk.DoubleVar(value=value)
    shown = ttk.Label(head, text=f"{value:.{decimals}f} {unit}", style="Card.Mono.TLabel")
    shown.pack(side="right")

    def on_move(_v: str) -> None:
        snapped = round(var.get() / resolution) * resolution
        shown.configure(text=f"{snapped:.{decimals}f} {unit}")

    scale = ttk.Scale(frame, from_=from_, to=to, variable=var, command=on_move)
    scale.pack(fill="x", pady=(2, 0))
    scale.bind("<ButtonRelease-1>", lambda e: command(round(var.get() / resolution) * resolution))
    if tooltip:
        Tooltip(frame, theme, tooltip)
    return scale, var


def grid_columns(frame: tk.Misc, count: int, uniform: str = "cols") -> None:
    """Give ``count`` grid columns equal weight."""
    for i in range(count):
        frame.columnconfigure(i, weight=1, uniform=uniform)
