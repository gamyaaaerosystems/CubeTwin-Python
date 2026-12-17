"""Premium canvas widgets: ring gauges, sparklines, tab bars, switches and chips.

These widgets are drawn with plain Tkinter Canvas primitives (no images, no
external packages) and only *display* values computed by the simulation.

* :class:`RingGauge` — circular gauge for a bounded quantity (e.g. SOC).
* :class:`Sparkline` — tiny trend line with the latest value highlighted.
* :class:`TabBar` — replaces a notebook's tabs with an animated underline bar.
* :class:`Switch` / :class:`Chip` — animated toggle switch and filter chip.
* :func:`fade_in` — fade a new window in.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Optional, Sequence

from ui.fast_canvas import FastCanvas
from ui.theme import Theme, blend


def draw_horizontal_gradient(canvas: tk.Canvas, width: int, height: int, left: str, right: str, step: int = 3,
                             tag: str = "gradient") -> None:
    """Fill the canvas with a left→right gradient made of thin rectangles."""
    canvas.delete(tag)
    for x in range(0, width + step, step):
        t = x / max(1, width)
        canvas.create_rectangle(x, 0, x + step, height, fill=blend(right, left, t), outline="", tags=(tag,))
    canvas.tag_lower(tag)


def pill(canvas: tk.Canvas, x: float, y: float, text: str, color: str, background: str, font, tags: tuple = (),
         anchor: str = "w") -> tuple[float, float, float, float]:
    """Rounded pill label; returns its bounding box."""
    item = canvas.create_text(x + 10, y, text=text, fill=color, font=font, anchor="w", tags=tags)
    x0, y0, x1, y1 = canvas.bbox(item)
    w = x1 - x0 + 20
    if anchor == "e":
        canvas.move(item, -w, 0)
        x -= w
    r = (y1 - y0 + 6) / 2
    shape = canvas.create_polygon(_rounded(x, y - r, x + w, y + r, r), smooth=True, fill=blend(color, background, 0.16),
                                  outline=blend(color, background, 0.45), tags=tags)
    canvas.tag_lower(shape, item)
    return x, y - r, x + w, y + r


def _rounded(x0: float, y0: float, x1: float, y1: float, r: float) -> list[float]:
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
            x0, y0 + r, x0, y0]


class RingGauge(FastCanvas):
    """Circular gauge: background track, value arc, centred value and label."""

    def __init__(self, parent: tk.Misc, theme: Theme, label: str, unit: str = "%", size: int = 96,
                 minimum: float = 0.0, maximum: float = 100.0, token: str = "twin", surface: str = "panel",
                 decimals: int = 1) -> None:
        self._large = size >= 112  # design size decides the value font; the drawn size follows the display scale
        size = theme.px(size)
        super().__init__(parent, width=size, height=size + 18, highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.label, self.unit, self.size = theme, label, unit, size
        theme.on_text_scale(lambda: self.winfo_exists() and self.draw())
        self.minimum, self.maximum, self.token, self.decimals = minimum, maximum, token, decimals
        self.surface = surface
        self._value: Optional[float] = None
        self._band: Optional[float] = None
        self._text: Optional[str] = None
        self._shown: Optional[float] = None
        self._job: Optional[str] = None
        self.draw()

    def draw(self) -> None:
        p, theme, s = self.theme.p, self.theme, self.size
        bg = self.theme.c(self.surface)
        self.delete("all")
        label_font = theme.font("caption_bold")
        width = max(s, label_font.measure(self.label) + 10)
        self.configure(width=width, height=s + label_font.metrics("linespace") + 8)
        self._ox = ox = (width - s) / 2  # the ring is centred; the caption may be wider than it
        pad = 9
        r_out = s / 2 - 2
        # fine tick ring outside the track (every 13.5°, longer every 67.5°)
        for i in range(21):
            angle = math.radians(225 - i * 13.5)
            long = i % 5 == 0
            r0 = r_out - (5 if long else 2.5)
            self.create_line(ox + s / 2 + r0 * math.cos(angle), s / 2 - r0 * math.sin(angle),
                             ox + s / 2 + r_out * math.cos(angle), s / 2 - r_out * math.sin(angle),
                             fill=blend(p.text3, bg, 0.75 if long else 0.45), width=1)
        self.track = self.create_arc(ox + pad, pad, ox + s - pad, s - pad, start=225, extent=-270, style="arc",
                                     outline=blend(p.text3, bg, 0.22), width=5)
        self.band = self.create_arc(ox + pad, pad, ox + s - pad, s - pad, start=225, extent=0, style="arc",
                                    outline=blend(self.theme.c(self.token), bg, 0.30), width=11)
        self.arc = self.create_arc(ox + pad, pad, ox + s - pad, s - pad, start=225, extent=0, style="arc",
                                   outline=self.theme.c(self.token), width=5)
        self.cap_glow = self.create_oval(0, 0, 0, 0, fill=blend(self.theme.c(self.token), bg, 0.30), outline="")
        self.cap = self.create_oval(0, 0, 0, 0, fill=self.theme.c(self.token), outline="")
        self._pad = pad
        value_font = theme.font("metric" if self._large else "metric_small")
        value_ls, unit_ls = value_font.metrics("linespace"), theme.font("caption").metrics("linespace")
        self.value_text = self.create_text(ox + s / 2, s / 2 - 3, text="—", fill=p.text, font=value_font)
        self.unit_text = self.create_text(ox + s / 2, s / 2 - 3 + value_ls / 2 + unit_ls / 2 - 3, text=self.unit,
                                          fill=p.text3, font=theme.font("caption"))
        self.label_text = self.create_text(ox + s / 2, s + 2 + label_font.metrics("linespace") / 2, text=self.label,
                                           fill=p.text2, font=label_font)
        self.set(self._value, band=self._band)

    def _place_cap(self, extent: float) -> None:
        if not extent:
            self.itemconfigure(self.cap, state="hidden")
            self.itemconfigure(self.cap_glow, state="hidden")
            return
        s, pad = self.size, self._pad
        r = s / 2 - pad
        angle = math.radians(225 + extent)
        x, y = self._ox + s / 2 + r * math.cos(angle), s / 2 - r * math.sin(angle)
        self.itemconfigure(self.cap, state="normal")
        self.itemconfigure(self.cap_glow, state="normal")
        self.coords(self.cap, x - 3.6, y - 3.6, x + 3.6, y + 3.6)
        self.coords(self.cap_glow, x - 7, y - 7, x + 7, y + 7)

    def _extent(self, value: float) -> float:
        frac = (value - self.minimum) / (self.maximum - self.minimum)
        return -270 * max(0.0, min(1.0, frac))

    def set(self, value: Optional[float], token: Optional[str] = None, band: Optional[float] = None,
            text: Optional[str] = None) -> None:
        """Set the value; the arc eases towards it (≈ 0.3 s) instead of jumping."""
        self._value, self._band, self._text = value, band, text
        if token and token != self.token:
            self.token = token
            self.itemconfigure(self.arc, outline=self.theme.c(token))
            self.itemconfigure(self.cap, fill=self.theme.c(token))
            self.itemconfigure(self.cap_glow, fill=blend(self.theme.c(token), self.theme.c(self.surface), 0.30))
            self.itemconfigure(self.band, outline=blend(self.theme.c(token), self.theme.c(self.surface), 0.30))
        if value is None:
            self._shown = None
            self.itemconfigure(self.arc, extent=0)
            self.itemconfigure(self.band, extent=0)
            self._place_cap(0)
            self.itemconfigure(self.value_text, text=text or "—")
            return
        if getattr(self, "_shown", None) is None:
            self._shown = self.minimum
        if self._job is None:
            self._step()

    def _step(self) -> None:
        self._job = None
        if self._value is None or not self.winfo_exists():
            return
        span = (self.maximum - self.minimum) or 1.0
        delta = self._value - self._shown
        if abs(delta) < span * 0.002:
            self._shown = self._value
        else:
            self._shown += delta * 0.28
            self._job = self.after(16, self._step)
        shown, band = self._shown, self._band
        self.itemconfigure(self.arc, extent=self._extent(shown))
        self._place_cap(self._extent(shown))
        if band:
            lo, hi = shown - band, shown + band
            self.itemconfigure(self.band, start=225 + self._extent(lo), extent=self._extent(hi) - self._extent(lo))
        else:
            self.itemconfigure(self.band, extent=0)
        self.itemconfigure(self.value_text, text=self._text or f"{shown:.{self.decimals}f}")

    def destroy(self) -> None:
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        super().destroy()


class Sparkline(FastCanvas):
    """Tiny trend line with min/max scaling and a highlighted last point."""

    def __init__(self, parent: tk.Misc, theme: Theme, token: str = "blue", height: int = 34, surface: str = "panel",
                 fill: bool = True) -> None:
        super().__init__(parent, height=theme.px(height), highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.token, self.surface, self.fill = theme, token, surface, fill
        self.values: list[float] = []
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, values: Sequence[Optional[float]], token: Optional[str] = None) -> None:
        clean = [v for v in values if v is not None]
        if token:
            self.token = token
        if clean == self.values:
            return
        self.values = clean
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        values = self.values[-180:]
        color = self.theme.c(self.token)
        bg = self.theme.c(self.surface)
        if w < 10 or len(values) < 2:
            self.create_text(w / 2, h / 2, text="collecting…", fill=self.theme.c("text3"), font=self.theme.font("caption"))
            return
        lo, hi = min(values), max(values)
        if hi - lo < 1e-9:
            lo, hi = lo - 0.5, hi + 0.5
        pad = 4
        n = len(values)
        pts: list[float] = []
        for i, v in enumerate(values):
            pts += [pad + (w - 2 * pad - 6) * i / (n - 1), h - pad - (h - 2 * pad) * (v - lo) / (hi - lo)]
        if self.fill:
            poly = pts + [pts[-2], h, pts[0], h]
            self.create_polygon(poly, fill=blend(color, bg, 0.12), outline="")
        self.create_line(*pts, fill=color, width=1.6, smooth=False)
        x, y = pts[-2], pts[-1]
        self.create_oval(x - 6, y - 6, x + 6, y + 6, fill=blend(color, bg, 0.25), outline="")
        self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline="")


# --------------------------------------------------------------------------- motion helpers
class _Animator:
    """Small mixin: run ``_tick`` every frame until it returns False; cancelled on destroy."""

    _anim_job: Optional[str] = None

    def _start_animation(self) -> None:
        if self._anim_job is None:
            self._anim_job = self.after(16, self._anim_frame)  # type: ignore[attr-defined]

    def _anim_frame(self) -> None:
        self._anim_job = None
        try:
            if self.winfo_exists() and self._tick():  # type: ignore[attr-defined]
                self._anim_job = self.after(16, self._anim_frame)  # type: ignore[attr-defined]
        except tk.TclError:
            pass

    def _tick(self) -> bool:
        return False

    def _cancel_animation(self) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)  # type: ignore[attr-defined]
            except tk.TclError:
                pass
            self._anim_job = None


def fade_in(window: tk.Toplevel, duration_ms: int = 180) -> None:
    """Fade a new top-level window in (ignored where the platform has no window alpha)."""
    try:
        window.attributes("-alpha", 0.0)
    except tk.TclError:
        return
    steps = max(1, duration_ms // 16)

    def step(i: int = 1) -> None:
        try:
            if window.winfo_exists():
                eased = 1 - (1 - i / steps) ** 3
                window.attributes("-alpha", min(1.0, eased))
                if i < steps:
                    window.after(16, step, i + 1)
        except tk.TclError:
            pass

    window.after(20, step)


class TabBar(_Animator, FastCanvas):
    """Text tabs with a sliding accent underline, driving a tab-less ttk.Notebook."""

    def __init__(self, parent: tk.Misc, theme: Theme, notebook, accent: str = "blue", surface: str = "bg") -> None:
        tk.Canvas.__init__(self, parent, height=theme.pad(4.75), highlightthickness=0, bd=0, bg=theme.c(surface),
                           takefocus=1)
        self.theme, self.notebook, self.accent, self.surface = theme, notebook, accent, surface
        self.tabs: list[tuple[str, int, float, float]] = []
        self._rows: list[int] = []  # row of each tab (tabs wrap onto a second row when they cannot fit)
        self._row_h = float(theme.pad(4.75))
        self._ind_y = 0.0
        self._ind: Optional[list[float]] = None
        self._target: tuple[float, float] = (0.0, 0.0)
        self._hover: Optional[int] = None
        self.bind("<Configure>", lambda e: self.layout())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Button-1>", self._click)
        self.bind("<Left>", lambda e: self._move(-1))
        self.bind("<Right>", lambda e: self._move(1))
        self.bind("<FocusIn>", lambda e: self._paint())
        self.bind("<FocusOut>", lambda e: self._paint())
        notebook.bind("<<NotebookTabChanged>>", lambda e: self._changed(), add="+")
        theme.on_text_scale(lambda: self.winfo_exists() and self.layout())

    def layout(self) -> None:
        theme, p = self.theme, self.theme.p
        self.delete("all")
        texts = [(tab_id, self.notebook.tab(tab_id, "text")) for tab_id in self.notebook.tabs()]
        available = max(self.winfo_width(), 120) - 4
        # Narrow window or large text: tighter padding, then the smaller font, then a second row.
        for role, units in (("body", 1.6), ("body", 1.0), ("small", 0.75)):
            font, pad = theme.font(role), theme.pad(units)
            if sum(font.measure(t) + 2 * pad + 2 for _id, t in texts) <= available:
                break
        self._row_h = row_h = max(theme.pad(4.75), font.metrics("linespace") + theme.pad(2.25))
        x, row = 2.0, 0
        placed = []
        for tab_id, text in texts:
            w = font.measure(text) + 2 * pad
            if x > 2 and x + w > available:
                x, row = 2.0, row + 1
            placed.append((tab_id, text, x, w, row))
            x += w + 2
        h = int(row_h * (row + 1))
        if int(self.cget("height")) != h:
            self.configure(height=h)
        self.create_line(0, h - 1, max(self.winfo_width(), 10), h - 1, fill=p.border, tags=("base",))
        self.tabs.clear()
        self._rows = []
        for tab_id, text, x, w, row in placed:
            top = row * row_h
            self.create_rectangle(x + 2, top + 5, x + w - 2, top + row_h - 7, fill="", outline="",
                                  tags=("bg", f"bg{len(self.tabs)}"))
            item = self.create_text(x + w / 2, top + (row_h - 3) / 2, text=text, font=font, fill=p.text2)
            self.tabs.append((tab_id, item, x, x + w))
            self._rows.append(row)
        color = theme.c(self.accent)
        self.glow = self.create_line(0, h - 2, 0, h - 2, fill=blend(color, theme.c(self.surface), 0.35), width=6,
                                     capstyle="round")
        self.indicator = self.create_line(0, h - 2, 0, h - 2, fill=color, width=3, capstyle="round")
        self._ind = None
        self._changed(animate=False)

    def _selected_index(self) -> int:
        try:
            current = self.notebook.select()
        except tk.TclError:
            return 0
        for i, (tab_id, *_rest) in enumerate(self.tabs):
            if str(tab_id) == str(current):
                return i
        return 0

    def _changed(self, animate: bool = True) -> None:
        if not self.tabs:
            return
        i = self._selected_index()
        _tab, _item, x0, x1 = self.tabs[i]
        inset = self.theme.pad(1.2)
        self._target = (x0 + inset, x1 - inset)
        new_y = (self._rows[i] + 1) * self._row_h - 2 if i < len(self._rows) else int(self.cget("height")) - 2
        if new_y != self._ind_y:  # another row: the underline jumps there instead of sliding across
            self._ind_y = new_y
            self._ind = None
        if self._ind is None or not animate:
            self._ind = list(self._target)
            self._place()
        else:
            self._start_animation()
        self._paint()

    def _place(self) -> None:
        y = self._ind_y or int(self.cget("height")) - 2
        assert self._ind is not None
        self.coords(self.indicator, self._ind[0], y, self._ind[1], y)
        self.coords(self.glow, self._ind[0], y, self._ind[1], y)

    def _tick(self) -> bool:
        assert self._ind is not None
        done = True
        for j in (0, 1):
            delta = self._target[j] - self._ind[j]
            if abs(delta) > 0.5:
                # leading edge moves faster than the trailing edge: a gentle "stretch"
                lead = (j == 1) == (delta > 0)
                self._ind[j] += delta * (0.34 if lead else 0.22)
                done = False
            else:
                self._ind[j] = self._target[j]
        self._place()
        return not done

    def _paint(self) -> None:
        p = self.theme.p
        selected = self._selected_index()
        focused = self.focus_get() is self
        for i, (_tab, item, _x0, _x1) in enumerate(self.tabs):
            color = p.text if i == selected else (p.text if i == self._hover else p.text2)
            self.itemconfigure(item, fill=color)
            bg = p.hover if i == self._hover and i != selected else ""
            if focused and i == selected:
                bg = blend(self.theme.c(self.accent), self.theme.c(self.surface), 0.10)
            self.itemconfigure(f"bg{i}", fill=bg)

    def _index_at(self, x: float, y: float = 0.0) -> Optional[int]:
        row = int(y // self._row_h) if self._row_h else 0
        for i, (_tab, _item, x0, x1) in enumerate(self.tabs):
            if x0 <= x <= x1 and (i >= len(self._rows) or self._rows[i] == row):
                return i
        return None

    def _set_hover(self, index: Optional[int]) -> None:
        if index != self._hover:
            self._hover = index
            self.configure(cursor="hand2" if index is not None else "")
            self._paint()

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._index_at(event.x, event.y))

    def _click(self, event: tk.Event) -> None:
        index = self._index_at(event.x, event.y)
        if index is not None:
            self.notebook.select(self.tabs[index][0])

    def _move(self, step: int) -> str:
        if self.tabs:
            index = (self._selected_index() + step) % len(self.tabs)
            self.notebook.select(self.tabs[index][0])
        return "break"

    def destroy(self) -> None:
        self._cancel_animation()
        tk.Canvas.destroy(self)


def install_tab_bar(notebook, theme: Theme, accent: str = "blue", surface: str = "bg") -> Optional[TabBar]:
    """Hide ``notebook``'s native tabs and pack an animated :class:`TabBar` above it."""
    if notebook.winfo_manager() != "pack":
        return None
    style = theme.style
    style.layout("Bare.TNotebook.Tab", [])
    style.configure("Bare.TNotebook", background=theme.c(surface), borderwidth=0, bordercolor=theme.c(surface),
                    lightcolor=theme.c(surface), darkcolor=theme.c(surface), tabmargins=0, padding=0)
    notebook.configure(style="Bare.TNotebook")
    info = notebook.pack_info()
    bar = TabBar(notebook.master, theme, notebook, accent, surface)
    bar.pack(fill="x", before=notebook, padx=info.get("padx", 0))
    bar.after_idle(bar.layout)
    return bar


