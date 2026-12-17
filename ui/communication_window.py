"""Communication Explorer — the interface between the satellite and the ground.

Shows every frame on the simulated radio link: when it was sent, how long it
travelled, whether it was lost, corrupted, duplicated or reordered, and what
the receiver decided (ACCEPTED, GAP_DETECTED, OUT_OF_ORDER, DUPLICATE,
CORRUPTED, INVALID). Students can open any frame and see its JSON, its byte
layout, its hex dump and the CRC check.

The protocol is the *CubeTwin Teaching Protocol* (CTP), deliberately simple
and readable. It is **not** CCSDS and must not be mistaken for a flight
protocol.
"""

from __future__ import annotations

import json
import math
import struct
import tkinter as tk
from tkinter import ttk
from typing import Optional

from communication.link_channel import PacketTrace
from communication.protocol import (HEADER_SIZE, PROTOCOL_NAME, crc16_ccitt, describe_frame_layout, hex_dump)
from simulation.simulation_clock import format_sim_time
from ui.fast_canvas import FastCanvas
from ui.components import (Card, KeyValueGrid, ReadOnlyText, ScrollFrame, Segmented, Table, Tooltip, grid_columns,
                           labeled_scale)
from ui.premium import Switch
from ui.theme import blend
from ui.workspace import WorkspaceWindow

VERDICT_TOKEN = {"ACCEPTED": "success", "GAP_DETECTED": "amber", "OUT_OF_ORDER": "amber", "DUPLICATE": "text2",
                 "CORRUPTED": "error", "INVALID": "error"}
KIND_TOKEN = {"TELEMETRY": "blue", "COMMAND": "violet", "ACK": "twin"}
FRAME_FIELDS = (("SYNC", 2, "text2"), ("VER", 1, "text3"), ("TYPE", 1, "violet"), ("SRC", 1, "text3"),
                ("DST", 1, "text3"), ("SEQUENCE", 4, "amber"), ("TIMESTAMP", 8, "twin"), ("LEN", 2, "text3"),
                ("PAYLOAD (JSON)", 18, "blue"), ("CRC", 2, "success"))


def trace_label(trace: PacketTrace) -> str:
    if trace.kind == "TELEMETRY":
        return f"TM {trace.sequence}"
    if trace.kind == "ACK":
        return "ACK " + (trace.command_id or str(trace.sequence))[-4:]
    return (trace.command_id or f"CMD {trace.sequence}")[-8:]


