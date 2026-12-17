"""Animated cut-away scene of the reference 3U CubeSat (Hardware workspace).

Everything moving in this scene is driven by the simulation:

* power particles flow along the harness at a speed proportional to the
  live wattage (solar → EPS, battery ↔ EPS, EPS → loads),
* data packets travel the stack bus when the firmware samples sensors, when a
  telemetry frame is transmitted, and when a command arrives,
* the antenna radiates when a frame leaves and receives when one arrives,
* solar cells shimmer only in sunlight, the Sun fades out in eclipse,
* the battery level, payload lens, LEDs and structure tint follow the truth.

The geometry is drawn in a virtual 700 × 660 space and scaled to the canvas.
Fonts are pixel-sized with the same scale factor, so labels never overlap
their boards at any window size.
"""

from __future__ import annotations

import math
import random
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Optional

from hardware.component_catalog import COMPONENTS
from hardware.satellite import OBC_LOAD, PAYLOAD_LOAD, RADIO_LOAD
from simulation.simulation_clock import format_duration
from ui.fast_canvas import FastCanvas
from ui.theme import blend

if TYPE_CHECKING:
    from ui.hardware_window import HardwareWindow

VW, VH = 700, 660
SPACE = {"dark": "#070A20", "light": "#0E1433"}
INK, INK2, INK3 = "#E8EEF6", "#A3B1C2", "#5F6E82"
MIN_PX = {"label": 8, "value": 9, "status": 9, "small": 8, "tiny": 7, "tiny_bold": 7}
SHORT = {"UHF TRANSCEIVER": "UHF", "ONBOARD COMPUTER": "OBC", "EPS BOARD": "EPS", "PAYLOAD IMAGER": "PAYLOAD",
         "MCU · watchdog · drivers": "MCU"}
FONT_SPECS = {"label": (10, "bold"), "tiny": (8.5, "normal"), "tiny_bold": (8.5, "bold"), "value": (12.5, "bold"),
              "status": (13, "bold"), "small": (10, "normal")}


class Path:
    """A polyline with arc-length parametrisation."""

    def __init__(self, points: list[tuple[float, float]]) -> None:
        self.points = points
        self.lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
        self.total = sum(self.lengths) or 1.0

    def at(self, fraction: float) -> tuple[float, float]:
        d = max(0.0, min(1.0, fraction)) * self.total
        for (a, b), length in zip(zip(self.points, self.points[1:]), self.lengths):
            if d <= length and length > 0:
                f = d / length
                return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
            d -= length
        return self.points[-1]


@dataclass
class Stream:
    """Continuous particle flow (electrical power)."""

    path: Path
    color: str
    count: int
    items: list[tuple[int, int]] = field(default_factory=list)
    phase: float = 0.0
    visible: bool = False


@dataclass
class Packet:
    """One data packet travelling along a path."""

    path: Path
    color: str
    duration: float
    halo: int
    core: int
    t: float = 0.0
    then: Optional[Callable[[], None]] = None


@dataclass
class Wave:
    """Expanding (outbound) or contracting (inbound) radio wave arc."""

    x: float
    y: float
    start: float
    color: str
    inbound: bool
    item: int
    delay: float
    t: float = 0.0


