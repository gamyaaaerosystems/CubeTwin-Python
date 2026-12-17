# Architecture

CubeTwin models one small satellite mission as four engineering layers plus an
explicit communication interface, wired together by a deterministic simulation
engine. The user interface only displays and drives this core; it contains no
engineering logic.

## Layers

| # | Layer | Package | Owns | Talks to |
|---|---|---|---|---|
| 01 | Physical hardware (simulated) | `hardware/` | the physical truth: energy, heat, sensors, payload, watchdog | firmware, only through `HardwareInterface` registers |
| 02 | Embedded firmware | `firmware/` | drivers, sampling schedule, measurement validation, safety, command execution, telemetry | hardware (registers), communication (frames) |
| ⇅ | Communication | `communication/` | ICD, CTP frames, CRC, sequence tracking, link faults, transports | firmware and ground/twin |
| 03 | Satellite Digital Twin | `digital_twin/` | synchronised estimate, models, prediction, anomalies, validation, what-if | communication (telemetry in, commands out), application |
| 04 | Application software | `software/` | ground operations, display with provenance, command lifecycle, storage, analysis | twin (DT mode) or communication (Traditional) |

`simulation/` holds the engine, clock, environment (orbit and illumination),
fault injection and the shared event bus. `explorer/`, `experiments/` and
`curriculum/` are the learning layer.

## The two architecture modes

`SimulationEngine.set_architecture()` changes the real routing — not just the display.

**Mode A — Traditional**

```text
Hardware ─► Firmware ─► Downlink ─► Ground receiver ─► Ground application (last decoded values)
Ground application ─► Uplink ─► Firmware (validates and executes)
```

**Mode B — Digital Twin**

```text
Hardware ─► Firmware ─► Downlink ─► Ground receiver ─► Digital Twin ─► Ground application
                                                         │ estimate · forecast · anomalies
Ground application ─► Digital Twin (advisory) ─► Uplink ─► Firmware (validates and executes — final say)
```

In both modes the physical satellite behaves identically for the same seed and
the same commands (`tests/test_integration.py::test_twin_never_changes_the_satellite`).

## One engine step

`SimulationEngine.step()` advances every layer on one fixed time grid
(default 1 s), in this order:

1. Environment — orbit phase, sunlight or eclipse.
2. Hardware physics — solar, EPS routing, battery, payload, thermal, watchdog.
3. Firmware tick — sample sensors when due, validate, update mode, run safety actions.
4. Firmware telemetry — encode and transmit housekeeping frames.
5. Communication — deliver due uplink frames to firmware and downlink frames to the ground receiver.
6. Digital Twin (DT mode) — ingest accepted frames, then propagate the models to *now*.
7. Traditional mode — the ground application ingests frames directly instead.
8. Application software — freshness, alerts, command reconciliation.
9. Record the truth snapshot and notify listeners (the UI).

## Key design decisions

| Decision | Why |
|---|---|
| Fixed-step deterministic engine with seeded random streams | Every run, test and experiment is reproducible; students can compare runs exactly. |
| Firmware reaches hardware only through registers | Mirrors real embedded design and allows a physical adapter later without changing firmware. |
| Real encoded frames with CRC, even in-process | The same bytes travel over the in-process and the localhost-socket transport; corruption is real. |
| Twin is a separate model fed only by telemetry | A twin that reads the simulator's truth would teach the wrong lesson. |
| Firmware keeps final command validation | Safety decisions belong where the freshest measurements are. |
| Bounded histories (`deque(maxlen=…)`) | The application can run for hours without growing memory. |
| UI runs on the Tk event loop with a frame deadline; experiments use threads | The interface never freezes; isolated engines never touch Tk. |
| AST-only source discovery | The Source Explorer reads code without importing or executing it. |
| Standard library only | Runs anywhere Python runs; nothing to install or audit. |

## User interface

`ui/app.py` owns the root window, theme, engine and a fixed registry of
workspace windows (`WORKSPACES`). Each workspace is an independent `Toplevel`
(`ui/workspace.py`): opening it twice focuses the existing window, closing it
never stops the simulation, and every window refreshes from the same engine.

The frame loop (`CubeTwinApp._tick`) uses deadline scheduling at about 30 frames
per second. Each window that repaints costs a roughly fixed compositing price, so
the focused window updates on every frame while background windows take turns
(every second or third frame, with the elapsed time accumulated so motion keeps
its real speed). Animated canvases derive from `ui/fast_canvas.py`, which drops
item updates that would not change anything — Tk otherwise repaints the item's
area even for an identical value.

Sizes are platform-neutral. Text sizes are defined in design pixels and multiplied
by a display scale taken from `tk scaling` (1.0 on macOS and at 100 % on Windows,
1.5 at 150 %), with a measured correction for Tk 9's larger fonts on macOS. Layouts
read font metrics instead of assuming pixel heights, and the dashboard sections
re-arrange themselves when the window, the text size (A− / A+) or the display scale
leaves too little room — nothing is cut off; long single lines end with "…".