class Switch(_Animator, FastCanvas):
    """Animated on/off switch bound to a ``BooleanVar`` (a modern replacement for a check box)."""

    def __init__(self, parent: tk.Misc, theme: Theme, text: str, variable: tk.BooleanVar,
                 command: Optional[Callable[[], None]] = None, surface: str = "panel", token: str = "blue") -> None:
        font = theme.font("small")
        self.tw, self.th = 30, 17
        width = self.tw + 8 + font.measure(text) + 2
        tk.Canvas.__init__(self, parent, width=width, height=max(self.th + 4, font.metrics("linespace") + 2),
                           highlightthickness=0, bd=0, bg=theme.c(surface), takefocus=1)
        self.theme, self.text, self.variable, self.command = theme, text, variable, command
        self.surface, self.token = surface, token
        self._pos = 1.0 if variable.get() else 0.0
        h = int(self.cget("height"))
        y0 = (h - self.th) / 2
        r = self.th / 2
        self.track = self.create_polygon(_rounded(1, y0, self.tw, y0 + self.th, r), smooth=True, outline="")
        self.knob = self.create_oval(0, 0, 0, 0, outline="")
        self.label = self.create_text(self.tw + 8, h / 2, text=text, anchor="w", font=font)
        self.bind("<Button-1>", lambda e: self.toggle())
        self.bind("<space>", lambda e: self.toggle())
        self.bind("<Enter>", lambda e: self.configure(cursor="hand2"))
        self.bind("<Leave>", lambda e: self.configure(cursor=""))
        self._trace = variable.trace_add("write", lambda *a: self._start_animation())
        self._paint()

    def toggle(self) -> None:
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()

    def _tick(self) -> bool:
        target = 1.0 if self.variable.get() else 0.0
        self._pos += (target - self._pos) * 0.35
        if abs(target - self._pos) < 0.02:
            self._pos = target
        self._paint()
        return self._pos != target

    def _paint(self) -> None:
        p = self.theme.p
        surface = self.theme.c(self.surface)
        on_color = self.theme.c(self.token)
        off_color = blend(p.text3, surface, 0.45)
        self.itemconfigure(self.track, fill=blend(on_color, off_color, self._pos))
        h = int(self.cget("height"))
        y0 = (h - self.th) / 2
        d = self.th - 4
        x = 3 + (self.tw - d - 5) * self._pos
        self.coords(self.knob, x, y0 + 2, x + d, y0 + 2 + d)
        self.itemconfigure(self.knob, fill="#FFFFFF" if self.theme.dark else "#FFFFFF")
        self.itemconfigure(self.label, fill=p.text if self.variable.get() else p.text2)

    def destroy(self) -> None:
        self._cancel_animation()
        try:
            self.variable.trace_remove("write", self._trace)
        except tk.TclError:
            pass
        tk.Canvas.destroy(self)


