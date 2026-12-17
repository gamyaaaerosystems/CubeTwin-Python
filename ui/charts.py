"""Engineering line charts drawn on a Tkinter Canvas.

Every chart has a title, labelled axes with units, a legend and a hover
read-out. Data always comes from the simulation; the chart only draws it.
Visual conventions used throughout the application:

* solid line      → measured or simulated values
* dashed line     → forecasts
* shaded band     → model uncertainty or eclipse periods
"""

from __future__ import annotations

import bisect
import math
import tkinter as tk
from dataclasses import dataclass, field
from typing import Optional, Sequence

from ui.fast_canvas import FastCanvas
from ui.theme import Theme, blend


@dataclass
class Series:
    """One plotted series. ``color`` is a theme token or a hex colour."""

    name: str
    xs: Sequence[float]
    ys: Sequence[Optional[float]]
    color: str = "blue"
    width: float = 2.0
    dash: Optional[tuple[int, ...]] = None
    markers: bool = False
    band: Optional[tuple[Sequence[float], Sequence[float]]] = None  # (low, high) aligned with xs
    unit: str = ""


@dataclass
class ChartData:
    series: list[Series] = field(default_factory=list)
    shades: list[tuple[float, float]] = field(default_factory=list)
    markers: list[tuple[float, str]] = field(default_factory=list)