class LinkCanvas(FastCanvas):
    """Satellite ↔ ground with packets travelling on two lanes."""

    def __init__(self, parent: tk.Misc, window: "CommunicationWindow") -> None:
        super().__init__(parent, height=window.theme.px(270), highlightthickness=0, bd=0, bg=window.theme.c("panel"))
        self.window, self.theme = window, window.theme
        self.visuals: dict[tuple[str, int], dict] = {}
        self.seen: set[tuple[str, int]] = set()
        self.primed = False
        self.clock = 0.0
        self._drawn = False
        self.bind("<Configure>", lambda e: self.draw())

    @property
    def engine(self):
        return self.window.engine

    def geometry_(self) -> tuple[float, float, float, float, float]:
        w, h = max(self.winfo_width(), 400), max(self.winfo_height(), 200)
        return w, h, 96, w - 96, h

    def draw(self) -> None:
        self._drawn = True
        theme, p = self.theme, self.theme.p
        self.delete("static")
        w, h, sx, gx, _ = self.geometry_()
        panel = p.panel
        self.down_y, self.up_y = h * 0.36, h * 0.70
        # lanes
        for y, label, token in ((self.down_y, "DOWNLINK  ·  telemetry & acknowledgements", "blue"),
                                (self.up_y, "UPLINK  ·  commands", "violet")):
            color = theme.c(token)
            self.create_line(sx + 46, y, gx - 46, y, fill=blend(color, panel, 0.22), width=10, capstyle="round",
                             tags=("static",))
            self.create_line(sx + 46, y, gx - 46, y, fill=blend(color, panel, 0.5), width=1, dash=(4, 6),
                             tags=("static", "lane"))
            self.create_text((sx + gx) / 2, y - 19, text=label, fill=p.text3, font=theme.font("caption_bold"),
                             tags=("static",))
        # satellite (left)
        cx, cy = sx - 30, h * 0.53
        self.create_rectangle(cx - 16, cy - 26, cx + 16, cy + 26, fill=blend(p.amber, panel, 0.18), outline=p.amber,
                              width=1.5, tags=("static",))
        for side in (-1, 1):
            x0 = cx + side * 20
            self.create_rectangle(min(x0, x0 + side * 30), cy - 14, max(x0, x0 + side * 30), cy + 14,
                                  fill=blend(p.blue, panel, 0.35), outline=p.blue, tags=("static",))
        self.create_line(cx, cy - 26, cx, cy - 44, fill=p.text2, width=2, tags=("static",))
        self.create_oval(cx - 3, cy - 47, cx + 3, cy - 41, fill=p.text2, outline="", tags=("static",))
        self.create_text(cx, cy + 44, text="SATELLITE", fill=p.text, font=theme.font("caption_bold"), tags=("static",))
        self.create_text(cx, cy + 59, text="firmware", fill=p.text3, font=theme.font("caption"), tags=("static",))
        self.sat_antenna = (cx, cy - 44)
        # ground station (right): dish
        gx0, gy = gx + 30, h * 0.53
        self.create_arc(gx0 - 26, gy - 30, gx0 + 26, gy + 18, start=200, extent=140, style="chord",
                        fill=blend(p.success, panel, 0.2), outline=p.success, width=1.5, tags=("static",))
        self.create_line(gx0, gy + 8, gx0, gy + 30, fill=p.text2, width=3, tags=("static",))
        self.create_line(gx0 - 14, gy + 30, gx0 + 14, gy + 30, fill=p.text2, width=3, tags=("static",))
        self.create_line(gx0, gy - 6, gx0 - 10, gy - 24, fill=p.text2, width=2, tags=("static",))
        self.create_text(gx0, gy + 44, text="GROUND STATION", fill=p.text, font=theme.font("caption_bold"),
                         tags=("static",))
        self.create_text(gx0, gy + 59, text="receiver + application", fill=p.text3, font=theme.font("caption"),
                         tags=("static",))
        self.ground_antenna = (gx0 - 10, gy - 24)
        self.tag_lower("static")
        for visual in self.visuals.values():
            if "down" in visual:  # packets follow their lane; emission rings keep their position
                visual["y"] = self.down_y if visual["down"] else self.up_y

    def _new_visual(self, trace: PacketTrace, down: bool) -> None:
        theme, p = self.theme, self.theme.p
        color = theme.c(KIND_TOKEN.get(trace.kind, "blue"))
        panel = p.panel
        text = trace_label(trace)
        font = theme.font("caption_bold")
        width = font.measure(text) + 18
        outline = p.error if trace.corrupted else color
        shape = self.create_rectangle(0, 0, width, 20, fill=blend(color, panel, 0.25), outline=outline,
                                      width=2 if trace.corrupted else 1)
        label = self.create_text(0, 0, text=text, fill=p.text, font=font)
        slow = self.window.app.slow_motion
        sim_latency = (trace.deliver_at - trace.sent_at) if trace.deliver_at is not None else 0.5
        speed = max(1.0, self.window.app.engine.settings.speed)
        duration = max(2.4 if slow else 1.1, min(4.0, sim_latency / speed))
        self.visuals[(("D" if down else "U"), trace.trace_id)] = {
            "trace": trace, "down": down, "y": self.down_y if down else self.up_y, "shape": shape, "label": label,
            "w": width, "t": 0.0, "duration": duration, "end": None, "extra": [],
            "offset": 9 if trace.duplicate_copy else 0}
        self._emit(down)

    def _emit(self, down: bool) -> None:
        x, y = self.sat_antenna if down else self.ground_antenna
        color = self.theme.c("blue" if down else "violet")
        for i in range(2):
            r = 6 + i * 6
            ring = self.create_oval(x - r, y - r, x + r, y + r, outline=color, width=1.5)
            self.visuals[("R", id(ring))] = {"ring": ring, "t": -i * 0.15, "x": x, "y": y, "color": color}

    def poll(self) -> None:
        if not self._drawn:  # frames can arrive before the first <Configure> (seen with Tk 9)
            self.draw()
        engine = self.engine
        recent = [(t, True) for t in list(engine.downlink.traces)[-30:]] + \
                 [(t, False) for t in list(engine.uplink.traces)[-30:]]
        if not self.primed:
            self.seen = {(("D" if d else "U"), t.trace_id) for t, d in recent}
            self.primed = True
            return
        active = sum(1 for k in self.visuals if k[0] in "DU")
        for trace, down in sorted(recent, key=lambda x: x[0].sent_at):
            key = (("D" if down else "U"), trace.trace_id)
            if key in self.seen:
                continue
            self.seen.add(key)
            if active >= 16:
                continue  # very high speed: show a readable subset
            active += 1
            self._new_visual(trace, down)
        if len(self.seen) > 4000:
            self.seen = {k for k in self.seen if k in self.visuals} | {
                (("D" if d else "U"), t.trace_id) for t, d in recent}

    def reset(self) -> None:
        for visual in self.visuals.values():
            for key in ("shape", "label", "ring"):
                if key in visual:
                    self.delete(visual[key])
            for item in visual.get("extra", []):
                self.delete(item)
        self.visuals.clear()
        self.seen.clear()
        self.primed = False

    def animate(self, dt: float) -> None:
        theme, p = self.theme, self.theme.p
        self.clock += dt
        w, h, sx, gx, _ = self.geometry_()
        x0, x1 = sx + 46, gx - 46
        link_up = self.engine.downlink.faults.connected
        self.delete("nolink")
        if not link_up:
            mid = (x0 + x1) / 2
            pulse = 0.5 + 0.5 * math.sin(self.clock * 4)
            color = blend(p.error, p.panel, 0.5 + 0.5 * pulse)
            self.create_line(mid, self.down_y - 26, mid, self.up_y + 26, fill=color, width=3, dash=(6, 4),
                             tags=("nolink",))
            self.create_text(mid, self.up_y + 40, text="✕  NO CONTACT — link disconnected", fill=p.error,
                             font=theme.font("caption_bold"), tags=("nolink",))
        self.itemconfigure("lane", dashoffset=int(-self.clock * 20) % 10)
        for key, v in list(self.visuals.items()):
            if key[0] == "R":
                v["t"] += dt / 0.7
                if v["t"] >= 1:
                    self.delete(v["ring"])
                    del self.visuals[key]
                elif v["t"] > 0:
                    r = 6 + 30 * v["t"]
                    self.coords(v["ring"], v["x"] - r, v["y"] - r, v["x"] + r, v["y"] + r)
                    self.itemconfigure(v["ring"], outline=blend(v["color"], p.panel, 1 - v["t"]))
                continue
            trace: PacketTrace = v["trace"]
            if v["end"] is None:
                v["t"] += dt / v["duration"]
                limit = 0.5 if trace.fate in ("DROPPED", "LINK_DOWN") else (1.0 if trace.fate == "DELIVERED" else 0.94)
                if trace.reordered and trace.fate == "IN_FLIGHT":
                    limit = 0.8  # held back in the channel: arrives after later frames
                if v["t"] >= limit:
                    v["t"] = limit
                    if trace.fate != "IN_FLIGHT" and limit in (0.5, 1.0):
                        v["end"] = 0.0
                        self._finish(v)
                frac = v["t"]
                if trace.corrupted and frac > 0.45 and not v.get("flash"):
                    v["flash"] = True
                    xm = x0 + (x1 - x0) * frac if v["down"] else x1 - (x1 - x0) * frac
                    v["extra"].append(self.create_text(xm, v["y"] - 24, text="⚡ bit flip", fill=p.error,
                                                       font=theme.font("caption_bold")))
            else:
                v["end"] += dt
                fade = min(1.0, v["end"] / 1.3)
                for item in v["extra"]:
                    if self.type(item) == "text":
                        self.itemconfigure(item, fill=blend(self.itemcget(item, "fill") or p.text, p.panel, 1 - fade * 0.08))
                if v["end"] > 1.3:
                    self.delete(v["shape"], v["label"], *v["extra"])
                    del self.visuals[key]
                    continue
                self.itemconfigure(v["shape"], fill=blend(theme.c(KIND_TOKEN.get(trace.kind, "blue")), p.panel,
                                                          0.25 * (1 - fade)))
            frac = v["t"]
            x = x0 + (x1 - x0) * frac if v["down"] else x1 - (x1 - x0) * frac
            y = v["y"] + v["offset"]
            half = v["w"] / 2
            self.coords(v["shape"], x - half, y - 10, x + half, y + 10)
            self.coords(v["label"], x, y)

    def _finish(self, v: dict) -> None:
        theme, p = self.theme, self.theme.p
        trace: PacketTrace = v["trace"]
        w, h, sx, gx, _ = self.geometry_()
        x0, x1 = sx + 46, gx - 46
        if trace.fate in ("DROPPED", "LINK_DOWN"):
            x = x0 + (x1 - x0) * 0.5
            v["extra"].append(self.create_text(x, v["y"] + v["offset"] + 22, text="✕ " + (
                "lost" if trace.fate == "DROPPED" else "no contact"), fill=p.error, font=theme.font("caption_bold")))
            self.itemconfigure(v["shape"], outline=p.error, dash=(3, 2))
        else:
            verdict = trace.receiver_verdict or "DELIVERED"
            token = VERDICT_TOKEN.get(verdict, "success")
            x = x1 - 6 if v["down"] else x0 + 6
            anchor = "e" if v["down"] else "w"
            v["extra"].append(self.create_text(x, v["y"] + v["offset"] + 22, text=verdict.replace("_", " "),
                                               anchor=anchor, fill=theme.c(token), font=theme.font("caption_bold")))