class Chip(FastCanvas):
    """Toggleable filter chip (rounded pill) bound to a ``BooleanVar``."""

    def __init__(self, parent: tk.Misc, theme: Theme, text: str, variable: tk.BooleanVar,
                 command: Optional[Callable[[], None]] = None, token: str = "blue", surface: str = "panel") -> None:
        font = theme.font("caption_bold")
        width = font.measure(text) + 26
        height = font.metrics("linespace") + 10
        tk.Canvas.__init__(self, parent, width=width, height=height, highlightthickness=0, bd=0, bg=theme.c(surface),
                           takefocus=1)
        self.theme, self.variable, self.command, self.token, self.surface = theme, variable, command, token, surface
        self.shape = self.create_polygon(_rounded(1, 1, width - 1, height - 1, (height - 2) / 2), smooth=True, width=1)
        self.dot = self.create_oval(9, height / 2 - 3, 15, height / 2 + 3, outline="")
        self.label = self.create_text(19, height / 2, text=text, anchor="w", font=font)
        self.bind("<Button-1>", lambda e: self.toggle())
        self.bind("<space>", lambda e: self.toggle())
        self.bind("<Enter>", lambda e: (self.configure(cursor="hand2"), self._paint(True)))
        self.bind("<Leave>", lambda e: (self.configure(cursor=""), self._paint(False)))
        self._trace = variable.trace_add("write", lambda *a: self._paint())
        self._paint()

    def toggle(self) -> None:
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()

    def _paint(self, hover: bool = False) -> None:
        p = self.theme.p
        surface = self.theme.c(self.surface)
        color = self.theme.c(self.token)
        if self.variable.get():
            self.itemconfigure(self.shape, fill=blend(color, surface, 0.22 if hover else 0.16),
                               outline=blend(color, surface, 0.6))
            self.itemconfigure(self.dot, fill=color)
            self.itemconfigure(self.label, fill=p.text)
        else:
            self.itemconfigure(self.shape, fill=p.hover if hover else surface, outline=p.border_strong)
            self.itemconfigure(self.dot, fill=p.text3)
            self.itemconfigure(self.label, fill=p.text3)

    def destroy(self) -> None:
        try:
            self.variable.trace_remove("write", self._trace)
        except tk.TclError:
            pass
        tk.Canvas.destroy(self)


