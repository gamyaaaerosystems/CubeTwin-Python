"""Overview widgets for the dashboard: top bar, orbit view, metric bars, status list and dock.

Everything here is drawn with plain Tkinter canvas primitives (no images, no
external packages). The widgets only *display* values computed by the
simulation; clicking them opens the same workspaces the dashboard always had.

* :class:`TopBar` — product identity, page title with the tagline, and the
  quick actions (theme, text size, About, Legal).
* :class:`OrbitView` — the simulated orbit: the satellite marker follows the
  real orbit phase, and it is inside the drawn shadow exactly while the
  simulation is in eclipse.
* :class:`MetricBar` — a label, a value and a slim eased progress bar.
* :class:`StatusList` — a checklist of subsystem states with clickable rows.
* :class:`Dock` — icon navigation for every workspace (a dot marks open
  windows) plus the window actions after a divider.
"""

from __future__ import annotations

import math
import random
import tkinter as tk
from typing import TYPE_CHECKING, Callable, Optional, Sequence

from simulation.simulation_clock import format_duration
from ui.fast_canvas import FastCanvas
from ui.theme import Theme, blend

if TYPE_CHECKING:
    from ui.app import CubeTwinApp


def follow_text_size(widget: tk.Misc, theme: Theme, redraw: Callable[[], None]) -> None:
    """Redraw ``widget`` when the text size changes (A− / A+), while it still exists."""
    def listener() -> None:
        try:
            if widget.winfo_exists():
                redraw()
        except tk.TclError:
            pass
    theme.on_text_scale(listener)


def _ls(theme: Theme, role: str) -> int:
    return theme.font(role).metrics("linespace")


def fit_text(font, text: str, width: float) -> str:
    """``text`` shortened with an ellipsis so it fits ``width`` pixels (canvas text does not clip itself)."""
    if width <= 0 or font.measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if font.measure(text[:mid].rstrip() + "…") <= width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + "…" if low else "…"


def _gradient(canvas: tk.Canvas, width: int, height: int, left: str, right: str, step: int = 4) -> None:
    for x in range(0, width + step, step):
        canvas.create_rectangle(x, 0, x + step, height, fill=blend(right, left, x / max(1, width)), outline="")


def rounded_rect(canvas: tk.Canvas, x0: float, y0: float, x1: float, y1: float, r: float, **kw) -> int:
    """A smooth rounded rectangle (polygon with doubled corner points)."""
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1,
           x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, **kw)


