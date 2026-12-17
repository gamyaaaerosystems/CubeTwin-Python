"""Main dashboard — the control room of the learning lab.

The first screen is an overview in the spirit of a vehicle display:

* a top bar with identity, page title and quick actions;
* a control strip: start, pause, step, reset, speed (incl. slow-motion
  learning) and the architecture switch;
* a system-status checklist (simulation, power, firmware, link, twin, ground,
  faults); every row opens the workspace that explains it;
* battery state of charge as four gauges — physical truth, firmware
  measurement, twin estimate and ground display — above the live data path,
  which animates real packets: measurements, telemetry frames, the Digital
  Twin in (or bypassed from) the path, commands and acknowledgements. Every dot
  corresponds to a real simulated event or frame;
* the orbit, drawn from the simulated orbit phase, with environment bars.

Below the fold: the four engineering-layer cards and the shared event
timeline. A dock at the bottom opens every workspace, the 2×2 Live View, all
four layers, or resets the layout.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, field
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Optional

from collections import deque

from config import (APP_SUBTITLE, DISCLAIMERS, EDITION, ORGANIZATION, PHILOSOPHY, SLOW_MOTION_THRESHOLD, SPEED_PRESETS,
                    STALE_FACTOR, TAGLINE, VERSION)
from simulation.engine import ArchitectureMode
from simulation.simulation_clock import format_sim_time
from ui.fast_canvas import FastCanvas
from ui.components import Card, FitScroll, Segmented, Tooltip, fmt
from ui.event_timeline import EventTimeline
from ui.overview import Dock, MetricBar, OrbitView, StatusList, TopBar
from ui.premium import RingGauge, Sparkline, make_hoverable
from ui.theme import blend

if TYPE_CHECKING:
    from ui.app import CubeTwinApp


# ---------------------------------------------------------------------------
# Layer cards
# ---------------------------------------------------------------------------
LAYERS = (
    ("hardware", "01", "Physical Hardware", "amber",
     "3U CubeSat structure, solar array, Li-ion battery, EPS, OBC, sensors, radio and payload — the simulated physics."),
    ("firmware", "02", "Embedded Firmware", "blue",
     "Drivers, registers and buses; sampling, validation, safety rules, telemetry encoding and command handling."),
    ("twin", "03", "Satellite Digital Twin", "twin",
     "Observed, estimated and predicted state. Synchronization, models, anomalies, forecasts and what-if analysis."),
    ("software", "04", "Application Software", "success",
     "Connect, detect, read, write, display, collect, analyse and control — the ground application and its data."),
)


class StatRow:
    """One "label ……… value" row of a layer card."""

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", label: str, row: int) -> None:
        theme = app.theme
        self.theme = theme
        ttk.Label(parent, text=label, style="Card.Small.TLabel").grid(row=row, column=0, sticky="w", pady=1)
        self.value = tk.Label(parent, text="—", bg=theme.c("panel"), fg=theme.c("text"), font=theme.font("small_bold"),
                              anchor="e")
        self.value.grid(row=row, column=1, sticky="e", pady=1)

    def set(self, text: str, token: str = "text") -> None:
        color = self.theme.c(token)
        if self.value.cget("text") != text or self.value.cget("fg") != color:
            self.value.configure(text=text, fg=color)


class LayerCard(Card):
    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", key: str, number: str, title: str, accent: str,
                 description: str, shortcut: str) -> None:
        super().__init__(parent, app.theme, title=title, overline=f"Layer {number}", accent=accent, padding=1.75)
        self.app, self.key = app, key
        ttk.Label(self.actions, text=shortcut, style="Card.Caption.TLabel").pack(side="right", padx=(4, 0), pady=(3, 0))
        ttk.Button(self.actions, text="Open  ›", style="Ghost.TButton",
                   command=lambda: app.open_workspace(key)).pack(side="right")
        self.description = ttk.Label(self.body, text=description, style="Card.Small.TLabel", wraplength=290,
                                     justify="left")
        self.description.pack(anchor="w", fill="x")
        stats = ttk.Frame(self.body, style="CardFlat.TFrame")
        stats.pack(fill="x", pady=(app.theme.pad(1.25), app.theme.pad(1)))
        stats.columnconfigure(1, weight=1)
        self.rows = [StatRow(stats, app, label, i) for i, label in enumerate(self.labels())]
        spark_head = ttk.Frame(self.body, style="CardFlat.TFrame")
        spark_head.pack(fill="x")
        ttk.Label(spark_head, text=self.spark_label(), style="Card.Caption.TLabel").pack(side="left")
        self.spark_value = ttk.Label(spark_head, text="", style="Card.Caption.TLabel")
        self.spark_value.pack(side="right")
        self.spark = Sparkline(self.body, app.theme, token=accent, height=34)
        self.spark.pack(fill="x", pady=(2, 0))
        self.body.bind("<Configure>", lambda e: self.description.configure(wraplength=max(160, e.width - 4)), add="+")
        make_hoverable(self, app.theme, accent, on_click=lambda: app.open_workspace(key))

    def spark_label(self) -> str:
        return {
            "hardware": "Battery SOC — physical truth",
            "firmware": "Battery SOC — as measured by firmware",
            "twin": "Battery SOC — twin estimate",
            "software": "Battery SOC — as displayed on the ground",
        }[self.key]

    def labels(self) -> tuple[str, ...]:
        return {
            "hardware": ("Battery SOC (truth)", "Solar / load", "Temperature", "Illumination"),
            "firmware": ("Operating mode", "Execution stage", "Telemetry frames", "Watchdog"),
            "twin": ("Data path", "Synchronization", "Estimated SOC", "Forecast min SOC"),
            "software": ("Session", "Latest telemetry", "Commands", "Active alerts"),
        }[self.key]


# ---------------------------------------------------------------------------
# Live architecture canvas
# ---------------------------------------------------------------------------
@dataclass
class Flight:
    """An animated dot travelling along a polyline."""

    points: list[tuple[float, float]]
    color: str
    duration: float
    label: str = ""
    fails_at: Optional[float] = None  # fraction where a dropped frame stops
    corrupted: bool = False
    age: float = 0.0
    items: list[int] = field(default_factory=list)


NODES = (("hardware", "HARDWARE", "amber"), ("firmware", "FIRMWARE", "blue"), ("link", "RADIO LINK", "violet"),
         ("twin", "DIGITAL TWIN", "twin"), ("software", "APPLICATION", "success"))


class ArchitectureCanvas(FastCanvas):
    """Animated data path: Hardware → Firmware → Link → (Digital Twin) → Application."""

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", height: int = 250) -> None:
        super().__init__(parent, height=height, bg=app.theme.c("panel"), highlightthickness=0, bd=0)
        self.app, self.theme = app, app.theme
        self.flights: list[Flight] = []
        self.boxes: dict[str, tuple[float, float, float, float]] = {}
        self.texts: dict[str, int] = {}
        self.frames: dict[str, int] = {}
        self.pulse: dict[str, float] = {}
        self._arch: Optional[ArchitectureMode] = None
        self._last_event_id = 0
        self._serial = app.session_serial
        self._trace_seen = {"down": 0, "up": 0}
        self.bind("<Configure>", lambda e: self.draw_static())

    # ----------------------------------------------------------- geometry
    def _layout(self) -> None:
        w, h = max(self.winfo_width(), 600), max(self.winfo_height(), 200)
        bw = min(176, w * 0.162)
        f = self.theme.font
        text_h = f("caption_bold").metrics("linespace") + 2 * f("caption").metrics("linespace") + 22
        bh = min(max(min(96, h * 0.40), text_h), h * 0.72)
        cy = h * 0.50
        fractions = (0.095, 0.295, 0.5, 0.705, 0.905)
        self.boxes = {}
        for (key, _, _), fx in zip(NODES, fractions):
            cx = w * fx
            self.boxes[key] = (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
        self.lane_down = cy - bh * 0.18
        self.lane_up = cy + bh * 0.18

    def _round_rect(self, x0: float, y0: float, x1: float, y1: float, r: float = 10, **kw) -> int:
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
               x0, y0 + r, x0, y0]
        return self.create_polygon(pts, smooth=True, **kw)

    def _twin_active(self) -> bool:
        return self.app.engine.architecture is ArchitectureMode.DIGITAL_TWIN

    def draw_static(self) -> None:
        theme, p = self.theme, self.theme.p
        self.delete("all")
        for flight in self.flights:
            flight.items = []
        self._layout()
        twin_on = self._twin_active()
        self._arch = self.app.engine.architecture
        b = self.boxes
        # connections
        def arrow(x0: float, x1: float, y: float, color: str, dash: Optional[tuple] = None) -> None:
            self.create_line(x0, y, x1, y, fill=color, width=2, arrow="last", arrowshape=(9, 10, 4), dash=dash)

        grid = p.border_strong
        pairs = [("hardware", "firmware"), ("firmware", "link")]
        pairs += [("link", "twin"), ("twin", "software")] if twin_on else []
        for a, c in pairs:
            arrow(b[a][2] + 4, b[c][0] - 4, self.lane_down, grid)
            arrow(b[c][0] - 4, b[a][2] + 4, self.lane_up, grid)
        if not twin_on:
            # bypass arcs over and under the (inactive) twin
            x0, x1 = b["link"][2] + 4, b["software"][0] - 4
            top = b["twin"][1] - 22
            bottom = b["twin"][3] + 22
            self.create_line(x0, self.lane_down, (x0 + x1) / 2, top, x1, self.lane_down, smooth=True, fill=grid,
                             width=2, arrow="last", arrowshape=(9, 10, 4))
            self.create_line(x1, self.lane_up, (x0 + x1) / 2, bottom, x0, self.lane_up, smooth=True, fill=grid,
                             width=2, arrow="last", arrowshape=(9, 10, 4))
        # interface labels
        labels = [("hardware", "firmware", "ADC · I²C · SPI · GPIO"), ("firmware", "link", "CTP frames · CRC-16")]
        if twin_on:
            labels += [("link", "twin", "validated packets"), ("twin", "software", "estimates · forecasts")]
        caption = theme.font("caption")
        for a, c, text in labels:
            room = (b[c][0] + b[c][2]) / 2 - (b[a][0] + b[a][2]) / 2 - 10
            if caption.measure(text) > room:
                text = text.split(" · ")[0]  # keep the first term when the full label would collide
            if caption.measure(text) <= room:
                self.create_text((b[a][2] + b[c][0]) / 2, b[a][1] - 4, text=text, fill=p.text3, font=caption,
                                 anchor="s")
        if not twin_on:
            self.create_text((b["link"][2] + b["software"][0]) / 2, b["twin"][1] - 30, text="direct: decoded packets",
                             fill=p.text3, font=theme.font("caption"), anchor="s")
        legend = "upper lane →  measurements, telemetry, acknowledgements        lower lane ←  commands and actuation"
        if caption.measure(legend) > b["software"][2] - b["hardware"][0]:
            legend = "upper lane →  data down        lower lane ←  commands up"
        self.create_text(b["hardware"][0], b["hardware"][3] + 8 + caption.metrics("linespace") / 2, anchor="w",
                         fill=p.text3, font=caption, text=legend)
        # boxes
        for key, title, token in NODES:
            x0, y0, x1, y1 = b[key]
            active = twin_on or key != "twin"
            color = theme.c(token) if active else p.text3
            fill = blend(color, p.panel, 0.10) if active else p.panel
            self.frames[key] = self._round_rect(x0, y0, x1, y1, r=12, fill=fill, outline=color, width=1.5,
                                                dash=() if active else (4, 3), tags=(f"box_{key}", "box"))
            title_ls = theme.font("caption_bold").metrics("linespace")
            self.create_text(x0 + 10, y0 + 7 + title_ls / 2, text=title, anchor="w", fill=color,
                             font=theme.font("caption_bold"), tags=(f"box_{key}",))
            self.texts[key] = self.create_text(x0 + 10, y0 + 11 + title_ls, text="", anchor="nw",
                                               fill=p.text if active else p.text3,
                                               font=theme.font("caption"), width=x1 - x0 - 16, tags=(f"box_{key}",))
            if key != "link":
                self.tag_bind(f"box_{key}", "<Button-1>", lambda e, k=key: self.app.open_workspace(k))
            else:
                self.tag_bind(f"box_{key}", "<Button-1>", lambda e: self.app.open_workspace("communication"))
            self.tag_bind(f"box_{key}", "<Enter>", lambda e: self.configure(cursor="hand2"))
            self.tag_bind(f"box_{key}", "<Leave>", lambda e: self.configure(cursor=""))
        self.update_texts()

    # -------------------------------------------------------------- texts
    def update_texts(self) -> None:
        if not self.texts:
            return
        if self._arch is not self.app.engine.architecture:
            self.draw_static()
            return
        engine = self.app.engine
        snap = engine.truth_history[-1]
        fw = engine.firmware
        down, up = engine.downlink, engine.uplink
        twin = engine.twin
        ground = engine.ground
        now = engine.time_s
        texts = {
            "hardware": f"SOC {snap.battery_soc_percent:.1f} %\n{'☀' if snap.in_sunlight else '◐'} "
                        f"{snap.solar_power_w:.1f} W in",
            "firmware": f"{fw.mode.value}\n{'HUNG' if fw.hung else fw.stage.label.split(' (')[0]}",
            "link": f"↓{len(down.in_flight)} ↑{len(up.in_flight)} in flight\n{down.stats.sent} sent · "
                    f"{'UP' if down.faults.connected else 'DOWN'}",
        }
        if self._twin_active():
            texts["twin"] = f"{twin.sync.status(now).value.split(' —')[0]}\n" + (
                f"SOC {twin.estimate.soc_percent:.1f} ± {twin.estimate.soc_uncertainty_percent:.1f} %"
                if twin.estimate else "waiting for data")
        else:
            texts["twin"] = "Bypassed\nnot in the path"
        age = ground.data_age(now)
        texts["software"] = (f"{'Session ' + ground.session.session_id if ground.session.connected else 'Disconnected'}\n"
                             + ("no telemetry" if age is None else f"data age {age:.0f} s"))
        for key, text in texts.items():
            if self.itemcget(self.texts[key], "text") != text:
                self.itemconfigure(self.texts[key], text=text)

    # ------------------------------------------------------------ flights
    def _center_y(self, key: str) -> float:
        return (self.boxes[key][1] + self.boxes[key][3]) / 2

    def _path(self, start: str, end: str, lane: str) -> list[tuple[float, float]]:
        """Polyline from box ``start`` to box ``end`` along a lane, routing around the twin when bypassed."""
        b = self.boxes
        y = self.lane_down if lane == "down" else self.lane_up
        order = [k for k, _, _ in NODES]
        i0, i1 = order.index(start), order.index(end)
        sx = b[start][2] if i1 > i0 else b[start][0]
        ex = b[end][0] if i1 > i0 else b[end][2]
        points = [(sx, y)]
        if not self._twin_active() and min(i0, i1) <= order.index("link") and max(i0, i1) >= order.index("software"):
            lx, rx = b["link"][2], b["software"][0]
            arc_y = b["twin"][1] - 22 if lane == "down" else b["twin"][3] + 22
            near, far = (lx, rx) if i1 > i0 else (rx, lx)
            points += [(near, y), ((lx + rx) / 2, arc_y), (far, y)]
        points.append((ex, y))
        return points

    def _duration(self) -> float:
        speed = self.app.engine.settings.speed
        if speed < SLOW_MOTION_THRESHOLD:
            return 2.6
        return 1.1 if speed <= 10 else 0.75

    def add_flight(self, start: str, end: str, lane: str, token: str, label: str = "", fails: bool = False,
                   corrupted: bool = False) -> None:
        if not self.boxes:
            return
        points = self._path(start, end, lane)
        fails_at = None
        if fails:
            # the frame is lost on the radio link: stop at the link box
            link = self.boxes["link"]
            total = _length(points)
            target_x = (link[0] + link[2]) / 2
            fails_at = _fraction_at_x(points, target_x, total)
        self.flights.append(Flight(points, self.theme.c(token), self._duration(), label, fails_at, corrupted))
        if len(self.flights) > 48:
            old = self.flights.pop(0)
            for item in old.items:
                self.delete(item)

    def poll(self) -> None:
        """Create flights for new events and new link frames since the last poll."""
        engine, app = self.app.engine, self.app
        if self._serial != app.session_serial:
            self._serial = app.session_serial
            self.clear()
        twin_on = self._twin_active()
        dest = "twin" if twin_on else "software"
        for event in engine.bus.since(self._last_event_id):
            kind = event.event_type
            if kind == "MEASUREMENTS_VALIDATED":
                self.add_flight("hardware", "firmware", "down", "amber", "sensor data")
            elif kind == "DISPLAY_UPDATED" and twin_on and "twin" in event.summary:
                self.add_flight("twin", "software", "down", "twin", "twin state")
            elif kind == "COMMAND_EXECUTED":
                self.add_flight("firmware", "hardware", "up", "violet", "actuate")
            elif kind == "TWIN_SYNCHRONIZED":
                self.pulse["twin"] = 1.0
            elif kind in ("ANOMALY_DETECTED", "ALERT_RAISED", "FIRMWARE_HUNG", "WATCHDOG_RESET", "UNDERVOLTAGE"):
                self.pulse[{"FIRMWARE": "firmware", "HARDWARE": "hardware", "TWIN": "twin"}.get(event.layer.group, "software")] = -1.0
        self._last_event_id = engine.bus.last_event_id
        for direction, link in (("down", engine.downlink), ("up", engine.uplink)):
            seen = self._trace_seen[direction]
            for trace in list(link.traces)[-12:]:
                if trace.trace_id <= seen:
                    continue
                failed = trace.fate in ("DROPPED", "LINK_DOWN")
                if direction == "down":
                    token = "success" if trace.kind == "ACK" else "blue"
                    label = f"{'ACK' if trace.kind == 'ACK' else 'TM'} #{trace.sequence}"
                    self.add_flight("firmware", dest, "down", token, label, failed, trace.corrupted)
                else:
                    source = "twin" if (twin_on and trace.packet.source == 0x20) else "software"
                    self.add_flight(source, "firmware", "up", "violet", f"CMD {trace.command_id or ''}", failed,
                                    trace.corrupted)
            if link.traces:
                self._trace_seen[direction] = max(seen, link.traces[-1].trace_id)

    def clear(self) -> None:
        for flight in self.flights:
            for item in flight.items:
                self.delete(item)
        self.flights.clear()
        self._last_event_id = 0
        self._trace_seen = {"down": 0, "up": 0}

    def animate(self, dt: float) -> None:
        if not self.boxes:
            return
        p = self.theme.p
        show_labels = self.app.slow_motion
        keep: list[Flight] = []
        for flight in self.flights:
            flight.age += dt
            fraction = flight.age / flight.duration
            limit = flight.fails_at if flight.fails_at is not None else 1.0
            lingering = flight.fails_at is not None and fraction >= limit
            if fraction >= limit + (0.45 if lingering else 0.0):
                for item in flight.items:
                    self.delete(item)
                continue
            x, y = _point_at(flight.points, min(fraction, limit))
            color = p.error if lingering else flight.color
            if not flight.items:
                halo = self.create_oval(0, 0, 0, 0, fill=blend(flight.color, p.panel, 0.25), outline="")
                dot = self.create_oval(0, 0, 0, 0, fill=flight.color,
                                       outline=p.amber if flight.corrupted else "", width=2)
                label = self.create_text(0, 0, text=flight.label, fill=p.text2, font=self.theme.font("caption"),
                                         anchor="s")
                flight.items = [halo, dot, label]
            halo, dot, label = flight.items
            r = 5
            self.coords(halo, x - 9, y - 9, x + 9, y + 9)
            self.coords(dot, x - r, y - r, x + r, y + r)
            self.itemconfigure(dot, fill=color)
            if lingering:
                self.itemconfigure(label, text="✕ lost", fill=p.error, state="normal")
            else:
                self.itemconfigure(label, state="normal" if show_labels and flight.label else "hidden")
            self.coords(label, x, y - 11)
            keep.append(flight)
        self.flights = keep
        for key in list(self.pulse):
            value = self.pulse[key]
            frame = self.frames.get(key)
            if frame is None:
                continue
            token = dict((k, t) for k, _, t in NODES)[key]
            base = self.theme.c(token) if (self._twin_active() or key != "twin") else p.text3
            if value > 0:
                value = max(0.0, value - dt * 1.5)
                self.itemconfigure(frame, width=1.5 + 2.5 * value, fill=blend(base, p.panel, 0.10 + 0.25 * value))
            else:
                value = min(0.0, value + dt * 0.8)
                self.itemconfigure(frame, outline=p.warning if value < -0.05 else base, width=1.5 + 1.5 * abs(value))
            if abs(value) < 1e-3:
                self.itemconfigure(frame, width=1.5, outline=base, fill=blend(base, p.panel, 0.10))
                del self.pulse[key]
            else:
                self.pulse[key] = value


def _length(points: list[tuple[float, float]]) -> float:
    return sum(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 for (x0, y0), (x1, y1) in zip(points, points[1:]))


def _point_at(points: list[tuple[float, float]], fraction: float) -> tuple[float, float]:
    total = _length(points)
    target = max(0.0, min(1.0, fraction)) * total
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        seg = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        if target <= seg and seg > 0:
            k = target / seg
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        target -= seg
    return points[-1]


def _fraction_at_x(points: list[tuple[float, float]], x_target: float, total: float) -> float:
    walked = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        seg = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        if min(x0, x1) <= x_target <= max(x0, x1) and x1 != x0:
            return (walked + seg * abs(x_target - x0) / abs(x1 - x0)) / total
        walked += seg
    return 0.5


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
TILES = (
    ("communication", "⇅  Communication Explorer", "Packets, CRC, sequence numbers, latency, loss and transports"),
    ("source", "{ }  Architecture & Source Explorer", "Modules, classes and functions; safe function experiments"),
    ("lifecycle", "◎  Satellite Development Lifecycle", "18 stages from mission concept to operations"),
    ("experiments", "⚗  Engineering Experiments", "Guided experiments on isolated simulation instances"),
    ("tutorial", "✎  Build Your Own Digital Twin", "15 chapters, from first principles to a working twin"),
    ("compare", "⇆  Traditional vs Digital Twin", "What actually changes when a twin enters the data path"),
    ("about", "ⓘ  About CubeTwin", "Project, Gamyaa, EV Society and the researcher"),
    ("legal", "§  License, Terms & Privacy", "Educational & research use; third-party licenses"),
)

# Bottom dock: (workspace key, label, icon)
DOCK = (
    ("overview", "Overview", "overview"),
    ("hardware", "Hardware", "hardware"),
    ("firmware", "Firmware", "firmware"),
    ("twin", "Twin", "twin"),
    ("software", "Software", "software"),
    ("communication", "Comms", "communication"),
    ("source", "Source", "source"),
    ("lifecycle", "Lifecycle", "lifecycle"),
    ("experiments", "Labs", "experiments"),
    ("tutorial", "Tutorial", "tutorial"),
    ("compare", "Compare", "compare"),
    ("|", "", ""),
    ("live", "Live View", "live"),
    ("all", "All layers", "all"),
    ("reset", "Reset", "reset"),
)

DOCK_TIPS = {
    "overview": "This dashboard — click to scroll back to the top",
    "live": "Engineering Architecture Live View: tile the four layers",
    "all": "Open the Hardware, Firmware, Digital Twin and Application windows",
    "reset": "Reset layout: close all workspace windows and re-centre the dashboard",
    "hardware": "Physical hardware: the simulated 3U CubeSat, its power, thermal and sensors",
    "firmware": "Embedded firmware: drivers, sampling, validation, safety rules and telemetry",
    "twin": "Satellite Digital Twin: synchronization, estimates, forecasts and what-if analysis",
    "software": "Application software: the ground station that connects, reads, writes and analyses",
    **{key: f"{title.split('  ', 1)[-1]} — {tip}" for key, title, tip in TILES},
}

# Battery SOC as each layer sees it: (layer key, gauge label, colour)
SOC_VIEWS = (
    ("hardware", "Physical truth", "amber"),
    ("firmware", "Firmware measured", "blue"),
    ("twin", "Twin estimate", "twin"),
    ("software", "Ground display", "success"),
)


class Dashboard(ttk.Frame):
    """Content of the root window: an overview that fits one screen, details further down."""

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp") -> None:
        super().__init__(parent, style="App.TFrame")
        self.app, self.theme = app, app.theme
        self._error_text = ""
        self._fw_soc: deque[tuple[float, float]] = deque(maxlen=400)
        self._solar_peak = 0.0
        self._build_header()
        self._build_controls()
        self._build_status()
        self._build_dock()
        self._build_body()
        self.refresh()

    def winfo_exists(self) -> bool:  # type: ignore[override]
        try:
            return bool(super().winfo_exists())
        except tk.TclError:
            return False

    # ---------------------------------------------------------------- header
    def _build_header(self) -> None:
        theme, app = self.theme, self.app
        actions = [
            ("☀  Light" if theme.dark else "☾  Dark", lambda: app.set_theme("light" if theme.dark else "dark"),
             "Switch theme"),
            ("A−", lambda: app.change_text_size(-0.1), "Smaller text"),
            ("A+", lambda: app.change_text_size(+0.1), "Larger text"),
            ("About", lambda: app.open_workspace("about"), "About CubeTwin"),
            ("Legal", lambda: app.open_workspace("legal"), "License, terms and privacy"),
        ]
        self.hero = TopBar(self, app, "CubeTwin", APP_SUBTITLE, "SATELLITE OVERVIEW", TAGLINE, actions)
        self.hero.pack(fill="x")

    # -------------------------------------------------------------- controls
    def _build_controls(self) -> None:
        theme, app = self.theme, self.app
        bar = ttk.Frame(self, style="Card.TFrame", padding=1)
        bar.pack(fill="x", padx=theme.pad(3), pady=(theme.pad(1.5), 0))
        row1 = ttk.Frame(bar, style="CardFlat.TFrame", padding=(theme.pad(2), theme.pad(1.25)))
        row1.pack(fill="x")
        buttons = ttk.Frame(row1, style="CardFlat.TFrame")
        self.run_button = ttk.Button(buttons, text="▶  Start", style="Accent.TButton", width=10, command=app.toggle_run)
        self.run_button.pack(side="left", anchor="s")
        Tooltip(self.run_button, theme, "Start or pause the simulation (Space)")
        step = ttk.Button(buttons, text="Step", command=app.step_once)
        step.pack(side="left", padx=(theme.pad(0.75), 0), anchor="s")
        Tooltip(step, theme, f"Pause and advance exactly one timestep ({app.mod_label}.)")
        reset = ttk.Button(buttons, text="Reset", command=self._confirm_reset)
        reset.pack(side="left", padx=(theme.pad(0.75), 0), anchor="s")
        Tooltip(reset, theme, "Rebuild the whole simulation from the same seed (deterministic replay)")
        arch_box = ttk.Frame(row1, style="CardFlat.TFrame")
        ttk.Label(arch_box, text="ARCHITECTURE", style="Card.Overline.TLabel").pack(anchor="w")
        self.arch = Segmented(arch_box, theme, [("TRADITIONAL", "Traditional"), ("DIGITAL_TWIN", "Digital Twin")],
                              self._set_arch, app.engine.architecture.name, surface="CardFlat")
        self.arch.pack(anchor="w", pady=(3, 0))
        Tooltip(self.arch, theme, "Changes the real data routing. Traditional: ground software talks to the satellite "
                                  "directly. Digital Twin: telemetry and commands pass through the twin. "
                                  "Firmware always keeps final command validation.")
        clock = ttk.Frame(row1, style="CardFlat.TFrame")
        ttk.Label(clock, text="SIMULATION TIME", style="Card.Overline.TLabel").pack(anchor="w")
        self.clock_label = ttk.Label(clock, text="00:00:00", style="Card.MetricSmall.TLabel")
        self.clock_label.pack(anchor="w")
        speed_box = ttk.Frame(row1, style="CardFlat.TFrame")
        ttk.Label(speed_box, text="SPEED  ·  simulated seconds per real second", style="Card.Overline.TLabel").pack(anchor="w")
        labels = {0.25: "¼×", 0.5: "½×"}
        self.speed = Segmented(speed_box, theme, [(str(v), labels.get(v, f"{v:g}×")) for v in SPEED_PRESETS],
                               lambda v: app.set_speed(float(v)), str(app.engine.settings.speed), surface="CardFlat")
        self.speed.pack(anchor="w", pady=(3, 0))
        Tooltip(self.speed, theme, "Below 1× is slow-motion learning: packet labels appear and events are revealed one by one.")
        self._controls = (row1, buttons, clock, speed_box, arch_box)
        self._controls_level = -1
        row1.columnconfigure(3, weight=1)
        row1.bind("<Configure>", lambda e: self._reflow_controls(e.width), add="+")
        self._reflow_controls(0)

    def _reflow_controls(self, width: int) -> None:
        """One row when it fits; otherwise speed (then architecture) moves to its own row — nothing is clipped."""
        row1, buttons, clock, speed_box, arch_box = self._controls
        gap, pad = self.theme.pad(3.5), self.theme.pad(4)
        need_all = sum(w.winfo_reqwidth() for w in (buttons, clock, speed_box, arch_box)) + 3 * gap + pad
        need_top = sum(w.winfo_reqwidth() for w in (buttons, clock, arch_box)) + 2 * gap + pad
        level = 0 if width == 0 or width >= need_all else 1 if width >= need_top else 2
        if level == self._controls_level:
            return
        self._controls_level = level
        for widget in (buttons, clock, speed_box, arch_box):
            widget.grid_forget()
        below = (self.theme.pad(1.25), 0)
        buttons.grid(row=0, column=0, sticky="sw")
        clock.grid(row=0, column=1, sticky="sw", padx=(gap, 0))
        if level == 0:
            speed_box.grid(row=0, column=2, sticky="sw", padx=(gap, 0))
            arch_box.grid(row=0, column=4, sticky="se")
        elif level == 1:
            arch_box.grid(row=0, column=4, sticky="se")
            speed_box.grid(row=1, column=0, columnspan=5, sticky="w", pady=below)
        else:
            speed_box.grid(row=1, column=0, columnspan=5, sticky="w", pady=below)
            arch_box.grid(row=2, column=0, columnspan=5, sticky="w", pady=below)

    def _set_arch(self, value: str) -> None:
        self.app.set_architecture(ArchitectureMode[value])

    def _confirm_reset(self) -> None:
        if self.app.engine.time_s < 1 or messagebox.askyesno(
                "Reset simulation", "Rebuild the simulation from the start?\n\nThe same seed reproduces the same run; "
                                    "recorded telemetry and the event trace are cleared.", parent=self):
            self.app.reset_simulation()

    # ------------------------------------------------------------------ dock
    def _build_dock(self) -> None:
        theme, app = self.theme, self.app
        row = ttk.Frame(self, style="App.TFrame", padding=(theme.pad(3), theme.pad(1), theme.pad(3), theme.pad(0.5)))
        row.pack(fill="x", side="bottom")
        self.dock = Dock(row, theme, DOCK, self._dock_select, lambda key: key in app.windows,
                         on_hover=self._dock_hover)
        self.dock.pack()
        row.bind("<Configure>", lambda e: self.dock.fit(e.width - 2 * theme.pad(3)), add="+")
        tips = {**DOCK_TIPS, "live": f"{DOCK_TIPS['live']} ({app.mod_label}L)"}
        tips.update({key: f"{DOCK_TIPS[key]} ({app.mod_label}{n})"
                     for n, key in enumerate(("hardware", "firmware", "twin", "software"), start=1)})
        self._dock_tip = Tooltip(self.dock, theme, lambda: tips.get(self.dock.hovered or "", ""), delay_ms=350)

    def _dock_select(self, key: str) -> None:
        actions = {"overview": self.scroller.scroll_top, "live": self.app.open_live_view,
                   "all": self.app.open_all_four, "reset": self.app.reset_layout}
        if key in actions:
            actions[key]()
        else:
            self.app.open_workspace(key)

    def _dock_hover(self, key: Optional[str]) -> None:
        if key:
            self._dock_tip.rearm()

    # ------------------------------------------------------------ responsive
    # Each section re-arranges itself when its width changes, so the overview reads well from a small laptop
    # window to a large display, at any text size and at Windows display scaling (125 %, 150 % …).
    def _reflow_all(self) -> None:
        """Text size changed (A− / A+): every section measures itself again at its current width."""
        if not self.winfo_exists():
            return
        self.update_idletasks()
        gauges, path_head, path_title, entries, cards = self._reflow_frames
        self._controls_level, self._overview_wide, self._gauge_columns = -1, None, 0
        self._cards_columns, self._legend_layout = 0, ()
        self._reflow_controls(self._controls[0].winfo_width())
        self._reflow_overview(self._overview[0].winfo_width())
        self._reflow_gauges(gauges, gauges.winfo_width())
        self._reflow_legend(path_head, path_title, entries, path_head.winfo_width())
        self._reflow_cards(cards, cards.winfo_width())

    def _reflow_overview(self, width: int) -> None:
        overview, status_card, centre, orbit_card = self._overview
        px, gap = self.theme.px, self.theme.pad(1.5)
        wide = width == 0 or width >= px(1120)
        if wide == self._overview_wide:
            return
        self._overview_wide = wide
        for card in (status_card, centre, orbit_card):
            card.grid_forget()
        if wide:  # status | four views + data path | orbit
            overview.columnconfigure(0, weight=0, minsize=px(262), uniform="")
            overview.columnconfigure(1, weight=1, minsize=0, uniform="")
            overview.columnconfigure(2, weight=0, minsize=px(300), uniform="")
            status_card.grid(row=0, column=0, sticky="nsew")
            centre.grid(row=0, column=1, sticky="nsew", padx=gap)
            orbit_card.grid(row=0, column=2, sticky="nsew")
        else:  # four views + data path on top, status and orbit side by side below
            overview.columnconfigure(0, weight=1, minsize=0, uniform="half")
            overview.columnconfigure(1, weight=0, minsize=gap, uniform="")
            overview.columnconfigure(2, weight=1, minsize=0, uniform="half")
            centre.grid(row=0, column=0, columnspan=3, sticky="nsew", pady=(0, gap))
            status_card.grid(row=1, column=0, sticky="nsew")
            orbit_card.grid(row=1, column=2, sticky="nsew")

    def _reflow_gauges(self, frame: ttk.Frame, width: int) -> None:
        gauges = list(self.soc_gauges.values())
        need = sum(g.winfo_reqwidth() for g in gauges) + self.theme.pad(1) * len(gauges)
        columns = 4 if width == 0 or width >= need else 2
        if columns == self._gauge_columns:
            return
        self._gauge_columns = columns
        for column in range(4):
            frame.columnconfigure(column, weight=1 if column < columns else 0, uniform="soc" if column < columns else "")
        for index, gauge in enumerate(gauges):
            gauge.grid(row=index // columns, column=index % columns, pady=(0, self.theme.pad(0.5)))

    def _reflow_legend(self, head: ttk.Frame, title: ttk.Label, entries: list, width: int) -> None:
        """Legend beside the title when it fits, else under it, wrapping onto as many lines as needed."""
        widths = [e.winfo_reqwidth() for e in entries]
        beside = width == 0 or title.winfo_reqwidth() + self.theme.pad(2) + sum(widths) <= width
        available = width - (title.winfo_reqwidth() + self.theme.pad(2) if beside else 0)
        rows, x, row = [], 0, 0
        for w in widths:
            if x and width and x + w > available:
                row, x = row + 1, 0
            rows.append(row)
            x += w
        layout = (beside, tuple(rows))
        if layout == self._legend_layout:
            return
        self._legend_layout = layout
        title.grid(row=0, column=0, sticky="nw")
        self.legend.grid_forget()
        if beside:
            self.legend.grid(row=0, column=1, sticky="ne")
        else:
            self.legend.grid(row=1, column=0, columnspan=2, sticky="w", pady=(self.theme.pad(0.5), 0))
        column = {}
        for entry, r in zip(entries, rows):
            entry.grid(row=r, column=column.get(r, 0), sticky="w")
            column[r] = column.get(r, 0) + 1

    def _reflow_cards(self, frame: ttk.Frame, width: int) -> None:
        theme = self.theme
        widest = max(c.title_label.winfo_reqwidth() + c.actions.winfo_reqwidth() for c in self.layer_cards.values())
        need = 4 * max(theme.px(240), widest + theme.pad(5)) + 3 * theme.pad(1.5)
        columns = 4 if width == 0 or width >= max(theme.px(1000), need) else 2
        if columns == self._cards_columns:
            return
        self._cards_columns = columns
        gap = self.theme.pad(1.5)
        for column in range(4):
            frame.columnconfigure(column, weight=1 if column < columns else 0, uniform="layers" if column < columns else "")
        for index, card in enumerate(self.layer_cards.values()):
            row, column = divmod(index, columns)
            card.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else gap, 0),
                      pady=(0 if row == 0 else gap, 0))

    # ------------------------------------------------------------------ body
    def _build_body(self) -> None:
        theme, app = self.theme, self.app
        self.scroller = FitScroll(self, theme)
        self.scroller.pack(fill="both", expand=True)
        body = ttk.Frame(self.scroller.interior, style="App.TFrame",
                         padding=(theme.pad(3), theme.pad(1.5), theme.pad(3), theme.pad(1)))
        body.pack(fill="both", expand=True)
        gap = theme.pad(1.5)
        # 1 · overview: status | four views + data path | orbit
        overview = ttk.Frame(body, style="App.TFrame")
        overview.pack(fill="x")
        status_card = Card(overview, theme, title="System status", overline="At a glance", padding=1.75)
        rows = [
            ("simulation", "Simulation", lambda: app.set_speed(10.0) if app.slow_motion else None,
             "Running, paused, lagging or slow-motion learning"),
            ("power", "Power", lambda: app.open_workspace("hardware"), "Sunlight, generation and load"),
            ("firmware", "Firmware", lambda: app.open_workspace("firmware"), "Operating mode and watchdog"),
            ("link", "Radio link", lambda: app.open_workspace("communication"), "Simulated radio link"),
            ("twin", "Digital Twin", lambda: app.open_workspace("twin"), "Synchronization with telemetry"),
            ("ground", "Ground station", lambda: app.open_workspace("software"), "Session and alerts"),
            ("faults", "Faults", lambda: app.open_workspace("hardware"), "Injected faults"),
        ]
        self.status = StatusList(status_card.body, theme, rows)
        self.status.pack(fill="x")
        # centre
        centre = Card(overview, theme, title="Battery state of charge — four views", overline="One quantity, four layers",
                      padding=1.75)
        gauges = ttk.Frame(centre.body, style="CardFlat.TFrame")
        gauges.pack(fill="x")
        self.soc_gauges: dict[str, RingGauge] = {}
        for column, (key, label, token) in enumerate(SOC_VIEWS):
            gauge = RingGauge(gauges, theme, label, size=116, token=token)
            gauge.configure(cursor="hand2")
            gauge.bind("<Button-1>", lambda e, k=key: app.open_workspace(k))
            Tooltip(gauge, theme, f"Open the {key.title() if key != 'twin' else 'Digital Twin'} workspace")
            self.soc_gauges[key] = gauge
        gauges.bind("<Configure>", lambda e: self._reflow_gauges(gauges, e.width), add="+")
        self._gauge_columns = 0
        self._reflow_gauges(gauges, 0)
        path_head = ttk.Frame(centre.body, style="CardFlat.TFrame")
        path_head.pack(fill="x", pady=(theme.pad(1.5), theme.pad(0.5)))
        path_title = ttk.Label(path_head, text="LIVE DATA PATH", style="Card.Overline.TLabel")
        self.legend = ttk.Frame(path_head, style="CardFlat.TFrame")
        entries = []
        for token, text in (("amber", "measurement"), ("blue", "telemetry"), ("success", "ACK"), ("violet", "command"),
                            ("twin", "twin state"), ("error", "lost")):
            entry = ttk.Frame(self.legend, style="CardFlat.TFrame")
            tk.Label(entry, text="●", fg=theme.c(token), bg=theme.c("panel"), font=theme.font("caption")).pack(side="left")
            ttk.Label(entry, text=text, style="Card.Caption.TLabel").pack(side="left", padx=(1, theme.pad(1)))
            entries.append(entry)
        path_head.columnconfigure(1, weight=1)
        path_head.bind("<Configure>", lambda e: self._reflow_legend(path_head, path_title, entries, e.width), add="+")
        self._legend_layout: tuple = ()
        self._reflow_legend(path_head, path_title, entries, 0)
        self.canvas = ArchitectureCanvas(centre.body, app, height=theme.px(178))
        self.canvas.pack(fill="both", expand=True)
        Tooltip(self.canvas, theme, "Every dot is a real simulated measurement, frame or command. Click a block to open it.")
        # right: orbit and environment
        orbit_card = Card(overview, theme, title="Orbit", overline="Environment", padding=1.75)
        self._overview = (overview, status_card, centre, orbit_card)
        self._overview_wide: Optional[bool] = None
        overview.bind("<Configure>", lambda e: self._reflow_overview(e.width), add="+")
        self._reflow_overview(0)
        self.orbit = OrbitView(orbit_card.body, app, height=176)
        self.orbit.pack(fill="x")
        self.bars = {
            "solar": MetricBar(orbit_card.body, theme, "Solar generation", token="amber"),
            "temp": MetricBar(orbit_card.body, theme, "Battery temperature", token="blue"),
            "age": MetricBar(orbit_card.body, theme, "Telemetry data age", token="blue"),
            "forecast": MetricBar(orbit_card.body, theme, "Forecast minimum SOC", token="violet"),
        }
        for bar in self.bars.values():
            bar.pack(fill="x", pady=(theme.pad(0.25), 0))
        Tooltip(self.bars["solar"], theme, "Bar: share of the highest generation seen in this run")
        Tooltip(self.bars["temp"], theme, "Bar: position between −20 °C and +60 °C")
        Tooltip(self.bars["age"], theme, f"Bar fills as the newest telemetry approaches stale "
                                         f"({STALE_FACTOR:g}× the sampling period)")
        Tooltip(self.bars["forecast"], theme, "Lowest SOC the Digital Twin predicts over its forecast horizon")
        # 2 · engineering layers
        head = ttk.Frame(body, style="App.TFrame")
        head.pack(fill="x", pady=(theme.pad(3), theme.pad(1)))
        heading = ttk.Label(head, text="Engineering layers", style="App.Heading.TLabel")
        heading.pack(side="left", anchor="n")
        philosophy = ttk.Label(head, text=PHILOSOPHY, style="App.Caption.TLabel", justify="left")
        philosophy.pack(side="left", padx=(theme.pad(2), 0), pady=(3, 0), anchor="n")
        head.bind("<Configure>", lambda e: philosophy.configure(
            wraplength=max(160, e.width - heading.winfo_reqwidth() - theme.pad(3))), add="+")
        cards = ttk.Frame(body, style="App.TFrame")
        cards.pack(fill="x")
        self.layer_cards: dict[str, LayerCard] = {}
        for column, (key, number, title, accent, description) in enumerate(LAYERS):
            card = LayerCard(cards, app, key, number, title, accent, description, f"{app.mod_label}{column + 1}")
            self.layer_cards[key] = card
        self._cards_columns = 0
        cards.bind("<Configure>", lambda e: self._reflow_cards(cards, e.width), add="+")
        self._reflow_cards(cards, 0)
        self._reflow_frames = (gauges, path_head, path_title, entries, cards)
        theme.on_text_scale(self._reflow_all)
        # 3 · event timeline
        tl_card = Card(body, theme, title="Engineering event timeline", overline="Shared runtime trace",
                       subtitle="Every layer publishes what it does. Select an event to see its inputs, outputs "
                                "and the exact function that produced it.", padding=1.75)
        tl_card.pack(fill="both", expand=True, pady=(theme.pad(3), theme.pad(1)))
        self.timeline = EventTimeline(tl_card.body, app, height=8)
        self.timeline.pack(fill="both", expand=True)

    def _build_status(self) -> None:
        theme = self.theme
        status = ttk.Frame(self, style="App.TFrame", padding=(theme.pad(3), 0, theme.pad(3), theme.pad(1)))
        status.pack(fill="x", side="bottom")
        right = ttk.Label(status, text=f"{EDITION} · v{VERSION}  ·  © Gamyaa Aero Systems · Educational & research use only",
                          style="App.Caption.TLabel", justify="left")
        self.error_label = tk.Label(status, text="", bg=theme.c("bg"), fg=theme.c("error"), font=theme.font("caption_bold"),
                                    cursor="hand2", justify="left", anchor="w")
        self.error_label.bind("<Button-1>", lambda e: self._show_errors())
        left = ttk.Label(status, text="  ·  ".join(DISCLAIMERS), style="App.Caption.TLabel", justify="left")
        status.columnconfigure(0, weight=1)
        stacked: list[Optional[bool]] = [None]

        def reflow(width: int) -> None:
            # Side by side while the disclaimer keeps a readable measure; stacked (full width) below that.
            width -= 2 * theme.pad(3)  # the frame's own padding
            side = width - right.winfo_reqwidth() - theme.pad(4)
            stack = side < theme.px(460)
            left.configure(wraplength=max(200, width - 8 if stack else side))
            right.configure(wraplength=max(200, width - 8) if stack else 0)
            self.error_label.configure(wraplength=max(200, width - 8))
            if stack == stacked[0]:
                return
            stacked[0] = stack
            for widget in (left, right, self.error_label):
                widget.grid_forget()
            left.grid(row=0, column=0, sticky="nw")
            if stack:
                right.grid(row=1, column=0, sticky="nw", pady=(2, 0))
            else:
                right.grid(row=0, column=1, sticky="ne", padx=(theme.pad(4), 0))
            if self.error_label.cget("text"):
                self.error_label.grid(row=2, column=0, columnspan=2, sticky="w")

        status.bind("<Configure>", lambda e: reflow(e.width), add="+")
        reflow(theme.px(1300))
        Tooltip(status, theme, ORGANIZATION)

    def show_error(self, text: str) -> None:
        self._error_text = text
        self.error_label.configure(text=f"⚠ Internal error: {text[:90]}  (details)")
        self.error_label.grid(row=2, column=0, columnspan=2, sticky="w")  # shown only once there is an error

    def _show_errors(self) -> None:
        if self.app.errors:
            messagebox.showerror("CubeTwin internal error", self.app.errors[-1][-3000:], parent=self)

    # --------------------------------------------------------------- updates
    def on_reset(self) -> None:
        self._fw_soc.clear()
        self._solar_peak = 0.0
        self.canvas.clear()
        self.timeline.reset()
        self.canvas.draw_static()

    def animate(self, dt: float) -> None:
        self.orbit.animate(dt)
        for bar in self.bars.values():
            bar.animate(dt)
        self.canvas.poll()
        self.canvas.animate(dt)
        self.timeline.poll(dt, self.app.slow_motion)

    def refresh(self) -> None:
        engine = self.app.engine
        running = engine.running
        self.run_button.configure(text="❚❚  Pause" if running else "▶  Start")
        self.clock_label.configure(text=format_sim_time(engine.time_s))
        speed_key = str(engine.settings.speed)
        if self.speed.value != speed_key and speed_key in self.speed.buttons:
            self.speed.set(speed_key)
        if self.arch.value != engine.architecture.name:
            self.arch.set(engine.architecture.name)
        self._refresh_status()
        self._refresh_gauges()
        self._refresh_bars()
        self._refresh_cards()
        self._refresh_sparks()
        self.canvas.update_texts()
        self.dock.refresh()

    def _refresh_status(self) -> None:
        app, engine = self.app, self.app.engine
        now = engine.time_s
        speed = f"{engine.settings.speed:g}×"
        if engine.running and engine.lagging:
            self.status.set("simulation", "Lagging — speed capped", "warn")
        elif engine.running and app.slow_motion:
            self.status.set("simulation", f"Slow-motion learning · {speed}", "normal")
        elif engine.running:
            self.status.set("simulation", f"Running · {speed}", "ok")
        else:
            self.status.set("simulation", "Paused", "normal")
        snap = engine.truth_history[-1]
        self.status.set("power", f"{'Sunlight' if snap.in_sunlight else 'Eclipse'} · {snap.solar_power_w:.1f} W in · "
                                 f"{snap.consumed_power_w:.1f} W out",
                        "ok" if snap.solar_power_w >= snap.consumed_power_w else "normal")
        fw = engine.firmware
        if fw.hung:
            self.status.set("firmware", "Hung — watchdog not kicked", "error")
        elif fw.mode.value == "SAFE":
            self.status.set("firmware", "SAFE mode", "warn")
        else:
            self.status.set("firmware", f"{fw.mode.value} · watchdog OK", "ok")
        connected = engine.downlink.faults.connected
        self.status.set("link", "Link up" if connected else "Link down", "ok" if connected else "error")
        if engine.architecture is ArchitectureMode.DIGITAL_TWIN:
            status = engine.twin.sync.status(now).value.split(" —")[0]
            level = "ok" if status == "Synchronized" else ("normal" if status == "Not synchronized" else "warn")
            self.status.set("twin", status, level)
        else:
            self.status.set("twin", "Bypassed (Traditional)", "off")
        ground = engine.ground
        alerts = len(ground.alerts.active)
        if not ground.session.connected:
            self.status.set("ground", "Disconnected", "warn")
        elif alerts:
            self.status.set("ground", f"Session {ground.session.session_id} · {alerts} alert{'s' if alerts != 1 else ''}",
                            "warn")
        else:
            self.status.set("ground", f"Connected · session {ground.session.session_id}", "ok")
        faults = engine.faults.active_faults()
        if faults:
            text = ", ".join(faults) if len(", ".join(faults)) <= 30 else f"{len(faults)} active"
            self.status.set("faults", text, "error")
        else:
            self.status.set("faults", "None active", "normal")

    def _refresh_gauges(self) -> None:
        engine = self.app.engine
        self.soc_gauges["hardware"].set(engine.truth_history[-1].battery_soc_percent)
        m = engine.firmware.measurements.get("BATT_SOC")
        self.soc_gauges["firmware"].set(m.value if m is not None else None)
        if engine.architecture is ArchitectureMode.DIGITAL_TWIN:
            est = engine.twin.estimate
            if est:
                self.soc_gauges["twin"].set(est.soc_percent, band=est.soc_uncertainty_percent)
            else:
                self.soc_gauges["twin"].set(None, text="—")
        else:
            self.soc_gauges["twin"].set(None, text="off")
        last = next((h[2] for h in reversed(engine.ground.history) if h[2] is not None), None)
        self.soc_gauges["software"].set(last)

    def _refresh_bars(self) -> None:
        engine = self.app.engine
        now = engine.time_s
        snap = engine.truth_history[-1]
        self._solar_peak = max(self._solar_peak, snap.solar_power_w)
        self.bars["solar"].set(f"{snap.solar_power_w:.1f} W",
                               snap.solar_power_w / self._solar_peak if self._solar_peak > 0 else 0.0)
        temp = snap.temperature_c
        self.bars["temp"].set(f"{temp:.1f} °C", (temp + 20.0) / 80.0,
                              "error" if temp > 45 or temp < -10 else "blue")
        ground = engine.ground
        age = ground.data_age(now)
        if age is None:
            self.bars["age"].set("no data yet", 0.0)
        else:
            latest = ground.latest_observation()
            period = float(latest[3].get("sampling_period_s", 5) or 5) if latest else 5.0
            fresh = ground.is_fresh(now)
            self.bars["age"].set(f"{age:.0f} s" + ("" if fresh else " · stale"), age / (STALE_FACTOR * period),
                                 "blue" if fresh else "warning")
        prediction = engine.twin.last_prediction if engine.architecture is ArchitectureMode.DIGITAL_TWIN else None
        if prediction:
            self.bars["forecast"].set(f"{prediction.min_soc:.1f} %", prediction.min_soc / 100.0,
                                      "violet" if prediction.min_soc >= 30 else "warning")
        else:
            self.bars["forecast"].set("needs the Digital Twin" if engine.architecture is not ArchitectureMode.DIGITAL_TWIN
                                      else "waiting for telemetry", 0.0)

    def _refresh_cards(self) -> None:
        engine = self.app.engine
        now = engine.time_s
        snap = engine.truth_history[-1]
        rows = self.layer_cards["hardware"].rows
        rows[0].set(f"{snap.battery_soc_percent:.2f} %", "truth")
        rows[1].set(f"{snap.solar_power_w:.1f} W / {snap.consumed_power_w:.1f} W", "amber")
        rows[2].set(f"{snap.temperature_c:.1f} °C", "text")
        rows[3].set("Sunlight" if snap.in_sunlight else "Eclipse", "amber" if snap.in_sunlight else "text2")
        fw = engine.firmware
        rows = self.layer_cards["firmware"].rows
        rows[0].set(fw.mode.value, "warning" if fw.mode.value == "SAFE" else "blue")
        rows[1].set("HUNG" if fw.hung else fw.stage.label, "error" if fw.hung else "text")
        rows[2].set(f"{fw.telemetry_sent} sent · every {fw.sampling_period_s:g} s", "text")
        rows[3].set("NOT KICKED" if fw.hung else f"OK · {snap.obc_reset_count} resets", "error" if fw.hung else "success")
        twin = engine.twin
        rows = self.layer_cards["twin"].rows
        if engine.architecture is ArchitectureMode.DIGITAL_TWIN:
            rows[0].set("In the data path", "twin")
            status = twin.sync.status(now).value.split(" —")[0]
            rows[1].set(status, "twin" if status == "Synchronized" else "warning")
            if twin.estimate:
                rows[2].set(f"{twin.estimate.soc_percent:.2f} ± {twin.estimate.soc_uncertainty_percent:.1f} %", "twin")
            else:
                rows[2].set("waiting for telemetry", "text3")
            prediction = twin.last_prediction
            rows[3].set(f"{prediction.min_soc:.1f} %" if prediction else "—", "violet")
        else:
            rows[0].set("Bypassed (Traditional)", "text3")
            rows[1].set("idle", "text3")
            rows[2].set("no model in the loop", "text3")
            rows[3].set("unavailable", "text3")
        ground = engine.ground
        rows = self.layer_cards["software"].rows
        rows[0].set(f"Connected {ground.session.session_id}" if ground.session.connected else "Disconnected",
                    "success" if ground.session.connected else "warning")
        age = ground.data_age(now)
        fresh = ground.is_fresh(now)
        rows[1].set("none yet" if age is None else f"{age:.0f} s old" + ("" if fresh else " (stale)"),
                    "text3" if age is None else ("blue" if fresh else "amber"))
        records = list(ground.commands.records.values())
        reconciled = sum(1 for r in records if "RECONCILED" in r.stages)
        rows[2].set(f"{len(records)} sent · {reconciled} reconciled" if records else "none", "violet" if records else "text3")
        alerts = len(ground.alerts.active)
        rows[3].set(str(alerts) if alerts else "none", "warning" if alerts else "success")

    def _refresh_sparks(self) -> None:
        engine = self.app.engine
        truth = list(engine.truth_history)[-1800::10]
        cards = self.layer_cards
        cards["hardware"].spark.set([s.battery_soc_percent for s in truth])
        cards["hardware"].spark_value.configure(text=f"{engine.truth_history[-1].battery_soc_percent:.2f} %")
        m = engine.firmware.measurements.get("BATT_SOC")
        if m is not None and m.value is not None and (not self._fw_soc or self._fw_soc[-1][0] != m.sampled_at):
            self._fw_soc.append((m.sampled_at, m.value))
        cards["firmware"].spark.set([v for _, v in self._fw_soc])
        cards["firmware"].spark_value.configure(text=f"{self._fw_soc[-1][1]:.2f} %" if self._fw_soc else "")
        if engine.architecture is ArchitectureMode.DIGITAL_TWIN:
            twin_hist = list(engine.twin.history)[-1800::10]
            cards["twin"].spark.set([h[2] for h in twin_hist], token="twin")
            est = engine.twin.estimate
            cards["twin"].spark_value.configure(text=f"{est.soc_percent:.2f} %" if est else "")
        else:
            cards["twin"].spark.set([], token="text3")
            cards["twin"].spark_value.configure(text="bypassed")
        ground_hist = list(engine.ground.history)[-180:]
        cards["software"].spark.set([h[2] for h in ground_hist])
        last = next((h[2] for h in reversed(ground_hist) if h[2] is not None), None)
        cards["software"].spark_value.configure(text="" if last is None else f"{last:.2f} %")


__all__ = ["Dashboard", "ArchitectureCanvas", "fmt"]
