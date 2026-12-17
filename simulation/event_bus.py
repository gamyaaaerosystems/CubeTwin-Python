"""Engineering event bus — the shared runtime trace of the whole satellite system.

Every layer (hardware, firmware, communication, Digital Twin, application
software) publishes short, structured :class:`EngineeringEvent` records here.
The UI shows them as the *Engineering Event Timeline* so a student can follow a
single measurement from a physical sensor all the way to a ground display, or a
command from a button press to a hardware action and back.

Design decisions
----------------
* Events are timestamped with **simulation time**, never wall-clock time, so a
  replay with the same seed produces the same timeline.
* History is a bounded ``deque`` so a long-running session cannot grow memory
  without limit.
* Publishing is synchronous and cheap: subscribers are plain callables. The UI
  does not subscribe; it polls :meth:`EventBus.since` once per frame, which
  keeps Tkinter calls out of the simulation code path.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterable, Optional


class Layer(Enum):
    """Engineering layer that produced an event."""

    SIMULATION = "SIMULATION"
    HARDWARE = "HARDWARE"
    FIRMWARE = "FIRMWARE"
    DOWNLINK = "DOWNLINK"
    UPLINK = "UPLINK"
    TWIN = "TWIN"
    SOFTWARE = "SOFTWARE"

    @property
    def group(self) -> str:
        """Filter group used by the UI ("COMMUNICATION" covers both link directions)."""
        if self in (Layer.DOWNLINK, Layer.UPLINK):
            return "COMMUNICATION"
        return self.value


class EventStatus(Enum):
    """Outcome classification of an event."""

    INFO = "INFO"
    OK = "OK"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass(frozen=True)
class EngineeringEvent:
    """One step of runtime behaviour, traceable to a source file and function.

    Attributes:
        event_id: Monotonic identifier (unique within one simulation session).
        sim_time: Simulation time in seconds when the event happened.
        layer: Engineering layer that produced the event.
        module: Project-relative source file, e.g. ``firmware/device_drivers.py``.
        function: Function or method that performed the work.
        event_type: Short machine-friendly label, e.g. ``SENSOR_SAMPLED``.
        summary: One-line human explanation.
        status: INFO / OK / WARNING / ERROR.
        ref: Related packet sequence or command identifier, if any.
        inputs: Short summary of the inputs.
        outputs: Short summary of the outputs.
    """

    event_id: int
    sim_time: float
    layer: Layer
    module: str
    function: str
    event_type: str
    summary: str
    status: EventStatus = EventStatus.INFO
    ref: str = ""
    inputs: str = ""
    outputs: str = ""


Subscriber = Callable[[EngineeringEvent], None]


class EventBus:
    """Publish/subscribe hub with a bounded, queryable history."""

    def __init__(self, history: int = 5000, clock: Optional[Callable[[], float]] = None) -> None:
        self._history: deque[EngineeringEvent] = deque(maxlen=history)
        self._subscribers: list[Subscriber] = []
        self._next_id = 1
        self._clock = clock or (lambda: 0.0)
        self.enabled = True

    def set_clock(self, clock: Callable[[], float]) -> None:
        """Attach the function that returns current simulation time."""
        self._clock = clock

    def publish(
        self,
        layer: Layer,
        module: str,
        function: str,
        event_type: str,
        summary: str,
        status: EventStatus = EventStatus.INFO,
        ref: str = "",
        inputs: str = "",
        outputs: str = "",
    ) -> Optional[EngineeringEvent]:
        """Create, store and broadcast an event. Returns the event (or None if disabled)."""
        if not self.enabled:
            return None
        event = EngineeringEvent(
            event_id=self._next_id,
            sim_time=self._clock(),
            layer=layer,
            module=module,
            function=function,
            event_type=event_type,
            summary=summary,
            status=status,
            ref=str(ref) if ref is not None else "",
            inputs=inputs,
            outputs=outputs,
        )
        self._next_id += 1
        self._history.append(event)
        for subscriber in list(self._subscribers):
            subscriber(event)
        return event

    def subscribe(self, subscriber: Subscriber) -> Callable[[], None]:
        """Register a callback; returns a function that unsubscribes it."""
        self._subscribers.append(subscriber)

        def unsubscribe() -> None:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

        return unsubscribe

    def since(self, last_event_id: int) -> list[EngineeringEvent]:
        """Return events with an identifier greater than ``last_event_id``."""
        if not self._history or self._history[-1].event_id <= last_event_id:
            return []
        return [event for event in self._history if event.event_id > last_event_id]

    def history(self, groups: Optional[Iterable[str]] = None) -> list[EngineeringEvent]:
        """Return stored events, optionally filtered by :attr:`Layer.group`."""
        if groups is None:
            return list(self._history)
        wanted = set(groups)
        return [event for event in self._history if event.layer.group in wanted]

    @property
    def last_event_id(self) -> int:
        """Identifier of the newest event (0 when empty)."""
        return self._history[-1].event_id if self._history else 0

    def latest(self, layer: Optional[Layer] = None) -> Optional[EngineeringEvent]:
        """Most recent event, optionally restricted to one layer."""
        for event in reversed(self._history):
            if layer is None or event.layer == layer:
                return event
        return None

    def clear(self) -> None:
        """Forget all history (used by simulation reset)."""
        self._history.clear()
        self._next_id = 1