# --------------------------------------------------------------------------- top bar
class TopBar(FastCanvas):
    """Identity on the left, page title and tagline in the centre, quick actions on the right."""

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", title: str, subtitle: str, page: str, caption: str,
                 actions: Sequence[tuple[str, Callable[[], None], str]], height: int = 76) -> None:
        height = app.theme.px(height)
        super().__init__(parent, height=height, highlightthickness=0, bd=0, bg=app.theme.c("bg"))
        self.app, self.theme = app, app.theme
        self.title, self.subtitle, self.page, self.caption = title, subtitle, page, caption
        self.actions = list(actions)
        self._min_height = height
        self.bind("<Configure>", lambda e: self.draw())
        follow_text_size(self, self.theme, self.draw)

    def draw(self) -> None:
        theme, p = self.theme, self.theme.p
        wanted = max(self._min_height, _ls(theme, "title") + _ls(theme, "small") + 30)
        if int(self.cget("height")) != wanted:
            self.configure(height=wanted)
        w, h = max(self.winfo_width(), 600), max(self.winfo_height(), 60)
        self.delete("all")
        dark = theme.dark
        top = (h - _ls(theme, "title") - _ls(theme, "small") - 2) / 2
        y_title, y_sub = top + _ls(theme, "title") / 2, top + _ls(theme, "title") + 2 + _ls(theme, "small") / 2
        top = (h - _ls(theme, "heading") - _ls(theme, "small") - 4) / 2
        y_page, y_caption = top + _ls(theme, "heading") / 2, top + _ls(theme, "heading") + 4 + _ls(theme, "small") / 2
        _gradient(self, w, h, blend(p.blue, p.bg, 0.09 if dark else 0.04), blend(p.violet, p.bg, 0.10 if dark else 0.04))
        if dark:
            rng = random.Random(7)
            for _ in range(int(w / 16)):
                x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.choice((0.5, 0.7, 0.9, 1.1))
                self.create_oval(x - r, y - r, x + r, y + r, fill=blend(p.text, p.bg, rng.uniform(0.15, 0.4)), outline="")
        self.create_line(0, h - 1, w, h - 1, fill=p.border)
        x = theme.pad(3)
        if self.app.logo is not None:
            self.create_image(x, h / 2, image=self.app.logo, anchor="w")
            x += self.app.logo.width() + 14
        self.create_text(x, y_title, text=self.title, anchor="w", fill=p.text, font=theme.font("title"))
        actions_w = sum(theme.font("small_bold").measure(t) + 22 for t, _c, _t in self.actions)
        right_start = w - theme.pad(3) - actions_w
        subtitle = fit_text(theme.font("small"), self.subtitle, right_start - x - 24)
        self.create_text(x + 1, y_sub, text=subtitle, anchor="w", fill=p.text2, font=theme.font("small"))
        left_end = x + max(theme.font("title").measure(self.title), theme.font("small").measure(subtitle))
        room = 2 * (min(w / 2 - left_end, right_start - w / 2) - 20)  # centred text must clear both sides
        if theme.font("heading").measure(self.page) <= room:
            self.create_text(w / 2, y_page, text=self.page, fill=p.text, font=theme.font("heading"))
            if theme.font("small").measure(self.caption) <= room:
                self.create_text(w / 2, y_caption, text=self.caption, fill=p.text3, font=theme.font("small"))
        ax = w - theme.pad(3)
        for text, command, _tip in reversed(self.actions):
            item = self.create_text(ax, h / 2, text=text, anchor="e", fill=p.text2, font=theme.font("small_bold"))
            bx = self.bbox(item)
            hit = self.create_rectangle(bx[0] - 9, bx[1] - 7, bx[2] + 9, bx[3] + 7, outline="", fill="")
            for target in (item, hit):
                self.tag_bind(target, "<Button-1>", lambda e, c=command: c())
                self.tag_bind(target, "<Enter>", lambda e, i=item: (self.itemconfigure(i, fill=p.text),
                                                                     self.configure(cursor="hand2")))
                self.tag_bind(target, "<Leave>", lambda e, i=item: (self.itemconfigure(i, fill=p.text2),
                                                                     self.configure(cursor="")))
            ax = bx[0] - 22