def make_hoverable(card: tk.Misc, theme: Theme, accent: str, on_click: Optional[Callable[[], None]] = None) -> None:
    """Give a ``Card`` an accent-coloured border while the pointer is over it; optionally make it clickable."""
    style_name = f"Hover{accent}.Card.TFrame"
    color = theme.c(accent)
    theme.style.configure(style_name, background=theme.c("panel"), bordercolor=color, lightcolor=color, darkcolor=color,
                          borderwidth=1, relief="solid")

    def inside() -> bool:
        try:
            x, y = card.winfo_pointerxy()
            widget = card.winfo_containing(x, y)
        except (tk.TclError, KeyError):
            return False
        while widget is not None:
            if widget is card:
                return True
            widget = getattr(widget, "master", None)
        return False

    def update(_event: Optional[tk.Event] = None) -> None:
        try:
            card.configure(style=style_name if inside() else "Card.TFrame")
        except tk.TclError:
            pass

    def bind_tree(widget: tk.Misc) -> None:
        widget.bind("<Enter>", update, add="+")
        widget.bind("<Leave>", lambda e: widget.after(10, update), add="+")
        clickable = not isinstance(widget, (tk.Button,)) and widget.winfo_class() not in ("TButton", "TEntry", "TCombobox")
        if on_click and clickable:
            widget.bind("<Button-1>", lambda e: on_click(), add="+")
            try:
                widget.configure(cursor="hand2")
            except tk.TclError:
                pass
        for child in widget.winfo_children():
            bind_tree(child)

    bind_tree(card)