class SatelliteScene(FastCanvas):
    """Interactive, animated cut-away of the reference 3U CubeSat."""

    def __init__(self, parent: tk.Misc, window: "HardwareWindow", height: int = 470) -> None:
        self.theme = window.theme
        super().__init__(parent, highlightthickness=0, bd=0, height=self.theme.px(height), bg=self._space())
        self.window = window
        self.selected = "battery"
        self.hover: Optional[str] = None
        self.fonts = {name: tkfont.Font(family=self.theme.ui_family, size=-round(size * self.theme.font_factor),
                                        weight=weight)
                      for name, (size, weight) in FONT_SPECS.items()}
        self.k, self.ox, self.oy = 1.0, 0.0, 0.0
        self.streams: dict[str, Stream] = {}
        self.paths: dict[str, Path] = {}
        self.packets: list[Packet] = []
        self.waves: list[Wave] = []
        self.cells: list[tuple[int, int, int]] = []
        self.stars: list[tuple[int, float, float]] = []
        self.sun_parts: list[tuple[int, str, str, float]] = []
        self.rays: list[int] = []
        self.beams: list[int] = []
        self.labels: dict[str, int] = {}
        self.items: dict[str, int] = {}
        self.clock = 0.0
        self._frame = 0
        self._sun_level: Optional[float] = None
        self._flash = 0.0
        self._tx = 0.0
        self._seen: dict[str, Optional[float]] = {"sample": None, "tm": None, "ul": None, "images": None}
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Button-1>", self._click)

    def _space(self) -> str:
        return SPACE["dark" if self.theme.dark else "light"]

    # --------------------------------------------------------------- helpers
    def _v(self, *extra: str) -> tuple[str, ...]:
        return ("v",) + extra

    def _region(self, item: int, key: Optional[str]) -> int:
        if key:
            self.addtag_withtag(f"region_{key}", item)
            self.addtag_withtag("region", item)
        return item

    def R(self, x0, y0, x1, y1, key=None, width=1.0, tags=(), **kw) -> int:
        return self._region(self.create_rectangle(x0, y0, x1, y1, width=max(1, width * self.k), tags=self._v(*tags),
                                                  **kw), key)

    def O(self, x0, y0, x1, y1, key=None, width=1.0, tags=(), **kw) -> int:
        return self._region(self.create_oval(x0, y0, x1, y1, width=max(1, width * self.k), tags=self._v(*tags), **kw),
                            key)

    def L(self, *coords, key=None, width=1.0, tags=(), **kw) -> int:
        return self._region(self.create_line(*coords, width=max(1, width * self.k), tags=self._v(*tags), **kw), key)

    def T(self, x, y, text="", font="label", key=None, tags=(), **kw) -> int:
        return self._region(self.create_text(x, y, text=text, font=self.fonts[font], tags=self._v(*tags), **kw), key)

    def X(self, x: float) -> float:
        return self.ox + x * self.k

    def Y(self, y: float) -> float:
        return self.oy + y * self.k

    def fit(self, text: str, width_virtual: float, font: str = "label") -> str:
        """Use the short form of a label when the long one would not fit at the current scale."""
        if self.fonts[font].measure(text) <= width_virtual * self.k:
            return text
        return SHORT.get(text, text)

    def bright(self, color: str, amount: float = 0.55) -> str:
        return blend(color, INK, 1 - amount)

    # ------------------------------------------------------------------ draw
    def draw(self) -> None:
        p = self.theme.p
        self.delete("all")
        for collection in (self.streams, self.paths, self.labels, self.items):
            collection.clear()
        for collection in (self.packets, self.waves, self.cells, self.stars, self.sun_parts, self.rays, self.beams):
            collection.clear()
        space = self.space = self._space()
        self.configure(bg=space)
        w, h = max(self.winfo_width(), 320), max(self.winfo_height(), 280)
        k = self.k = min(w / VW, h / VH)
        self.ox, self.oy = (w - VW * k) / 2, (h - VH * k) / 2
        for name, (size, weight) in FONT_SPECS.items():
            pixels = max(MIN_PX.get(name, 7), size * k)
            self.fonts[name].configure(size=-max(5, round(pixels * self.theme.font_factor)))  # Tk 9 macOS: see theme
        rng = random.Random(11)
        for _ in range(int(w * h / 6500)):
            x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.choice((0.5, 0.7, 0.9, 1.3))
            base = rng.uniform(0.18, 0.75)
            item = self.create_oval(x - r, y - r, x + r, y + r, fill=blend(INK, space, base), outline="", tags=("star",))
            self.stars.append((item, base, rng.uniform(0, 6.283)))
        self._draw_earth(space)
        self._draw_sun(space)
        self._draw_wings(space)
        self._draw_structure(space)
        self._draw_boards(space)
        self._draw_harness(space)
        self._draw_labels(space)
        self.scale("v", 0, 0, k, k)
        self.move("v", self.ox, self.oy)
        if k < 0.55:  # very small window: keep only the essential labels
            self.itemconfigure("detail", state="hidden")
        for stream in self.streams.values():
            for _ in range(stream.count):
                halo = self.create_oval(0, 0, 0, 0, fill=blend(stream.color, space, 0.30), outline="", state="hidden")
                core = self.create_oval(0, 0, 0, 0, fill=self.bright(stream.color, 0.45), outline="", state="hidden")
                stream.items.append((halo, core))
        self._sun_level = None
        self.highlight(self.selected)
        self.update_values()

    def _draw_earth(self, space: str) -> None:
        cx, cy, r = 830, 880, 310
        for dr, amount in ((26, 0.05), (14, 0.10), (6, 0.18)):
            self.O(cx - r - dr, cy - r - dr, cx + r + dr, cy + r + dr, fill=blend(self.theme.p.twin, space, amount),
                   outline="")
        self.O(cx - r, cy - r, cx + r, cy + r, fill=blend("#1D4E89", space, 0.55), outline=blend("#7FD1E8", space, 0.6),
               width=1.5)
        for ox, oy, rx, ry in ((-150, -250, 70, 26), (-60, -285, 48, 14)):
            self.O(cx + ox - rx, cy + oy - ry, cx + ox + rx, cy + oy + ry, fill=blend("#3C8D5A", space, 0.35), outline="")

    def _draw_sun(self, space: str) -> None:
        cx, cy = 58, 64
        sun = "#FFC24B"
        for r, amount in ((56, 0.05), (42, 0.10), (30, 0.20), (21, 0.40)):
            item = self.O(cx - r, cy - r, cx + r, cy + r, fill=blend(sun, space, amount), outline="", tags=("sun",))
            self.sun_parts.append((item, "fill", sun, amount))
        core = self.O(cx - 14, cy - 14, cx + 14, cy + 14, fill="#FFF1CF", outline="", tags=("sun",))
        self.sun_parts.append((core, "fill", "#FFF1CF", 1.0))
        for _ in range(12):
            item = self.L(0, 0, 0, 0, fill=blend(sun, space, 0.6), width=2, capstyle="round", tags=("sun",))
            self.rays.append(item)
            self.sun_parts.append((item, "fill", sun, 0.6))
        for (x0, y0), (x1, y1) in (((92, 96), (120, 166)), ((104, 84), (196, 166)), ((80, 104), (62, 166))):
            item = self.L(x0, y0, x1, y1, fill=blend(sun, space, 0.45), width=1.5, dash=(3, 7), tags=("sun",))
            self.beams.append(item)
            self.sun_parts.append((item, "fill", sun, 0.45))

    def _draw_wings(self, space: str) -> None:
        p = self.theme.p
        for side, x0 in (("L", 40), ("R", 474)):
            x1, y0, y1 = x0 + 186, 170, 470
            self.R(x0 - 3, y0 - 3, x1 + 3, y1 + 3, key="solar", fill=blend(INK3, space, 0.45),
                   outline=blend(p.blue, space, 0.55))
            cw, ch = (186 - 5 * 4) / 4, (300 - 9 * 4) / 8
            for c in range(4):
                for r in range(8):
                    cx0, cy0 = x0 + 4 + c * (cw + 4), y0 + 4 + r * (ch + 4)
                    item = self.R(cx0, cy0, cx0 + cw, cy0 + ch, key="solar", fill=blend(p.blue, space, 0.3), outline="")
                    self.cells.append((item, c + (0 if side == "L" else 5), r))
            hinge = (x1, 300, 250, 300) if side == "L" else (474, 300, 450, 300)
            self.L(*hinge, fill=blend(INK3, space, 0.9), width=3)
        self.R(118, 160, 148, 168, key="attitude", fill=p.twin, outline="")
        self.T(133, 151, "sun sensor", "tiny", fill=INK3, tags=("detail",))

    def _draw_structure(self, space: str) -> None:
        p = self.theme.p
        self.items["struct"] = self.R(250, 104, 450, 566, key="structure", fill=blend(INK3, space, 0.12),
                                      outline=blend(INK3, space, 0.9), width=1.2)
        self.R(426, 112, 448, 558, key="pcb", fill=blend(p.success, space, 0.10), outline="")
        for x in (250, 450):
            self.L(x, 98, x, 572, key="structure", fill=blend(INK2, space, 0.55), width=5, capstyle="round")
        for y in (258, 412):
            self.L(250, y, 450, y, fill=blend(INK3, space, 0.8), dash=(3, 4))
        for name, y in (("U3", 104), ("U2", 258), ("U1", 412)):
            self.T(263, y + 13, name, "tiny_bold", fill=INK3)
        self.R(300, 92, 400, 106, key="antenna", fill=blend(p.violet, space, 0.2), outline=blend(p.violet, space, 0.7))
        for (x0, y0), (x1, y1) in (((262, 104), (208, 58)), ((438, 104), (492, 58))):
            self.L(x0, y0, x1, y1, key="antenna", fill=INK2, width=2, capstyle="round")
            self.O(x1 - 3, y1 - 3, x1 + 3, y1 + 3, key="antenna", fill=INK2, outline="")

    def _board(self, key: str, x0, y0, x1, y1, label: str, color: str, anchor: str = "center", lx=None, ly=None) -> None:
        self.R(x0, y0, x1, y1, key=key, fill=blend(color, self.space, 0.16), outline=blend(color, self.space, 0.8),
               width=1.2)
        if label:
            label = self.fit(label, (x1 - x0) - 14)
            x = lx if lx is not None else ((x0 + x1) / 2 if anchor == "center" else x0 + 10)
            y = ly if ly is not None else (y0 + y1) / 2
            self.T(x, y, label, "label", key=key, fill=self.bright(color, 0.5), anchor=anchor)

    def _draw_boards(self, space: str) -> None:
        p = self.theme.p
        # U3 — payload imager
        self._board("payload", 276, 116, 424, 246, "", p.violet)
        self.O(316, 132, 384, 200, key="payload", fill="#05070B", outline=blend(p.violet, space, 0.9), width=2)
        self.items["lens_ring"] = self.O(326, 142, 374, 190, key="payload", fill="", outline=blend(p.violet, space, 0.4),
                                         width=2)
        self.items["lens_core"] = self.O(337, 153, 363, 179, key="payload", fill=blend(p.violet, space, 0.15),
                                         outline="")
        self.O(339, 157, 346, 164, key="payload", fill=blend(INK, space, 0.55), outline="")
        self.T(350, 215, self.fit("PAYLOAD IMAGER", 134), "label", key="payload", fill=self.bright(p.violet, 0.5))
        # U2 — radio, onboard computer, ADCS, attitude sensors
        self._board("transceiver", 276, 268, 424, 300, "UHF TRANSCEIVER", p.violet, lx=344)
        self.items["tx_led"] = self.O(409, 281, 415, 287, key="transceiver", fill=blend(p.blue, space, 0.25), outline="")
        self._board("obc", 276, 310, 424, 354, "ONBOARD COMPUTER", p.blue, ly=324)
        self.T(350, 341, self.fit("MCU · watchdog · drivers", 120, "tiny"), "tiny", key="obc", fill=INK2, tags=("detail",))
        self.items["obc_led"] = self.O(409, 317, 415, 323, key="obc", fill=blend(p.success, space, 0.3), outline="")
        self._board("adcs", 276, 364, 370, 402, "ADCS", p.text2, anchor="w")
        for cx in (334, 348, 362):
            self.O(cx - 5, 378, cx + 5, 388, key="adcs", outline=blend(p.amber, space, 0.8), width=1.5)
        self._board("attitude", 376, 364, 424, 402, "ATT", p.twin)
        # U1 — EPS, sensors, battery
        self._board("eps", 276, 422, 424, 458, "EPS BOARD", p.amber, anchor="w")
        self.R(372, 429, 390, 451, key="current_sensor", fill=blend(p.blue, space, 0.55), outline="")
        self.T(381, 440, "I", "tiny_bold", key="current_sensor", fill=INK, tags=("detail",))
        self.R(396, 429, 414, 451, key="voltage_sensor", fill=blend(p.blue, space, 0.75), outline="")
        self.T(405, 440, "V", "tiny_bold", key="voltage_sensor", fill=INK, tags=("detail",))
        self.battery_cells = []
        for x0 in (288, 356):
            self.R(x0 + 18, 468, x0 + 38, 474, key="battery", fill=blend(p.success, space, 0.7), outline="")
            self.R(x0, 474, x0 + 56, 540, key="battery", fill=blend(p.success, space, 0.08),
                   outline=blend(p.success, space, 0.85), width=1.5)
            fill = self.R(x0 + 3, 477, x0 + 53, 537, key="battery", fill=blend(p.success, space, 0.4), outline="")
            wave = self.L(x0 + 5, 500, x0 + 51, 500, fill=blend(INK, space, 0.4), width=1.5)
            self.battery_cells.append((x0, fill, wave))
        self.T(350, 553, "2S Li-ion · 30 Wh", "tiny_bold", key="battery", fill=self.bright(p.success, 0.45))
        for cx, cy in ((286, 344), (418, 507)):
            self.O(cx - 4, cy - 4, cx + 4, cy + 4, key="temp_sensors", fill=p.error, outline=blend(INK, space, 0.3))

    def _stream(self, name: str, points: list[tuple[float, float]], color: str) -> None:
        path = Path(points)
        flat = [c for xy in points for c in xy]
        self.L(*flat, fill=blend(color, self.space, 0.28), width=2, capstyle="round", joinstyle="round")
        self.streams[name] = Stream(path, color, max(2, int(path.total / 34)))

    def _data_path(self, name: str, points: list[tuple[float, float]], color: str, base: bool = True) -> None:
        self.paths[name] = Path(points)
        if base:
            flat = [c for xy in points for c in xy]
            self.L(*flat, fill=blend(color, self.space, 0.3), width=1.6, joinstyle="round")

    def _draw_harness(self, space: str) -> None:
        p = self.theme.p
        amber, blue, violet = p.amber, p.blue, p.violet
        self._stream("solar_L", [(226, 320), (238, 320), (238, 448), (276, 448)], amber)
        self._stream("solar_R", [(474, 320), (462, 320), (462, 453), (424, 453)], amber)
        self._stream("battery", [(350, 458), (350, 506)], amber)
        self._stream("obc_power", [(424, 430), (433, 430), (433, 344), (424, 344)], amber)
        self._stream("radio_power", [(424, 430), (433, 430), (433, 292), (424, 292)], amber)
        self._stream("payload_power", [(424, 430), (433, 430), (433, 236), (424, 236)], amber)
        self._data_path("i2c", [(424, 442), (443, 442), (443, 328), (424, 328)], blue)
        self._data_path("tm", [(424, 328), (443, 328), (443, 278), (424, 278)], blue)
        self._data_path("ant", [(424, 278), (443, 278), (443, 99), (400, 99)], blue)
        self._data_path("spi", [(424, 206), (443, 206), (443, 328), (424, 328)], blue)
        self._data_path("ul", [(400, 99), (443, 99), (443, 278), (424, 278)], violet, base=False)
        self._data_path("cmd", [(424, 278), (443, 278), (443, 328), (424, 328)], violet, base=False)

    def _draw_labels(self, space: str) -> None:
        p = self.theme.p
        self.labels["solar_L"] = self.T(133, 492, "", "value", fill=self.bright(p.amber, 0.35))
        self.labels["solar_R"] = self.T(567, 492, "", "value", fill=self.bright(p.amber, 0.35))
        self.labels["battery"] = self.T(350, 591, "", "value", fill=INK)
        self.labels["battery_sub"] = self.T(350, 610, "", "small", fill=INK2, tags=("detail",))
        self.labels["payload"] = self.T(350, 232, "", "tiny", fill=INK2, tags=("detail",))
        self.labels["status"] = self.T(350, 24, "", "status", fill=INK)
        self.labels["status2"] = self.T(350, 45, "", "small", fill=INK2, tags=("detail",))
        x = 16.0
        for color, text in ((p.amber, "power"), (p.blue, "data"), (p.violet, "commands")):
            self.L(x, 646, x + 18, 646, fill=color, width=3, capstyle="round", tags=("detail",))
            self.T(x + 24, 646, text, "tiny", fill=INK2, anchor="w", tags=("detail",))
            x += 30 + self.fonts["tiny"].measure(text) / self.k + 14
        self.T(x, 646, "·  hover a part, click to inspect", "tiny", fill=INK3, anchor="w", tags=("detail",))

    # ------------------------------------------------------------ interaction
    def _region_at(self, x: float, y: float) -> Optional[str]:
        for item in reversed(self.find_overlapping(x - 1, y - 1, x + 1, y + 1)):
            for tag in self.gettags(item):
                if tag.startswith("region_"):
                    return tag[7:]
        return None

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._region_at(event.x, event.y))

    def _click(self, event: tk.Event) -> None:
        key = self._region_at(event.x, event.y)
        if key:
            self.window.inspect(key)

    def _set_hover(self, key: Optional[str]) -> None:
        if key == self.hover:
            return
        self.hover = key
        self.delete("hover")
        self.configure(cursor="hand2" if key else "")
        if not key:
            return
        box = self.bbox(f"region_{key}")
        if not box:
            return
        x0, y0, x1, y1 = box
        p = self.theme.p
        if key != self.selected:
            self.create_rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3, outline=blend(INK, self.space, 0.35), width=1,
                                  tags=("hover",))
        info = COMPONENTS.get(key)
        text = (info.name if info else key) + "  ›"
        font = self.fonts["tiny_bold"]
        tw, th = font.measure(text) + 16, font.metrics("linespace") + 8
        cx = min(max((x0 + x1) / 2, tw / 2 + 4), self.winfo_width() - tw / 2 - 4)
        ty = y0 - th - 6 if y0 - th - 6 > 2 else y1 + 6
        self.create_rectangle(cx - tw / 2, ty, cx + tw / 2, ty + th, fill=blend(p.blue, self.space, 0.22),
                              outline=blend(p.blue, self.space, 0.7), tags=("hover",))
        self.create_text(cx, ty + th / 2, text=text, fill=INK, font=font, tags=("hover",))

    def highlight(self, key: str) -> None:
        self.selected = key
        self.delete("selection")
        box = self.bbox(f"region_{key}")
        if not box:
            return
        x0, y0, x1, y1 = box
        twin = self.theme.p.twin
        self.create_rectangle(x0 - 6, y0 - 6, x1 + 6, y1 + 6, outline=blend(twin, self.space, 0.25), width=4,
                              tags=("selection",))
        self.items["selection"] = self.create_rectangle(x0 - 5, y0 - 5, x1 + 5, y1 + 5, outline=twin, width=1.6,
                                                        dash=(6, 4), tags=("selection",))
        self.tag_lower("selection", "region")
        hover = self.hover
        self.hover = None
        self._set_hover(hover)

    # ------------------------------------------------------------- live values
    def update_values(self) -> None:
        if not self.labels:
            return
        p = self.theme.p
        engine = self.window.engine
        snap = engine.truth_history[-1]
        env = engine.environment_state
        half = snap.solar_power_w / 2
        self.itemconfigure(self.labels["solar_L"], text=f"{half:.2f} W")
        self.itemconfigure(self.labels["solar_R"], text=f"{half:.2f} W")
        bp = snap.battery_power_w
        direction = "charging" if bp > 0.01 else ("discharging" if bp < -0.01 else "idle")
        self.itemconfigure(self.labels["battery"], text=f"{snap.battery_soc_percent:.1f} %  ·  {snap.battery_voltage_v:.2f} V")
        self.itemconfigure(self.labels["battery_sub"],
                           text=f"{direction} {bp:+.2f} W  ·  load {snap.consumed_power_w:.2f} W")
        self.itemconfigure(self.labels["payload"], text=f"{snap.payload_state} · {snap.payload_power_w:.1f} W"
                           + (f" · {snap.images_captured} images" if snap.images_captured else ""))
        transition = "" if env.time_to_transition_s == float("inf") else (
            f"{'eclipse' if snap.in_sunlight else 'sunrise'} in {format_duration(env.time_to_transition_s)}  ·  ")
        if snap.in_sunlight:
            self.itemconfigure(self.labels["status"], text=f"☀  SUNLIGHT  ·  {snap.irradiance_w_m2:.0f} W/m²",
                               fill=self.bright(p.amber, 0.3))
        else:
            self.itemconfigure(self.labels["status"], text="◐  ECLIPSE  ·  Earth blocks the Sun",
                               fill=self.bright(p.twin, 0.3))
        self.itemconfigure(self.labels["status2"], text=f"{transition}structure {snap.temperature_c:.1f} °C")
        f = max(0.0, min(1.0, (snap.temperature_c + 20) / 70))
        tint = blend(p.error, p.blue, f)
        self.itemconfigure(self.items["struct"], fill=blend(tint, self.space, 0.13))
        soc = snap.battery_soc_percent
        color = p.success if soc >= 60 else (p.amber if soc >= 30 else p.error)
        for x0, fill, _wave in self.battery_cells:
            top = 537 - 60 * max(0.0, min(1.0, soc / 100))
            self.coords(fill, self.X(x0 + 3), self.Y(top), self.X(x0 + 53), self.Y(537))
            self.itemconfigure(fill, fill=blend(color, self.space, 0.42))

    # --------------------------------------------------------------- animation
    def _spawn(self, path: str, color: str, then: Optional[Callable[[], None]] = None, chained: bool = False) -> None:
        if path not in self.paths:
            return
        if not chained:
            # At high simulation speed events arrive faster than packets can travel: keep it readable
            # by not starting a new packet while the previous one on the same path is still near its start.
            route = self.paths[path]
            if len(self.packets) > 12 or any(pk.path is route and pk.t < 0.4 for pk in self.packets):
                return
        r1, r2 = 5.5 * self.k, 2.6 * self.k
        halo = self.create_oval(0, 0, 0, 0, fill=blend(color, self.space, 0.35), outline="")
        core = self.create_oval(0, 0, 0, 0, fill=self.bright(color, 0.35), outline="")
        duration = 1.6 if self.window.app.slow_motion else 0.6
        packet = Packet(self.paths[path], color, duration, halo, core, then=then)
        packet.r1, packet.r2 = r1, r2  # type: ignore[attr-defined]
        self.packets.append(packet)
        self._place_packet(packet)

    def _place_packet(self, packet: Packet) -> None:
        x, y = packet.path.at(packet.t)
        X, Y = self.X(x), self.Y(y)
        r1, r2 = packet.r1, packet.r2  # type: ignore[attr-defined]
        self.coords(packet.halo, X - r1, Y - r1, X + r1, Y + r1)
        self.coords(packet.core, X - r2, Y - r2, X + r2, Y + r2)

    def _waves(self, color: str, inbound: bool) -> None:
        if len(self.waves) > 12:
            return
        for (x, y), start in (((208, 58), 100.0), ((492, 58), 20.0)):
            for i in range(3):
                item = self.create_arc(0, 0, 0, 0, start=start, extent=60, style="arc", outline=color,
                                       width=max(1, 2 * self.k), state="hidden")
                self.waves.append(Wave(x, y, start, color, inbound, item, delay=i * 0.16))

    def _ui_link_up(self) -> bool:
        return self.window.engine.downlink.faults.connected

    def _detect_events(self) -> None:
        engine = self.window.engine
        p = self.theme.p
        fw = engine.firmware
        sample = max((m.sampled_at for m in fw.measurements.values()), default=None)
        snap = engine.truth_history[-1]
        counters = {"sample": sample, "tm": float(engine.downlink.stats.sent),
                    "ul": float(engine.uplink.stats.delivered), "images": float(snap.images_captured)}
        seen = self._seen
        for key, value in counters.items():
            previous = seen[key]
            seen[key] = value
            if previous is None or value is None or value == previous:
                continue
            if value < previous:  # simulation reset
                continue
            if key == "sample":
                self._spawn("i2c", p.blue)
                if snap.payload_powered:
                    self._spawn("spi", p.blue)
            elif key == "tm":
                self._tx = 1.0
                link_up = self._ui_link_up()
                self._spawn("tm", p.blue, then=lambda up=link_up: self._spawn(
                    "ant", p.blue, then=lambda: self._waves(p.blue if up else p.error, False), chained=True))
            elif key == "ul":
                self._waves(p.violet, True)
                self._spawn("ul", p.violet, then=lambda: self._spawn("cmd", p.violet, chained=True))
            elif key == "images":
                self._flash = 1.0

    def animate(self, dt: float) -> None:
        if not self.streams:
            return
        p = self.theme.p
        engine = self.window.engine
        snap = engine.truth_history[-1]
        running = engine.running
        slow = self.window.app.slow_motion
        self.clock += dt
        self._frame += 1
        space = self.space
        # Sun cross-fade and rotating rays
        target = 1.0 if snap.in_sunlight else 0.0
        if self._sun_level is None:
            self._sun_level = target
            self._paint_sun()
        elif abs(self._sun_level - target) > 1e-3:
            step = dt * 1.4
            self._sun_level += max(-step, min(step, target - self._sun_level))
            self._paint_sun()
        if self._sun_level > 0.02 and self._frame % 2 == 0:
            angle0 = self.clock * 0.22
            for i, ray in enumerate(self.rays):
                a = angle0 + i * math.pi / 6
                r0, r1 = 24 + 2 * math.sin(self.clock * 2 + i), 36 + 4 * math.sin(self.clock * 1.6 + i * 1.7)
                self.coords(ray, self.X(58 + r0 * math.cos(a)), self.Y(64 + r0 * math.sin(a)),
                            self.X(58 + r1 * math.cos(a)), self.Y(64 + r1 * math.sin(a)))
            for beam in self.beams:
                self.itemconfigure(beam, dashoffset=int(-self.clock * 24) % 10)
        # Stars twinkle
        if self._frame % 6 == 0 and self.stars:
            for item, base, phase in self.stars[self._frame % 5::5]:
                level = base * (0.65 + 0.35 * math.sin(self.clock * 1.7 + phase))
                self.itemconfigure(item, fill=blend(INK, space, level))
        # Solar cells shimmer in sunlight
        if self._frame % 3 == 1:
            base = blend(p.blue, space, 0.18 + 0.14 * self._sun_level)
            sheen = blend("#9FD3FF", base, 0.5)
            for item, c, r in self.cells:
                if self._sun_level > 0.02:
                    wave = max(0.0, math.sin(self.clock * 1.9 - (c + r) * 0.55)) ** 6
                    self.itemconfigure(item, fill=blend(sheen, base, 0.35 * wave * self._sun_level))
                else:
                    self.itemconfigure(item, fill=base)
        # Power streams
        loads = snap.loads_w
        rates = {
            "solar_L": snap.solar_power_w / 2 / 7.3, "solar_R": snap.solar_power_w / 2 / 7.3,
            "battery": abs(snap.battery_power_w) / 8,
            "obc_power": loads.get(OBC_LOAD, 0.0) / 1.2,
            "radio_power": loads.get(RADIO_LOAD, 0.0) / 1.2,
            "payload_power": loads.get(PAYLOAD_LOAD, 0.0) / 4,
        }
        reverse_battery = snap.battery_power_w < 0
        for name, stream in self.streams.items():
            rate = rates.get(name, 0.0)
            show = rate > 0.01
            if show != stream.visible:
                stream.visible = show
                for halo, core in stream.items:
                    self.itemconfigure(halo, state="normal" if show else "hidden")
                    self.itemconfigure(core, state="normal" if show else "hidden")
            if not show:
                continue
            speed = (46 * (0.45 + min(rate, 2.2))) / stream.path.total
            if running:
                stream.phase = (stream.phase + dt * speed * (0.45 if slow else 1.0)) % 1.0
            rh, rc = (3.2 + 1.6 * min(rate, 1.5)) * self.k, 1.9 * self.k
            for i, (halo, core) in enumerate(stream.items):
                frac = (stream.phase + i / stream.count) % 1.0
                if name == "battery" and reverse_battery:
                    frac = 1.0 - frac
                x, y = stream.path.at(frac)
                X, Y = self.X(x), self.Y(y)
                self.coords(halo, X - rh, Y - rh, X + rh, Y + rh)
                self.coords(core, X - rc, Y - rc, X + rc, Y + rc)
        # Event-driven packets
        self._detect_events()
        for packet in list(self.packets):
            packet.t += dt / packet.duration
            if packet.t >= 1.0:
                self.delete(packet.halo, packet.core)
                self.packets.remove(packet)
                if packet.then:
                    packet.then()
            else:
                self._place_packet(packet)
        # Radio waves
        for wave in list(self.waves):
            if wave.delay > 0:
                wave.delay -= dt
                continue
            wave.t += dt / (1.4 if slow else 0.8)
            if wave.t >= 1.0:
                self.delete(wave.item)
                self.waves.remove(wave)
                continue
            r = (54 - 44 * wave.t) if wave.inbound else (8 + 46 * wave.t)
            fade = (wave.t if wave.inbound else 1 - wave.t)
            self.coords(wave.item, self.X(wave.x - r), self.Y(wave.y - r), self.X(wave.x + r), self.Y(wave.y + r))
            self.itemconfigure(wave.item, state="normal", outline=blend(wave.color, space, 0.15 + 0.8 * fade))
        # LEDs, lens, battery level waves, selection
        self._tx = max(0.0, self._tx - dt * 3)
        self.itemconfigure(self.items["tx_led"], fill=blend(self.bright(p.blue, 0.3), blend(p.blue, space, 0.25), self._tx))
        fw = engine.firmware
        if fw.hung:
            led = p.error
        elif running and (self.clock % 1.0) < 0.14:
            led = self.bright(p.success, 0.3)
        else:
            led = blend(p.success, space, 0.35)
        self.itemconfigure(self.items["obc_led"], fill=led)
        self._flash = max(0.0, self._flash - dt * 2.5)
        state = snap.payload_state
        if state == "ACTIVE":
            glow = 0.55 + 0.25 * math.sin(self.clock * 3.2)
            core = blend("#FFFFFF", blend(p.violet, space, glow), self._flash)
            ring = blend(p.violet, space, 0.9)
        elif state == "WARMING_UP":
            core = blend(p.amber, space, 0.25)
            ring = blend(p.amber, space, 0.45 + 0.45 * math.sin(self.clock * 4) ** 2)
        else:
            core = blend("#FFFFFF", blend(p.violet, space, 0.12), self._flash)
            ring = blend(p.violet, space, 0.35)
        self.itemconfigure(self.items["lens_core"], fill=core)
        self.itemconfigure(self.items["lens_ring"], outline=ring)
        bp = snap.battery_power_w
        soc = max(0.0, min(1.0, snap.battery_soc_percent / 100))
        for x0, _fill, wave in self.battery_cells:
            if abs(bp) < 0.05 or not running:
                self.itemconfigure(wave, state="hidden")
                continue
            cycle = (self.clock * (0.35 + min(abs(bp), 12) / 14)) % 1.0
            frac = cycle if bp > 0 else 1 - cycle
            y = 537 - 60 * soc * frac
            self.coords(wave, self.X(x0 + 6), self.Y(y), self.X(x0 + 50), self.Y(y))
            self.itemconfigure(wave, state="normal", fill=blend(INK, space, 0.15 + 0.4 * math.sin(math.pi * frac)))
        sel = self.items.get("selection")
        if sel:
            self.itemconfigure(sel, dashoffset=int(self.clock * 18) % 10)

    def _paint_sun(self) -> None:
        level = self._sun_level or 0.0
        for item, attribute, color, amount in self.sun_parts:
            if level <= 0.02:
                self.itemconfigure(item, state="hidden")
            else:
                self.itemconfigure(item, state="normal", **{attribute: blend(color, self.space, amount * level)})