# --------------------------------------------------------------------------- orbit
class OrbitView(FastCanvas):
    """Earth, orbit, Sun and the satellite at its simulated orbit phase."""

    TRAIL = 7

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", height: int = 190, surface: str = "panel") -> None:
        height = app.theme.px(height)
        super().__init__(parent, height=height, highlightthickness=0, bd=0, bg=app.theme.c(surface))
        self.app, self.theme, self.surface = app, app.theme, surface
        self._geom: Optional[tuple[float, float, float, float]] = None
        self._shadow_half = math.asin(0.78)
        self._sat: list[int] = []
        self._trail: list[int] = []
        self._info: Optional[int] = None
        self._info2: Optional[int] = None
        self._glow = 0.0
        self._base_height = height
        self.bind("<Configure>", lambda e: self.draw())
        follow_text_size(self, self.theme, self.draw)

    def draw(self) -> None:
        theme, p = self.theme, self.theme.p
        bg = theme.c(self.surface)
        text_h = _ls(theme, "small_bold") + _ls(theme, "caption") + 16
        wanted = self._base_height + max(0, text_h - 44)
        if int(self.cget("height")) != wanted:
            self.configure(height=wanted)
        w, h = max(self.winfo_width(), 220), max(self.winfo_height(), 140)
        self.delete("all")
        rx = min(w * 0.36, 170)
        ry = min((h - text_h) * 0.36, rx * 0.40)
        cx, cy = w * 0.44, (h - text_h) / 2 + 6
        earth_r = ry * 0.78
        self._shadow_half = math.asin(earth_r / ry)
        # soft halo around the Earth
        for i, k in enumerate((2.3, 1.85, 1.5)):
            self.create_oval(cx - earth_r * k, cy - earth_r * k, cx + earth_r * k, cy + earth_r * k,
                             fill=blend(p.blue, bg, 0.035 + 0.03 * i), outline="")
        # Earth's shadow: a cylinder away from the Sun that fades into space
        left_end = cx - rx - 18
        steps = 22
        for i in range(steps):
            x0 = cx - (cx - left_end) * (i + 1) / steps
            x1 = cx - (cx - left_end) * i / steps
            strength = 0.34 * (1 - i / steps) ** 1.4 + 0.05
            self.create_rectangle(x0, cy - earth_r, x1 + 1, cy + earth_r, outline="",
                                  fill=blend("#000000", bg, strength if theme.dark else strength * 0.35))
        # orbit
        self.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, outline=blend(p.text2, bg, 0.40), dash=(2, 4))
        # Earth: layered discs, night side, thin atmosphere
        for i, k in enumerate((1.0, 0.84, 0.66)):
            col = blend(p.blue, bg, 0.42 + 0.17 * i)
            off = (1 - k) * earth_r * 0.45
            self.create_oval(cx - earth_r * k + off, cy - earth_r * k, cx + earth_r * k + off, cy + earth_r * k,
                             fill=col, outline="")
        self.create_arc(cx - earth_r, cy - earth_r, cx + earth_r, cy + earth_r, start=90, extent=180, style="pieslice",
                        fill=blend(p.blue, bg, 0.16), outline="")
        self.create_oval(cx - earth_r - 1.5, cy - earth_r - 1.5, cx + earth_r + 1.5, cy + earth_r + 1.5,
                         outline=blend(p.twin, bg, 0.45), width=1)
        # Sun
        sx = min(w - 18, cx + rx + 34)
        for r, a in ((15, 0.10), (10, 0.22)):
            self.create_oval(sx - r, cy - r, sx + r, cy + r, fill=blend(p.amber, bg, a), outline="")
        self.create_oval(sx - 6, cy - 6, sx + 6, cy + 6, fill=p.amber, outline="")
        self.create_text(sx, cy + 24, text="Sun", fill=p.text3, font=theme.font("caption"))
        self._geom = (cx, cy, rx, ry)
        self._trail = [self.create_oval(0, 0, 0, 0, fill="", outline="") for _ in range(self.TRAIL)]
        self._sat = [self.create_oval(0, 0, 0, 0, fill="", outline=""), self.create_oval(0, 0, 0, 0, fill="", outline="")]
        y1 = h - text_h + 6 + _ls(theme, "small_bold") / 2
        y2 = h - text_h + 8 + _ls(theme, "small_bold") + _ls(theme, "caption") / 2
        self._info = self.create_text(16, y1, text="", anchor="w", fill=p.text, font=theme.font("small_bold"))
        self._info2 = self.create_text(16, y2, text="", anchor="w", fill=p.text2, font=theme.font("caption"))
        self.update_orbit()

    def _angle(self, phase: float) -> float:
        """Map orbit phase to an angle so the eclipse arc is exactly the drawn shadow."""
        orbit = self.app.engine.environment.orbit
        f = orbit.eclipse_duration_s / orbit.period_s
        d = ((phase - (1 - f / 2) + 0.5) % 1.0) - 0.5  # 0 at the middle of the eclipse
        if not 0 < f < 1:
            return math.pi + 2 * math.pi * d
        half, h = f / 2, self._shadow_half
        if abs(d) <= half:
            g = d / half * h
        else:
            g = math.copysign(h + (abs(d) - half) / (0.5 - half) * (math.pi - h), d)
        return math.pi + g

    def _point(self, phase: float) -> tuple[float, float]:
        cx, cy, rx, ry = self._geom  # type: ignore[misc]
        a = self._angle(phase)
        return cx + rx * math.cos(a), cy - ry * math.sin(a)

    def update_orbit(self) -> None:
        if not self._geom or not self._sat:
            return
        p, theme = self.theme.p, self.theme
        bg = theme.c(self.surface)
        engine = self.app.engine
        env = engine.environment_state
        phase = env.orbit_phase_fraction
        sunlit = env.in_sunlight
        color = p.amber if sunlit else p.twin
        for i, item in enumerate(self._trail):
            tx, ty = self._point(phase - (i + 1) * 0.011)
            r = 2.6 - i * 0.25
            self.coords(item, tx - r, ty - r, tx + r, ty + r)
            self.itemconfigure(item, fill=blend(color, bg, 0.55 * (1 - i / self.TRAIL)))
        x, y = self._point(phase)
        g = 8 + 3 * abs(1 - self._glow)
        self.coords(self._sat[0], x - g, y - g, x + g, y + g)
        self.itemconfigure(self._sat[0], fill=blend(color, bg, 0.22))
        self.coords(self._sat[1], x - 4, y - 4, x + 4, y + 4)
        self.itemconfigure(self._sat[1], fill=color)
        orbit = engine.environment.orbit
        number = int((engine.time_s + orbit.initial_phase_s) // orbit.period_s) + 1
        transition = env.time_to_transition_s
        nxt = "manual override" if transition == float("inf") else (
            f"eclipse in {format_duration(transition)}" if sunlit else f"sunrise in {format_duration(transition)}")
        self.itemconfigure(self._info, text=f"{'SUNLIGHT' if sunlit else 'ECLIPSE'}  ·  orbit {number}", fill=color)
        self.itemconfigure(self._info2, text=f"{phase:.0%} of orbit  ·  {nxt}")

    def animate(self, dt: float) -> None:
        self._glow = (self._glow + dt * 1.2) % 2.0
        self.update_orbit()


# --------------------------------------------------------------------------- metric bar
class MetricBar(FastCanvas):
    """Label and value above a slim progress bar that eases to its target."""

    def __init__(self, parent: tk.Misc, theme: Theme, label: str, token: str = "blue", surface: str = "panel",
                 tooltip: str = "") -> None:
        super().__init__(parent, height=48, highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.label, self.token, self.surface = theme, label, token, surface
        self._value_text, self._target, self._shown = "—", 0.0, 0.0
        self._items: dict[str, int] = {}
        self._bar_y = 36.0
        self.bind("<Configure>", lambda e: self.draw())
        follow_text_size(self, self.theme, self.draw)

    def draw(self) -> None:
        p, theme = self.theme.p, self.theme
        bg = theme.c(self.surface)
        line = _ls(theme, "body_bold")
        self._bar_y = line + 14
        if int(self.cget("height")) != int(self._bar_y + 12):
            self.configure(height=int(self._bar_y + 12))
        w = max(self.winfo_width(), 80)
        self.delete("all")
        y, by = line / 2 + 2, self._bar_y
        self._items = {
            "label": self.create_text(0, y, text=self.label, anchor="w", fill=p.text2, font=theme.font("small")),
            "value": self.create_text(w - 1, y, text=self._value_text, anchor="e", fill=p.text,
                                      font=theme.font("body_bold")),
            "track": self.create_line(3, by, w - 3, by, fill=blend(p.text3, bg, 0.22), width=4, capstyle="round"),
            "fill": self.create_line(3, by, 3, by, fill=theme.c(self.token), width=4, capstyle="round"),
        }
        self._place()

    def _place(self) -> None:
        if not self._items:
            return
        w = max(self.winfo_width(), 80)
        frac = max(0.0, min(1.0, self._shown))
        x1 = 3 + (w - 6) * frac
        if frac <= 0.001:
            self.itemconfigure(self._items["fill"], state="hidden")
        else:
            self.itemconfigure(self._items["fill"], state="normal")
            self.coords(self._items["fill"], 3, self._bar_y, max(3.5, x1), self._bar_y)

    def set(self, value_text: str, fraction: Optional[float], token: Optional[str] = None) -> None:
        self._value_text = value_text
        self._target = 0.0 if fraction is None else max(0.0, min(1.0, fraction))
        if self._items:
            self.itemconfigure(self._items["value"], text=value_text)
        if token and token != self.token:
            self.token = token
            if self._items:
                self.itemconfigure(self._items["fill"], fill=self.theme.c(token))

    def animate(self, dt: float) -> None:
        if abs(self._target - self._shown) > 0.0005:
            self._shown += (self._target - self._shown) * min(1.0, dt * 7)
            self._place()


# --------------------------------------------------------------------------- status list
LEVEL_TOKENS = {"ok": "success", "normal": "text2", "warn": "warning", "error": "error", "off": "text3"}


class StatusList(FastCanvas):
    """Checklist of subsystem states; each row can open the workspace that explains it."""

    def __init__(self, parent: tk.Misc, theme: Theme, rows: Sequence[tuple[str, str, Optional[Callable[[], None]], str]],
                 surface: str = "panel") -> None:
        self.ROW = max(theme.px(46), _ls(theme, "caption_bold") + _ls(theme, "small") + 16)
        super().__init__(parent, height=len(rows) * self.ROW + 4, highlightthickness=0, bd=0, bg=theme.c(surface))
        self.theme, self.surface = theme, surface
        self.rows = list(rows)  # (key, title, on_click, tooltip)
        self.state: dict[str, tuple[str, str]] = {key: ("—", "off") for key, *_ in self.rows}
        self._items: dict[str, dict[str, int]] = {}
        self._hover: Optional[str] = None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Button-1>", self._click)
        follow_text_size(self, theme, self.draw)

    def draw(self) -> None:
        p, theme = self.theme.p, self.theme
        bg = theme.c(self.surface)
        self.ROW = max(theme.px(46), _ls(theme, "caption_bold") + _ls(theme, "small") + 16)
        if int(self.cget("height")) != len(self.rows) * self.ROW + 4:
            self.configure(height=len(self.rows) * self.ROW + 4)
        w = max(self.winfo_width(), 160)
        self.delete("all")
        self._items = {}
        t_y = 6 + _ls(theme, "caption_bold") / 2
        s_y = 8 + _ls(theme, "caption_bold") + _ls(theme, "small") / 2
        for index, (key, title, _cb, _tip) in enumerate(self.rows):
            y0 = index * self.ROW + 2
            items = {
                "hover": rounded_rect(self, 0, y0, w, y0 + self.ROW - 4, 10, fill=bg, outline=""),
                "ring": self.create_oval(8, y0 + self.ROW / 2 - 13, 30, y0 + self.ROW / 2 + 9, fill="", outline=""),
                "mark": self.create_line(0, 0, 0, 0, fill=bg, width=2, capstyle="round", joinstyle="round"),
                "mark2": self.create_line(0, 0, 0, 0, fill=bg, width=2, capstyle="round"),
                "title": self.create_text(42, y0 + t_y, text=title.upper(), anchor="w", fill=p.text2,
                                          font=theme.font("caption_bold")),
                "status": self.create_text(42, y0 + s_y, text="", anchor="w", fill=p.text3, font=theme.font("small")),
                "chev": self.create_text(w - 10, y0 + self.ROW / 2 - 2, text="›", anchor="e", fill=bg,
                                         font=theme.font("heading")),
            }
            self._items[key] = items
            self._paint(key)

    def _paint(self, key: str) -> None:
        items = self._items.get(key)
        if not items:
            return
        p, theme = self.theme.p, self.theme
        bg = theme.c(self.surface)
        text, level = self.state[key]
        color = theme.c(LEVEL_TOKENS.get(level, "text3"))
        index = [r[0] for r in self.rows].index(key)
        y0 = index * self.ROW + 2
        cx, cy = 19, y0 + self.ROW / 2 - 2
        if level == "off":
            self.itemconfigure(items["ring"], fill="", outline=blend(p.text3, bg, 0.7), width=1.5)
        else:
            self.itemconfigure(items["ring"], fill=blend(color, bg, 0.9 if level != "normal" else 0.55), outline="")
        if level in ("ok", "normal"):
            self.coords(items["mark"], cx - 5, cy, cx - 1.5, cy + 3.5, cx + 5, cy - 3.5)
            self.coords(items["mark2"], cx, cy, cx, cy)
        elif level == "warn":
            self.coords(items["mark"], cx, cy - 5, cx, cy + 1)
            self.coords(items["mark2"], cx, cy + 4.5, cx, cy + 4.6)
        elif level == "error":
            self.coords(items["mark"], cx - 4, cy - 4, cx + 4, cy + 4)
            self.coords(items["mark2"], cx - 4, cy + 4, cx + 4, cy - 4)
        else:
            self.coords(items["mark"], cx - 4, cy, cx + 4, cy)
            self.coords(items["mark2"], cx, cy, cx, cy)
        mark = bg if level != "off" else blend(p.text3, bg, 0.7)
        self.itemconfigure(items["mark"], fill=mark)
        self.itemconfigure(items["mark2"], fill=mark)
        width = max(self.winfo_width(), 160) - 42 - 24
        self.itemconfigure(items["status"], text=fit_text(theme.font("small"), text, width),
                           fill=p.text if level in ("ok", "warn", "error") else p.text3)
        hovered = self._hover == key and self.rows[index][2] is not None
        self.itemconfigure(items["hover"], fill=theme.c("hover") if hovered else bg)
        self.itemconfigure(items["chev"], fill=p.text3 if hovered else bg)

    def set(self, key: str, text: str, level: str) -> None:
        if self.state.get(key) != (text, level):
            self.state[key] = (text, level)
            self._paint(key)

    def _row_at(self, y: float) -> Optional[str]:
        index = int((y - 2) // self.ROW)
        return self.rows[index][0] if 0 <= index < len(self.rows) else None

    def _set_hover(self, key: Optional[str]) -> None:
        if key != self._hover:
            old, self._hover = self._hover, key
            for k in (old, key):
                if k:
                    self._paint(k)
            clickable = key is not None and dict((r[0], r[2]) for r in self.rows).get(key) is not None
            self.configure(cursor="hand2" if clickable else "")

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._row_at(event.y))

    def _click(self, event: tk.Event) -> None:
        key = self._row_at(event.y)
        callback = dict((r[0], r[2]) for r in self.rows).get(key) if key else None
        if callback:
            callback()


# --------------------------------------------------------------------------- dock icons
def _icon(canvas: tk.Canvas, name: str, cx: float, cy: float) -> list[tuple[int, str]]:
    """Draw a 22-px line icon; returns (item, colour attribute) pairs for recolouring."""
    out: list[tuple[int, str]] = []
    line = dict(width=1.7, capstyle="round", joinstyle="round")

    def L(*pts: float) -> None:
        out.append((canvas.create_line(*pts, **line), "fill"))

    def O(x0: float, y0: float, x1: float, y1: float) -> None:
        out.append((canvas.create_oval(x0, y0, x1, y1, width=1.7), "outline"))

    def R(x0: float, y0: float, x1: float, y1: float, r: float = 2.5) -> None:
        out.append((rounded_rect(canvas, x0, y0, x1, y1, r, fill="", width=1.7), "outline"))

    def A(x0: float, y0: float, x1: float, y1: float, start: float, extent: float) -> None:
        out.append((canvas.create_arc(x0, y0, x1, y1, start=start, extent=extent, style="arc", width=1.7), "outline"))

    x, y = cx, cy
    if name == "overview":  # a gauge
        A(x - 10, y - 10, x + 10, y + 10, -30, 240)
        L(x, y + 1, x + 5, y - 5)
        out.append((canvas.create_oval(x - 2, y - 1, x + 2, y + 3, width=0), "fill"))
    elif name == "live":  # 2×2 tiled windows
        for dx in (-5.5, 5.5):
            for dy in (-4.5, 4.5):
                R(x + dx - 4.5, y + dy - 3.5, x + dx + 4.5, y + dy + 3.5, 1.5)
    elif name == "all":  # stacked windows
        R(x - 10, y - 2, x + 4, y + 8, 2)
        L(x - 6, y - 2, x - 6, y - 6, x + 8, y - 6, x + 8, y + 4, x + 4, y + 4)
    elif name == "reset":  # window re-centred
        R(x - 10, y - 8, x + 10, y + 8, 3)
        R(x - 4, y - 3, x + 4, y + 3, 1.5)
    elif name == "hardware":
        R(x - 4.5, y - 5, x + 4.5, y + 5, 1.5)
        R(x - 13, y - 3.5, x - 7, y + 3.5, 1)
        R(x + 7, y - 3.5, x + 13, y + 3.5, 1)
        L(x - 7, y, x - 4.5, y)
        L(x + 4.5, y, x + 7, y)
    elif name == "firmware":
        R(x - 6, y - 6, x + 6, y + 6, 2)
        for d in (-3, 0, 3):
            L(x + d, y - 6, x + d, y - 9)
            L(x + d, y + 6, x + d, y + 9)
            L(x - 6, y + d, x - 9, y + d)
            L(x + 6, y + d, x + 9, y + d)
    elif name == "twin":
        O(x - 10, y - 6, x + 2, y + 6)
        O(x - 2, y - 6, x + 10, y + 6)
    elif name == "software":
        R(x - 10, y - 8, x + 10, y + 5, 2)
        L(x, y + 5, x, y + 9)
        L(x - 5, y + 9, x + 5, y + 9)
    elif name == "communication":
        out.append((canvas.create_oval(x - 1.8, y + 4.2, x + 1.8, y + 7.8, width=0), "fill"))
        A(x - 6, y - 0, x + 6, y + 12, 45, 90)
        A(x - 11, y - 5, x + 11, y + 17, 45, 90)
    elif name == "source":
        L(x - 4, y - 6, x - 10, y, x - 4, y + 6)
        L(x + 4, y - 6, x + 10, y, x + 4, y + 6)
        L(x + 2, y - 8, x - 2, y + 8)
    elif name == "lifecycle":
        A(x - 8, y - 8, x + 8, y + 8, 120, 290)
        L(x - 7.5, y - 7, x - 4, y - 3.5, x - 9, y - 2)
    elif name == "experiments":
        L(x - 3, y - 9, x - 3, y - 2, x - 9, y + 8, x + 9, y + 8, x + 3, y - 2, x + 3, y - 9)
        L(x - 5, y - 9, x + 5, y - 9)
        L(x - 6, y + 3, x + 6, y + 3)
    elif name == "tutorial":
        L(x, y - 6, x - 4, y - 8, x - 10, y - 8, x - 10, y + 7, x - 4, y + 7, x, y + 9)
        L(x, y - 6, x + 4, y - 8, x + 10, y - 8, x + 10, y + 7, x + 4, y + 7, x, y + 9)
        L(x, y - 6, x, y + 9)
    elif name == "compare":
        L(x - 9, y - 4, x + 9, y - 4)
        L(x + 5, y - 8, x + 9, y - 4, x + 5, y)
        L(x + 9, y + 4, x - 9, y + 4)
        L(x - 5, y, x - 9, y + 4, x - 5, y + 8)
    else:
        O(x - 8, y - 8, x + 8, y + 8)
    return out


class Dock(FastCanvas):
    """Bottom navigation: one icon per workspace, a highlight for the current page and dots for open windows."""

    ITEM = 66
    GAP = 22  # space taken by a "|" separator item

    def __init__(self, parent: tk.Misc, theme: Theme, items: Sequence[tuple[str, str, str]],
                 on_select: Callable[[str], None], is_open: Callable[[str], bool], current: str = "overview",
                 surface: str = "bg", on_hover: Optional[Callable[[Optional[str]], None]] = None) -> None:
        self.items = list(items)  # (key, label, icon); key "|" is a separator
        self.theme = theme
        self._available = 0
        self.compact = False
        self._centres = self._layout()
        super().__init__(parent, width=int(self._width), height=self._height, highlightthickness=0, bd=0,
                         bg=theme.c(surface))
        self.theme, self.surface = theme, surface
        self.on_select, self.is_open, self.current, self.on_hover = on_select, is_open, current, on_hover
        self._parts: dict[str, dict] = {}
        self._hover: Optional[str] = None
        self.draw()
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Button-1>", self._click)
        follow_text_size(self, theme, self._resize)

    def _resize(self) -> None:
        self._centres = self._layout()
        self.configure(width=int(self._width), height=self._height)
        self.draw()

    def fit(self, available: int) -> None:
        """Called with the width the dock may use; drops to icons only (names stay in the tooltips) if needed."""
        if available > 50 and abs(available - self._available) > 2:
            self._available = available
            before = (self.compact, self._width)
            self._centres = self._layout()
            if (self.compact, self._width) != before:
                self.configure(width=int(self._width), height=self._height)
                self.draw()

    def _layout(self) -> dict[str, float]:
        """Item width follows the widest label, so larger text never makes labels collide."""
        font, px = self.theme.font("caption_bold"), self.theme.px
        self.GAP = px(22)
        self.ITEM = max(px(66), max(font.measure(label) for key, label, _ in self.items if key != "|") + 16)
        self._height = px(50) + font.metrics("linespace")
        separators = sum(1 for key, _l, _i in self.items if key == "|")
        count = len(self.items) - separators
        full = 24 + count * self.ITEM + separators * self.GAP
        self.compact = bool(self._available) and full > self._available
        if self.compact:
            self.ITEM = max(px(34), min(px(52), (self._available - 24 - separators * self.GAP) / count))
            self._height = px(54)
        centres: dict[str, float] = {}
        x = 12.0
        for key, _label, _icon in self.items:
            if key == "|":
                x += self.GAP
                continue
            centres[key] = x + self.ITEM / 2
            x += self.ITEM
        self._width = x + 12
        return centres

    def draw(self) -> None:
        p, theme = self.theme.p, self.theme
        bg = theme.c(self.surface)
        w, h = self._width, self._height
        self.delete("all")
        px, s = theme.px, theme.ui_scale
        rounded_rect(self, 2, 4, w - 2, h - 2, px(20), fill=blend(p.elevated, bg, 0.75 if theme.dark else 1.0),
                     outline=p.border)
        self._parts = {}
        x = 12.0
        icon_y = h / 2 if self.compact else px(27)
        for key, label, icon in self.items:
            if key == "|":
                self.create_line(x + self.GAP / 2, px(20), x + self.GAP / 2, h - px(18), fill=p.border_strong)
                x += self.GAP
                continue
            cx = self._centres[key]
            x += self.ITEM
            icon_items = _icon(self, icon, cx, icon_y)
            if s != 1.0:
                for item, _attr in icon_items:  # icons are drawn on a 1× grid; grow them with the display
                    self.scale(item, cx, icon_y, s, s)
                    self.itemconfigure(item, width=1.7 * s)
            parts = {
                "hover": rounded_rect(self, cx - self.ITEM / 2 + 3, px(9), cx + self.ITEM / 2 - 3, h - px(7), px(12),
                                      fill="", outline=""),
                "icon": icon_items,
                "label": self.create_text(cx, px(44) + theme.font("caption").metrics("linespace") / 2,
                                          text="" if self.compact else label, fill=p.text2, font=theme.font("caption")),
                "bar": self.create_line(cx - px(16), h - px(5), cx + px(16), h - px(5), fill="", width=px(3),
                                        capstyle="round"),
                "dot": self.create_oval(cx - px(2), h - px(8), cx + px(2), h - px(4), fill="", outline=""),
            }
            for item, _attr in icon_items:
                self.tag_raise(item)
            self._parts[key] = parts
        self.refresh()

    def _paint(self, key: str) -> None:
        p, theme = self.theme.p, self.theme
        parts = self._parts[key]
        current, hovered = key == self.current, key == self._hover
        color = p.text if (current or hovered) else p.text2
        icon_color = p.blue if current else color
        for item, attr in parts["icon"]:
            self.itemconfigure(item, **{attr: icon_color})
        self.itemconfigure(parts["label"], fill=color, font=theme.font("caption_bold" if current else "caption"))
        self.itemconfigure(parts["hover"], fill=theme.c("hover") if hovered and not current else "")
        self.itemconfigure(parts["bar"], fill=p.text if current else "")
        open_now = not current and self.is_open(key)
        self.itemconfigure(parts["dot"], fill=p.text2 if open_now else "")

    def refresh(self) -> None:
        for key in self._parts:
            self._paint(key)

    def _key_at(self, x: float) -> Optional[str]:
        for key, cx in self._centres.items():
            if abs(x - cx) <= self.ITEM / 2:
                return key
        return None

    @property
    def hovered(self) -> Optional[str]:
        return self._hover

    def _set_hover(self, key: Optional[str]) -> None:
        if key != self._hover:
            old, self._hover = self._hover, key
            for k in (old, key):
                if k in self._parts:
                    self._paint(k)
            self.configure(cursor="hand2" if key else "")
            if self.on_hover:
                self.on_hover(key)

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._key_at(event.x))

    def _click(self, event: tk.Event) -> None:
        key = self._key_at(event.x)
        if key:
            self.on_select(key)


__all__ = ["TopBar", "OrbitView", "MetricBar", "StatusList", "Dock", "rounded_rect", "fit_text", "follow_text_size"]