class CommunicationWindow(WorkspaceWindow):
    key = "communication"
    number = "⇅"
    title_text = "Communication Explorer"
    subtitle = ("The interface between layers: frames, sequence numbers, CRC, latency, loss, corruption, duplicates, "
                "reordering and the receiver's decisions — on a simulated radio link.")
    accent = "violet"
    groups = ("COMMUNICATION",)

    @property
    def engine(self):
        return self.app.engine

    def build(self, parent: ttk.Frame) -> None:
        theme = self.theme
        self.notice(parent, f"{PROTOCOL_NAME}: a readable teaching protocol (sync · header · JSON payload · CRC-16). "
                            "It is not CCSDS and not a flight protocol. The radio link is simulated.",
                    "violet", "NOT CCSDS").pack(fill="x", pady=(0, theme.pad(1.25)))
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, ttk.Frame] = {}
        for key, label in (("link", "Live link"), ("inspector", "Packet inspector"),
                           ("sequence", "Sequence diagram"), ("protocol", "Frame format & CRC lab")):
            frame = ttk.Frame(self.notebook, style="App.TFrame", padding=(0, theme.pad(1.5), 0, 0))
            self.notebook.add(frame, text=label)
            self.tabs[key] = frame
        self._build_link(self.tabs["link"])
        self._build_inspector(self.tabs["inspector"])
        self._build_sequence(self.tabs["sequence"])
        self._build_protocol(self.tabs["protocol"])
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh())

    # ---------------------------------------------------------- live link
    def _build_link(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Frame(paned, style="App.TFrame")
        paned.add(left, weight=3)
        card = Card(left, theme, title="Radio link", overline="Every frame, in real time",
                    subtitle="Packets move with their simulated latency (stretched so you can follow them at high "
                             "speed). The receiver's verdict appears where the frame lands.")
        card.pack(fill="both", expand=True)
        self.link = LinkCanvas(card.body, self)
        self.link.pack(fill="both", expand=True)
        stats = ttk.Frame(left, style="App.TFrame")
        stats.pack(fill="x", pady=(theme.pad(1.25), 0))
        grid_columns(stats, 2)
        down = Card(stats, theme, title="Downlink statistics", overline="satellite → ground", padding=1.5)
        down.grid(row=0, column=0, sticky="nsew", padx=(0, theme.pad(1)))
        self.down_grid = KeyValueGrid(down.body, theme, key_width=16, mono_values=True)
        self.down_grid.pack(fill="x")
        recv = Card(stats, theme, title="Ground receiver decisions", overline="FrameReceiver + SequenceTracker",
                    padding=1.5)
        recv.grid(row=0, column=1, sticky="nsew")
        self.recv_grid = KeyValueGrid(recv.body, theme, key_width=16, mono_values=True)
        self.recv_grid.pack(fill="x")
        scroll = ScrollFrame(paned, theme)
        paned.add(scroll, weight=2)
        controls = scroll.interior
        faults = Card(controls, theme, title="Link conditions", overline="Fault injection",
                      subtitle="Applied to both directions. Watch the receiver's decisions and the Digital Twin's "
                               "synchronization react.")
        faults.pack(fill="x", padx=(theme.pad(1.25), 0))
        self.connected = tk.BooleanVar(value=True)
        Switch(faults.body, theme, "Link connected (in contact)", self.connected,
               lambda: self.engine.faults.set_link_connected(self.connected.get()), token="success").pack(
            anchor="w", pady=(0, theme.pad(1)))
        f = self.engine.downlink.faults
        self.sliders = {
            "latency_s": labeled_scale(faults.body, theme, "Latency", "s", 0, 10, f.latency_s,
                                       lambda v: self._set("latency_s", v), 0.1, 1)[1],
            "loss_probability": labeled_scale(faults.body, theme, "Packet loss", "%", 0, 100, 100 * f.loss_probability,
                                              lambda v: self._set("loss_probability", v / 100), 1)[1],
            "corruption_probability": labeled_scale(faults.body, theme, "Bit corruption", "%", 0, 100,
                                                    100 * f.corruption_probability,
                                                    lambda v: self._set("corruption_probability", v / 100), 1)[1],
            "duplicate_probability": labeled_scale(faults.body, theme, "Duplication", "%", 0, 100,
                                                   100 * f.duplicate_probability,
                                                   lambda v: self._set("duplicate_probability", v / 100), 1)[1],
            "reorder_probability": labeled_scale(faults.body, theme, "Reordering", "%", 0, 100,
                                                 100 * f.reorder_probability,
                                                 lambda v: self._set("reorder_probability", v / 100), 1)[1],
        }
        ttk.Button(faults.body, text="Restore a perfect link", command=self._clear_link).pack(anchor="w",
                                                                                            pady=(theme.pad(0.5), 0))
        transport = Card(controls, theme, title="Transport", overline="communication/transport.py",
                         subtitle="Frames can travel through an in-process queue or through a real TCP socket on "
                                  "127.0.0.1 — the protocol is the same, only the carrier changes. Nothing leaves "
                                  "this computer.")
        transport.pack(fill="x", padx=(theme.pad(1.25), 0), pady=(theme.pad(1.25), 0))
        self.transport_seg = Segmented(transport.body, theme, [("in_process", "In-process queue"),
                                                               ("socket", "Localhost socket")],
                                       self._set_transport, self.engine.settings.transport, surface="CardFlat")
        self.transport_seg.pack(anchor="w")
        self.transport_note = ttk.Label(transport.body, text="", style="Card.Caption.TLabel", wraplength=340,
                                        justify="left")
        self.transport_note.pack(anchor="w", pady=(theme.pad(0.75), 0))

    def _set(self, name: str, value: float) -> None:
        self.engine.faults.set_link_parameter(name, value)

    def _clear_link(self) -> None:
        self.engine.faults.set_link_connected(True)
        self.connected.set(True)
        for name in ("loss_probability", "corruption_probability", "duplicate_probability", "reorder_probability"):
            self.engine.faults.set_link_parameter(name, 0.0)
            self.sliders[name].set(0)
        self.engine.faults.set_link_parameter("latency_s", 0.5)
        self.sliders["latency_s"].set(0.5)

    def _set_transport(self, kind: str) -> None:
        try:
            self.engine.set_transport(kind)
        except OSError as exc:
            self.transport_note.configure(text=f"Could not open the local socket: {exc}. Staying in-process.",
                                          style="Card.Error.TLabel")
            self.engine.set_transport("in_process")
            self.transport_seg.set("in_process")

    def _refresh_link(self) -> None:
        engine = self.engine
        s = engine.downlink.stats
        u = engine.uplink.stats
        self.down_grid.set([("Frames sent", str(s.sent)), ("Delivered", str(s.delivered)),
                            ("Lost", str(s.dropped)), ("No-contact drops", str(s.link_down_drops)),
                            ("Corrupted in transit", str(s.corrupted)), ("Duplicated", str(s.duplicated)),
                            ("Reordered", str(s.reordered)), ("Bytes sent", f"{s.bytes_sent:,}"),
                            ("Uplink sent / delivered", f"{u.sent} / {u.delivered}")])
        receiver = engine.ground_receiver
        counts = receiver.counts
        tracker = receiver.tracker
        self.recv_grid.set([(v.replace("_", " ").title(), str(counts.get(v, 0))) for v in VERDICT_TOKEN]
                           + [("Highest sequence", "—" if tracker.highest is None else str(tracker.highest)),
                              ("Missing (gaps)", str(tracker.missing_total))])
        self.connected.set(engine.downlink.faults.connected) if self.connected.get() != engine.downlink.faults.connected else None
        self.transport_note.configure(text="Active: " + engine.downlink.transport.description,
                                      style="Card.Caption.TLabel")

    # --------------------------------------------------------- inspector
    def _build_inspector(self, tab: ttk.Frame) -> None:
        theme = self.theme
        paned = ttk.PanedWindow(tab, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = Card(paned, theme, title="Recent frames", overline="Both directions · newest first")
        paned.add(left, weight=3)
        self.trace_table = Table(left.body, theme, [
            ("dir", "Dir", 46, "w"), ("kind", "Kind", 86, "w"), ("ref", "Seq / id", 90, "w"),
            ("sent", "Sent", 70, "e"), ("arrived", "Arrived", 70, "e"), ("fate", "Fate", 92, "w"),
            ("flags", "Flags", 130, "w"), ("verdict", "Receiver", 110, "w")], height=18,
            on_select=self._trace_selected)
        self.trace_table.pack(fill="both", expand=True)
        right_scroll = ScrollFrame(paned, theme)
        paned.add(right_scroll, weight=3)
        right = right_scroll.interior
        head = Card(right, theme, title="Select a frame", overline="Frame inspector")
        head.pack(fill="x", padx=(theme.pad(1.25), 0))
        self.frame_title = head.title_label
        self.frame_grid = KeyValueGrid(head.body, theme, key_width=16, mono_values=True)
        self.frame_grid.pack(fill="x")
        layout = Card(right, theme, title="Byte layout", overline="describe_frame_layout()")
        layout.pack(fill="x", padx=(theme.pad(1.25), 0), pady=(theme.pad(1.25), 0))
        self.layout_table = Table(layout.body, theme, [("field", "Field", 130, "w"), ("off", "Offset", 60, "e"),
                                                       ("size", "Bytes", 60, "e"), ("hex", "Hex", 280, "w")], height=10)
        self.layout_table.pack(fill="x")
        views = Card(right, theme, title="Contents", overline="JSON view and hex dump")
        views.pack(fill="both", expand=True, padx=(theme.pad(1.25), 0), pady=(theme.pad(1.25), 0))
        self.view_seg = Segmented(views.body, theme, [("json", "JSON"), ("hex", "Hex dump")],
                                  lambda v: self._show_contents(), "json", surface="CardFlat")
        self.view_seg.pack(anchor="w", pady=(0, theme.pad(1)))
        self.contents = ReadOnlyText(views.body, theme, mono=True, height=16, wrap="none")
        self.contents.pack(fill="both", expand=True)
        self._selected_trace: Optional[PacketTrace] = None
        self._trace_index: dict[str, PacketTrace] = {}

    def _all_traces(self) -> list[tuple[PacketTrace, str]]:
        engine = self.engine
        items = [(t, "↓") for t in engine.downlink.traces] + [(t, "↑") for t in engine.uplink.traces]
        return sorted(items, key=lambda x: (x[0].sent_at, x[0].trace_id), reverse=True)

    def _refresh_inspector(self) -> None:
        rows, iids = [], []
        self._trace_index.clear()
        for trace, arrow in self._all_traces()[:250]:
            flags = [name for name, on in (("corrupted", trace.corrupted), ("duplicate", trace.duplicate_copy),
                                           ("reordered", trace.reordered)) if on]
            verdict = trace.receiver_verdict
            tags = ("error",) if trace.fate in ("DROPPED", "LINK_DOWN") or verdict in ("CORRUPTED", "INVALID") else (
                ("warning",) if flags or verdict in ("GAP_DETECTED", "OUT_OF_ORDER", "DUPLICATE") else ())
            iid = f"{arrow}{trace.trace_id}"
            self._trace_index[iid] = trace
            rows.append(((arrow, trace.kind, trace.command_id or str(trace.sequence), f"{trace.sent_at:.1f}",
                          "—" if trace.delivered_at is None else f"{trace.delivered_at:.1f}", trace.fate,
                          ", ".join(flags) or "—", verdict or "—"), tags))
            iids.append(iid)
        self.trace_table.set_rows(rows, iids)

    def _trace_selected(self, iid: str) -> None:
        trace = self._trace_index.get(iid)
        if trace is None:
            return
        self._selected_trace = trace
        frame = trace.frame
        crc_ok = None
        received_crc = computed = None
        if len(frame) >= HEADER_SIZE + 2:
            (received_crc,) = struct.unpack(">H", frame[-2:])
            computed = crc16_ccitt(frame[2:-2])
            crc_ok = received_crc == computed
        if self.frame_title is not None:
            self.frame_title.configure(text=f"{trace.kind} · {trace.command_id or 'sequence ' + str(trace.sequence)}")
        rows = [("Direction", trace.direction), ("Sent / arrived", f"{format_sim_time(trace.sent_at)}  →  " + (
            format_sim_time(trace.delivered_at) if trace.delivered_at is not None else "—")),
                ("Fate", trace.fate), ("Receiver verdict", trace.receiver_verdict or "—"),
                ("Frame size", f"{len(frame)} bytes ({HEADER_SIZE} header + payload + 2 CRC)")]
        if crc_ok is not None:
            rows.append(("CRC-16 check", f"received 0x{received_crc:04X} · computed 0x{computed:04X} → "
                                         + ("✓ match" if crc_ok else "✕ MISMATCH — frame rejected")))
        if trace.notes:
            rows.append(("Channel notes", "; ".join(trace.notes)))
        self.frame_grid.set(rows)
        self.layout_table.set_rows([((name, str(offset), str(size), shown), ()) for name, offset, size, shown in
                                    describe_frame_layout(frame)])
        self._show_contents()

    def _show_contents(self) -> None:
        trace = self._selected_trace
        if trace is None:
            return
        if self.view_seg.value == "hex":
            self.contents.set_text(hex_dump(trace.frame))
        else:
            self.contents.set_text(json.dumps(trace.packet.to_display_dict(), indent=2, default=str))

    # ---------------------------------------------------- sequence diagram
    def _build_sequence(self, tab: ttk.Frame) -> None:
        theme = self.theme
        card = Card(tab, theme, title="Sequence diagram", overline="Last frames, time flows downward",
                    subtitle="Each arrow is one frame. Slope = latency. ✕ = lost, red = corrupted (rejected by CRC), "
                             "dashed = duplicate copy, amber = delayed/reordered.")
        card.pack(fill="both", expand=True)
        self.seq_canvas = tk.Canvas(card.body, bg=theme.c("panel"), highlightthickness=0, bd=0, height=theme.px(420))
        self.seq_canvas.pack(fill="both", expand=True)

    def _refresh_sequence(self) -> None:
        c, theme, p = self.seq_canvas, self.theme, self.theme.p
        c.delete("all")
        w, h = max(c.winfo_width(), 400), max(c.winfo_height(), 300)
        xs, xg = w * 0.16, w * 0.84
        top, bottom = 42, h - 16
        for x, name in ((xs, "SATELLITE (firmware)"), (xg, "GROUND STATION")):
            c.create_text(x, 16, text=name, fill=p.text, font=theme.font("caption_bold"))
            c.create_line(x, 28, x, bottom, fill=p.border_strong, width=2, dash=(2, 3))
        traces = [t for t, _ in self._all_traces()[:26]]
        if not traces:
            c.create_text(w / 2, h / 2, text="Start the simulation to see frames.", fill=p.text3,
                          font=theme.font("small"))
            return
        t0 = min(t.sent_at for t in traces)
        t1 = max([t.delivered_at or t.sent_at for t in traces] + [self.engine.time_s])
        span = max(1.0, t1 - t0)

        def y(time_s: float) -> float:
            return top + (bottom - top) * (time_s - t0) / span

        for trace in sorted(traces, key=lambda t: t.sent_at):
            down = trace.direction.upper().startswith("DOWN") or trace.kind in ("TELEMETRY", "ACK")
            a, b = (xs, xg) if down else (xg, xs)
            color = theme.c(KIND_TOKEN.get(trace.kind, "blue"))
            if trace.corrupted:
                color = p.error
            elif trace.reordered:
                color = p.amber
            ya = y(trace.sent_at)
            dash = (5, 3) if trace.duplicate_copy else ()
            if trace.fate in ("DROPPED", "LINK_DOWN"):
                mx = (a + b) / 2
                yb = ya + 18
                c.create_line(a, ya, mx, yb, fill=color, width=2, dash=dash)
                c.create_text(mx, yb, text="✕", fill=p.error, font=theme.font("body_bold"))
            else:
                arrival = trace.delivered_at if trace.delivered_at is not None else self.engine.time_s
                c.create_line(a, ya, b, y(arrival), fill=color, width=2, dash=dash, arrow="last" if trace.delivered_at
                              is not None else "none", arrowshape=(9, 10, 4))
            c.create_text(a + (12 if down else -12), ya - 8, text=trace_label(trace), anchor="w" if down else "e",
                          fill=p.text2, font=theme.font("caption"))
            if trace.receiver_verdict:
                c.create_text(b + (10 if down else -10), y(trace.delivered_at or trace.sent_at),
                              text=trace.receiver_verdict.replace("_", " "), anchor="w" if down else "e",
                              fill=theme.c(VERDICT_TOKEN.get(trace.receiver_verdict, "text2")),
                              font=theme.font("caption_bold"))
        c.create_text(8, bottom, text=f"SIM {format_sim_time(t1)}", anchor="sw", fill=p.text3,
                      font=theme.font("caption"))
        c.create_text(8, top, text=f"SIM {format_sim_time(t0)}", anchor="nw", fill=p.text3, font=theme.font("caption"))

    # ------------------------------------------------------- protocol tab
    def _build_protocol(self, tab: ttk.Frame) -> None:
        theme = self.theme
        scroll = ScrollFrame(tab, theme)
        scroll.pack(fill="both", expand=True)
        body = scroll.interior
        fmt_card = Card(body, theme, title="CTP frame format", overline="communication/protocol.py › encode_frame",
                        subtitle="Big-endian header packed with struct '>2sBBBBIdH' (20 bytes), a compact JSON payload, "
                                 "then CRC-16/CCITT-FALSE over everything after the sync marker.")
        fmt_card.pack(fill="x")
        self.format_canvas = tk.Canvas(fmt_card.body, height=theme.px(92), bg=theme.c("panel"), highlightthickness=0, bd=0)
        self.format_canvas.pack(fill="x")
        self.format_canvas.bind("<Configure>", lambda e: self._draw_format())
        why = ttk.Frame(fmt_card.body, style="CardFlat.TFrame")
        why.pack(fill="x", pady=(theme.pad(1), 0))
        grid_columns(why, 3)
        for i, (title, text) in enumerate((
                ("Sequence numbers", "Every frame is numbered. The receiver detects gaps (lost frames), duplicates "
                                     "(same number twice) and out-of-order arrival."),
                ("CRC-16", "A checksum over the frame. Any flipped bit changes it, so a corrupted frame is rejected "
                           "instead of being trusted."),
                ("Timestamps", "The on-board sample time travels with the data, so the ground and the twin know how "
                               "old each value is."))):
            box = ttk.Frame(why, style="CardFlat.TFrame")
            box.grid(row=0, column=i, sticky="nsew", padx=(0, theme.pad(1)))
            ttk.Label(box, text=title, style="Card.SmallStrong.TLabel").pack(anchor="w")
            ttk.Label(box, text=text, style="Card.Caption.TLabel", wraplength=300, justify="left").pack(anchor="w")
        lab = Card(body, theme, title="CRC lab", overline="Try it",
                   subtitle="Type any text: its CRC-16 is computed with the same function the link uses. Flip one bit "
                            "and watch the checksum change completely.")
        lab.pack(fill="x", pady=(theme.pad(1.25), 0))
        row = ttk.Frame(lab.body, style="CardFlat.TFrame")
        row.pack(fill="x")
        self.crc_input = tk.StringVar(value='{"BATT_SOC": 74.9}')
        entry = ttk.Entry(row, textvariable=self.crc_input, width=48, font=theme.font("mono"))
        entry.pack(side="left", fill="x", expand=True)
        Tooltip(entry, theme, "The text is only measured — never executed.")
        self.bit_index = tk.IntVar(value=-1)
        ttk.Button(row, text="Flip a bit", command=self._flip_bit).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="Reset", style="Ghost.TButton", command=lambda: self.bit_index.set(-1) or self._crc()).pack(
            side="left")
        self.crc_grid = KeyValueGrid(lab.body, theme, key_width=18, mono_values=True)
        self.crc_grid.pack(fill="x", pady=(theme.pad(1), 0))
        self.crc_input.trace_add("write", lambda *a: self._crc())
        self._crc()

    def _draw_format(self) -> None:
        c, theme, p = self.format_canvas, self.theme, self.theme.p
        c.delete("all")
        w = max(c.winfo_width(), 400)
        total = sum(size for _, size, _ in FRAME_FIELDS)
        x = 4.0
        unit = (w - 8) / total
        for name, size, token in FRAME_FIELDS:
            width = size * unit
            color = theme.c(token)
            c.create_rectangle(x, 14, x + width - 2, 54, fill=blend(color, p.panel, 0.2), outline=color)
            label = name if theme.font("caption_bold").measure(name) < width - 6 else name[:3]
            c.create_text(x + width / 2, 34, text=label, fill=p.text, font=theme.font("caption_bold"))
            c.create_text(x + width / 2, 66, text="n" if name.startswith("PAYLOAD") else str(size), fill=p.text3,
                          font=theme.font("caption"))
            x += width
        c.create_text(4, 84, text="bytes", anchor="w", fill=p.text3, font=theme.font("caption"))
        c.create_text(w - 4, 84, text="CRC covers bytes 2 … n−2", anchor="e", fill=p.text3, font=theme.font("caption"))

    def _flip_bit(self) -> None:
        data = self.crc_input.get().encode("utf-8")
        if data:
            self.bit_index.set((self.bit_index.get() + 7) % (len(data) * 8))
        self._crc()

    def _crc(self) -> None:
        data = bytearray(self.crc_input.get().encode("utf-8"))
        original = crc16_ccitt(bytes(data))
        rows = [("Bytes", str(len(data))), ("CRC-16 (original)", f"0x{original:04X}")]
        bit = self.bit_index.get()
        if 0 <= bit < len(data) * 8:
            data[bit // 8] ^= 1 << (bit % 8)
            flipped = crc16_ccitt(bytes(data))
            rows += [("Flipped", f"bit {bit % 8} of byte {bit // 8}"), ("CRC-16 (corrupted)", f"0x{flipped:04X}"),
                     ("Receiver decision", "✕ mismatch → CORRUPTED, frame discarded" if flipped != original else
                      "match (would need a different error-detection code)")]
        self.crc_grid.set(rows)

    # -------------------------------------------------------------- hooks
    def refresh(self) -> None:
        tab = self.notebook.index("current")
        if tab == 0:
            self._refresh_link()
        elif tab == 1:
            self._refresh_inspector()
        elif tab == 2:
            self._refresh_sequence()

    def animate(self, dt: float) -> None:
        if self.notebook.index("current") == 0:
            self.link.poll()
            self.link.animate(dt)
        else:
            self.link.primed = False

    def on_reset(self) -> None:
        self.link.reset()

    def navigate(self, tab: Optional[str] = None, **_kw) -> None:
        if tab in self.tabs:
            self.notebook.select(self.tabs[tab])
