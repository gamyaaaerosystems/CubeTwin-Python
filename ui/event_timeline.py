"""Engineering Event Timeline — the shared runtime trace, made explorable.

Shows every event published on the engine's event bus with simulation time,
layer, module, function, reference and status. Students can filter by layer or
severity, select an event to see its inputs and outputs, and jump straight to
the source file and function that produced it.

In slow-motion learning mode new events are *revealed one by one* so the
sequence hardware → firmware → downlink → twin → software can be followed.
"""

from __future__ import annotations

import tkinter as tk
from collections import deque
from tkinter import ttk
from typing import TYPE_CHECKING, Callable, Optional

from simulation.event_bus import EngineeringEvent
from simulation.simulation_clock import format_sim_time
from ui.components import KeyValueGrid, Table
from ui.premium import Chip, Switch
from ui.theme import LAYER_COLOR, Theme

if TYPE_CHECKING:
    from ui.app import CubeTwinApp

GROUPS = (("HARDWARE", "Hardware"), ("FIRMWARE", "Firmware"), ("COMMUNICATION", "Communication"),
          ("TWIN", "Digital Twin"), ("SOFTWARE", "Application"), ("SIMULATION", "Simulation"))


class EventTimeline(ttk.Frame):
    """Filterable event table with an event inspector."""

    def __init__(self, parent: tk.Misc, app: "CubeTwinApp", height: int = 9, inspector: bool = True,
                 groups: Optional[tuple[str, ...]] = None, on_reveal: Optional[Callable[[EngineeringEvent], None]] = None) -> None:
        super().__init__(parent, style="CardFlat.TFrame")
        self.app, self.theme = app, app.theme
        theme: Theme = app.theme
        self.on_reveal = on_reveal
        self.fixed_groups = groups
        self.group_vars = {g: tk.BooleanVar(value=True) for g, _ in GROUPS}
        self.only_problems = tk.BooleanVar(value=False)
        self.autoscroll = tk.BooleanVar(value=True)
        self._events: dict[str, EngineeringEvent] = {}
        self._pending: deque[EngineeringEvent] = deque()
        self._last_id = 0
        self._serial = app.session_serial
        self._reveal_clock = 0.0
        self.revealed_count = 0
        if groups is None:
            bar = ttk.Frame(self, style="CardFlat.TFrame")
            bar.pack(fill="x", pady=(0, theme.pad(1)))
            for key, label in GROUPS:
                Chip(bar, theme, label, self.group_vars[key], self.rebuild, token=LAYER_COLOR.get(key, "blue")).pack(
                    side="left", padx=(0, theme.pad(0.75)))
            Switch(bar, theme, "Warnings & errors only", self.only_problems, self.rebuild, token="warning").pack(
                side="left", padx=(theme.pad(1.5), 0))
            Switch(bar, theme, "Follow", self.autoscroll, token="success").pack(side="right")
        body = ttk.Frame(self, style="CardFlat.TFrame")
        body.pack(fill="both", expand=True)
        self.table = Table(body, theme, [("time", "SIM time", 116, "w"), ("layer", "Layer", 104, "w"),
                                         ("event", "Event", 150, "w"), ("summary", "What happened", 380, "w"),
                                         ("where", "Module › function", 300, "w"), ("ref", "Ref", 80, "w")],
                           height=height, on_select=self._selected)
        for key, token in LAYER_COLOR.items():
            self.table.tree.tag_configure(f"layer_{key}", foreground=theme.c(token))
        self.table.tree.tag_configure("status_WARNING", foreground=theme.c("warning"))
        self.table.tree.tag_configure("status_ERROR", foreground=theme.c("error"))
        self.inspector: Optional[KeyValueGrid] = None
        if inspector:
            side = ttk.Frame(body, style="CardFlat.TFrame", padding=(theme.pad(1.5), 0, 0, 0), width=300)
            side.pack(side="right", fill="y")
            ttk.Label(side, text="EVENT INSPECTOR", style="Card.Overline.TLabel").pack(anchor="w")
            self.inspector = KeyValueGrid(side, theme, key_width=9, wrap=230)
            self.inspector.pack(fill="x", pady=(theme.pad(0.75), theme.pad(1)))
            self.inspector.set([("", "Select an event to see where it came from.")])
            self.source_button = ttk.Button(side, text="Inspect source ›", style="Accent.TButton",
                                            command=self._open_source, state="disabled")
            self.source_button.pack(anchor="w")
        self.table.pack(side="left", fill="both", expand=True)
        self._selected_event: Optional[EngineeringEvent] = None

    # ------------------------------------------------------------- filtering
    def _visible(self, event: EngineeringEvent) -> bool:
        group = event.layer.group
        if self.fixed_groups is not None:
            return group in self.fixed_groups
        if not self.group_vars[group].get():
            return False
        if self.only_problems.get() and event.status.value not in ("WARNING", "ERROR"):
            return False
        return True

    def _row(self, event: EngineeringEvent) -> tuple[str, tuple, tuple]:
        iid = str(event.event_id)
        tags = [f"layer_{event.layer.group}"]
        if event.status.value in ("WARNING", "ERROR"):
            tags = [f"status_{event.status.value}"]
        values = (format_sim_time(event.sim_time), event.layer.value, event.event_type, event.summary,
                  f"{event.module} › {event.function}", event.ref)
        return iid, values, tuple(tags)

    def rebuild(self) -> None:
        self.table.clear()
        rows = [self._row(e) for e in self._events.values() if self._visible(e)]
        self.table.append_rows(rows[-500:], limit=500, autoscroll=self.autoscroll.get())

    def reset(self) -> None:
        self._events.clear()
        self._pending.clear()
        self._last_id = 0
        self.table.clear()

    # --------------------------------------------------------------- updates
    def poll(self, dt: float, slow_motion: bool) -> list[EngineeringEvent]:
        """Fetch new events from the bus and reveal them (staggered in slow motion)."""
        bus = self.app.engine.bus
        if self.app.session_serial != self._serial or bus.last_event_id < self._last_id:  # engine was reset
            self._serial = self.app.session_serial
            self.reset()
        new = bus.since(self._last_id)
        if new:
            self._last_id = new[-1].event_id
            self._pending.extend(new)
        revealed: list[EngineeringEvent] = []
        if slow_motion:
            self._reveal_clock += dt
            interval = 0.35
            while self._pending and self._reveal_clock >= interval:
                self._reveal_clock -= interval
                revealed.append(self._pending.popleft())
            if len(self._pending) > 300:  # do not fall hopelessly behind
                while len(self._pending) > 60:
                    revealed.append(self._pending.popleft())
        else:
            self._reveal_clock = 0.0
            revealed = list(self._pending)[-600:]
            self._pending.clear()
        if revealed:
            for event in revealed:
                self._events[str(event.event_id)] = event
            while len(self._events) > 1500:
                self._events.pop(next(iter(self._events)))
            rows = [self._row(e) for e in revealed if self._visible(e)]
            self.table.append_rows(rows, limit=500, autoscroll=self.autoscroll.get())
            self.revealed_count += len(revealed)
            if self.on_reveal:
                self.on_reveal(revealed[-1])
        return revealed

    # ------------------------------------------------------------- inspector
    def _selected(self, iid: str) -> None:
        event = self._events.get(iid)
        if event is None or self.inspector is None:
            return
        self._selected_event = event
        self.inspector.set([
            ("Event", f"#{event.event_id} {event.event_type}"), ("Time", f"SIM {format_sim_time(event.sim_time)}"),
            ("Layer", event.layer.value), ("Status", event.status.value), ("Module", event.module),
            ("Function", event.function), ("Reference", event.ref or "—"), ("Inputs", event.inputs or "—"),
            ("Outputs", event.outputs or "—"), ("Summary", event.summary),
        ])
        self.source_button.configure(state="normal")

    def _open_source(self) -> None:
        if self._selected_event is not None:
            self.app.open_source(self._selected_event.module, self._selected_event.function)