def nice_ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Round tick positions covering [low, high]."""
    if high <= low:
        high = low + 1.0
    span = high - low
    raw = span / max(1, count)
    magnitude = 10 ** math.floor(math.log10(raw))
    for step in (1, 2, 2.5, 5, 10):
        if raw <= step * magnitude:
            step *= magnitude
            break
    start = math.ceil(low / step) * step
    ticks = []
    value = start
    while value <= high + step * 1e-6:
        ticks.append(round(value, 10))
        value += step
    return ticks


class LineChart(FastCanvas):
    """Multi-series line chart with axes, legend, shading and hover read-out."""

    def __init__(self, parent: tk.Misc, theme: Theme, title: str = "", y_label: str = "", x_label: str = "Simulation time (min)",
                 height: int = 220, min_y_span: float = 1.0, y_range: Optional[tuple[float, float]] = None,
                 x_scale: float = 1 / 60.0, empty_text: str = "Waiting for data…", surface: str = "panel") -> None:
        super().__init__(parent, height=theme.px(height), bg=theme.c(surface), highlightthickness=0, bd=0)
        self.theme = theme
        self.title, self.y_label, self.x_label = title, y_label, x_label
        self.min_y_span = min_y_span
        self.fixed_y = y_range
        self.x_scale = x_scale  # seconds → displayed unit (minutes by default)
        self.empty_text = empty_text
        self.data = ChartData()
        self._geometry: Optional[tuple] = None
        self.bind("<Configure>", lambda e: self.redraw())
        theme.on_text_scale(lambda: self.winfo_exists() and self.redraw())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda e: self.delete("hover"))

    def set(self, series: Sequence[Series], shades: Sequence[tuple[float, float]] = (),
            markers: Sequence[tuple[float, str]] = ()) -> None:
        self.data = ChartData(list(series), list(shades), list(markers))
        self.redraw()

    def _color(self, token: str) -> str:
        return token if token.startswith("#") else self.theme.c(token)

    def redraw(self) -> None:
        self.delete("all")
        p, theme = self.theme.p, self.theme
        width, height = max(self.winfo_width(), 200), max(self.winfo_height(), 120)
        # Margins come from the fonts, so labels never collide at any text size or display scale.
        tick_font, cap_font = theme.font("mono_small"), theme.font("caption")
        tick_ls, cap_ls = tick_font.metrics("linespace"), cap_font.metrics("linespace")
        head_ls = max(theme.font("small_bold").metrics("linespace"), cap_ls)
        head_y = 4 + head_ls / 2
        legend_w = sum(cap_font.measure(s.name) + 34 for s in self.data.series)
        title_w = theme.font("small_bold").measure(self.title) if self.title else 0
        self._legend_y = head_y if title_w + legend_w + 24 <= width else head_y + head_ls + 2  # own row if crowded
        right, top = 16, int(self._legend_y + head_ls / 2 + 10)
        y_label_w = cap_ls + 10 if self.y_label else 4
        left = int(y_label_w + tick_font.measure("-000.0") + 10)
        bottom = int(tick_ls + cap_ls + 14)
        plot_w, plot_h = width - left - right, height - top - bottom
        if self.title:
            self.create_text(6, head_y, text=self.title, anchor="w", fill=p.text, font=theme.font("small_bold"))
        xs_all = [x for s in self.data.series for x, y in zip(s.xs, s.ys) if y is not None]
        ys_all = [y for s in self.data.series for y in s.ys if y is not None]
        for s in self.data.series:
            if s.band:
                ys_all += [v for v in s.band[0] if v is not None] + [v for v in s.band[1] if v is not None]
        if not xs_all or not ys_all:
            self.create_rectangle(left, top, left + plot_w, top + plot_h, outline=p.border, dash=(2, 3))
            self.create_text(left + plot_w / 2, top + plot_h / 2, text=self.empty_text, fill=p.text3,
                             font=theme.font("small"))
            self._geometry = None
            return
        x0, x1 = min(xs_all), max(xs_all)
        if x1 - x0 < 1e-9:
            x1 = x0 + 60.0
        if self.fixed_y:
            y0, y1 = self.fixed_y
        else:
            y0, y1 = min(ys_all), max(ys_all)
            if y1 - y0 < self.min_y_span:
                mid = (y0 + y1) / 2
                y0, y1 = mid - self.min_y_span / 2, mid + self.min_y_span / 2
            pad = (y1 - y0) * 0.08
            y0, y1 = y0 - pad, y1 + pad

        def sx(x: float) -> float:
            return left + (x - x0) / (x1 - x0) * plot_w

        def sy(y: float) -> float:
            return top + plot_h - (y - y0) / (y1 - y0) * plot_h

        self._geometry = (left, top, plot_w, plot_h, x0, x1, y0, y1)
        for a, b in self.data.shades:
            a, b = max(a, x0), min(b, x1)
            if b > a:
                self.create_rectangle(sx(a), top, sx(b), top + plot_h, fill=p.shade, outline="")
        for tick in nice_ticks(y0, y1, 4):
            y = sy(tick)
            self.create_line(left, y, left + plot_w, y, fill=p.chart_grid)
            self.create_text(left - 8, y, text=f"{tick:g}", anchor="e", fill=p.text3, font=tick_font)
        x_ticks = nice_ticks(x0 * self.x_scale, x1 * self.x_scale, 6)
        widest = max((tick_font.measure(f"{t:g}") for t in x_ticks), default=0) + 10
        if len(x_ticks) > 1 and plot_w / (len(x_ticks) - 1) < widest:  # thin the labels when they would touch
            x_ticks = nice_ticks(x0 * self.x_scale, x1 * self.x_scale, max(2, int(plot_w / widest)))
        for tick in x_ticks:
            x = sx(tick / self.x_scale)
            if left - 1 <= x <= left + plot_w + 1:
                self.create_line(x, top + plot_h, x, top + plot_h + 4, fill=p.chart_axis)
                self.create_text(x, top + plot_h + 6, text=f"{tick:g}", fill=p.text3, font=tick_font, anchor="n")
        self.create_line(left, top + plot_h, left + plot_w, top + plot_h, fill=p.chart_axis)
        self.create_line(left, top, left, top + plot_h, fill=p.chart_axis)
        self.create_text(left + plot_w / 2, height - 3, text=self.x_label, fill=p.text3, font=cap_font, anchor="s")
        if self.y_label:
            self.create_text(4 + cap_ls / 2, top + plot_h / 2, text=self.y_label, fill=p.text3, font=cap_font,
                             angle=90)
        for marker_x, label in self.data.markers:
            if x0 <= marker_x <= x1:
                x = sx(marker_x)
                self.create_line(x, top, x, top + plot_h, fill=p.border_strong, dash=(3, 3))
                self.create_text(x + 4, top + 4 + cap_ls / 2, text=label, anchor="w", fill=p.text2, font=cap_font)
        max_points = max(50, int(plot_w))
        for s in self.data.series:
            color = self._color(s.color)
            if s.band:
                self._draw_band(s, sx, sy, blend(color, p.panel, 0.18))
            step = max(1, len(s.xs) // max_points)
            segment: list[float] = []
            for i in range(0, len(s.xs), step):
                y = s.ys[i] if i < len(s.ys) else None
                if y is None:
                    self._flush(segment, color, s)
                    segment = []
                    continue
                segment += [sx(s.xs[i]), sy(y)]
                if s.markers:
                    cx, cy = segment[-2], segment[-1]
                    self.create_oval(cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5, fill=color, outline="")
            self._flush(segment, color, s)
        self._legend(width, right)

    def _flush(self, segment: list[float], color: str, s: Series) -> None:
        if len(segment) >= 4 and not (s.markers and s.width == 0):
            self.create_line(*segment, fill=color, width=s.width, dash=s.dash or "", capstyle="round", joinstyle="round")

    def _draw_band(self, s: Series, sx, sy, fill: str) -> None:
        low, high = s.band
        upper, lower = [], []
        for x, lo, hi in zip(s.xs, low, high):
            if lo is None or hi is None:
                continue
            upper += [sx(x), sy(hi)]
            lower = [sx(x), sy(lo)] + lower
        if len(upper) >= 4:
            self.create_polygon(*upper, *lower, fill=fill, outline="")

    def _legend(self, width: int, right: int) -> None:
        theme, p = self.theme, self.theme.p
        x, y = width - right, getattr(self, "_legend_y", 14)
        for s in reversed(self.data.series):
            label = self.create_text(x, y, text=s.name, anchor="e", fill=p.text2, font=theme.font("caption"))
            bbox = self.bbox(label)
            x = bbox[0] - 6
            self.create_line(x - 16, y, x, y, fill=self._color(s.color), width=max(2, s.width), dash=s.dash or "")
            x -= 28

    def _hover(self, event: tk.Event) -> None:
        self.delete("hover")
        if not self._geometry:
            return
        left, top, plot_w, plot_h, x0, x1, y0, y1 = self._geometry
        if not (left <= event.x <= left + plot_w and top <= event.y <= top + plot_h):
            return
        p, theme = self.theme.p, self.theme
        x_value = x0 + (event.x - left) / plot_w * (x1 - x0)
        self.create_line(event.x, top, event.x, top + plot_h, fill=p.text3, dash=(2, 2), tags="hover")
        lines = [f"t = {x_value * self.x_scale:.2f}"]
        for s in self.data.series:
            if not s.xs:
                continue
            xs = list(s.xs)
            index = bisect.bisect_left(xs, x_value)
            if index > 0 and (index == len(xs) or abs(xs[index - 1] - x_value) < abs(xs[index] - x_value)):
                index -= 1
            if index >= len(s.ys) or s.ys[index] is None:
                continue
            lines.append(f"{s.name}: {s.ys[index]:.3f} {s.unit}".rstrip())
        text = "\n".join(lines)
        bx = event.x + 12 if event.x < left + plot_w * 0.6 else event.x - 12
        anchor = "nw" if bx > event.x else "ne"
        item = self.create_text(bx, top + 6, text=text, anchor=anchor, fill=p.text, font=theme.font("mono_small"),
                                tags="hover")
        x_a, y_a, x_b, y_b = self.bbox(item)
        rect = self.create_rectangle(x_a - 6, y_a - 4, x_b + 6, y_b + 4, fill=p.elevated, outline=p.border_strong,
                                     tags="hover")
        self.tag_raise(item, rect)


def shade_intervals(times: Sequence[float], flags: Sequence[bool]) -> list[tuple[float, float]]:
    """Turn a boolean series (True = shaded) into (start, end) intervals."""
    intervals = []
    start = None
    for t, flag in zip(times, flags):
        if flag and start is None:
            start = t
        elif not flag and start is not None:
            intervals.append((start, t))
            start = None
    if start is not None and times:
        intervals.append((start, times[-1]))
    return intervals
