# CubeTwin — Satellite Digital Twin Learning Lab

**First Principles Edition** · *Understand. Experiment. Develop. Build Your Own Digital Twin.*
Gamyaa Aero Systems Private Limited, Bangalore, India

> **Educational simulation only.** Not flight-qualified software. Not intended for real spacecraft command or
> control. Simplified engineering models. Results require independent validation before real-world engineering use.
> Educational & Research purpose only — not for commercial use (see [LICENSE](LICENSE)).

## What CubeTwin Learning Lab is

CubeTwin is a desktop learning laboratory for satellite engineering. It
simulates a complete 3U CubeSat and lets you follow every piece of data from the
physical hardware through embedded firmware, a radio link and ground software,
and into a **Digital Twin** that estimates, predicts and checks itself against
reality. Everything is written in plain Python with Tkinter: one command starts
it, it works offline, and every line of code is visible from inside the
application.

## Learning objectives

After working through CubeTwin you should be able to:

1. Describe a small satellite as hardware, firmware, communication and software layers, and their interfaces.
2. Explain how a measurement travels from a sensor through an ADC, a driver, telemetry, a frame and a link.
3. Calculate power balance, battery state of charge, solar power and lumped-thermal behaviour by hand.
4. Explain sequence numbers, CRCs, acknowledgements and why receivers trust nothing.
5. Explain the difference between traditional monitoring, a digital shadow and a Digital Twin.
6. Build, synchronise, use and validate a simple Digital Twin of your own.
7. Place all of this in the satellite engineering lifecycle, its review gates and its roles.

## Project architecture

```text
 ┌─────────────────────────── Application software (software/) ──────────────────────────┐
 │  Ground station: CONNECT · DETECT · READ · WRITE · DISPLAY · COLLECT · ANALYSE · CONTROL │
 └───────────────▲─────────────────────────────────────────────────────┬────────────────┘
                 │ estimate, forecast, anomalies          commands     │
 ┌───────────────┴──────── Satellite Digital Twin (digital_twin/) ─────▼────────────────┐
 │  synchronisation · battery & thermal models · prediction · anomalies · what-if        │  (Digital Twin mode only)
 └───────────────▲─────────────────────────────────────────────────────┬────────────────┘
                 │ downlink (telemetry, ACK)                uplink     │
 ┌───────────────┴──────── Communication (communication/) ─────────────▼────────────────┐
 │  CTP frames: header · JSON · CRC-16 · sequence tracking · faults · in-process/socket  │
 └───────────────▲─────────────────────────────────────────────────────┬────────────────┘
 ┌───────────────┴──────── Embedded firmware (firmware/) ──────────────▼────────────────┐
 │  drivers (ADC/I²C/SPI/GPIO) · scheduler · safety manager · command handler · watchdog │
 └───────────────▲─────────────────────────────────────────────────────┬────────────────┘
                 │ registers only (HardwareInterface)                  │
 ┌───────────────┴──────── Physical hardware, simulated (hardware/) ───▼────────────────┐
 │  solar array · EPS · battery · OBC · transceiver · payload · sensors · thermal        │
 └──────────────────────────────────────────────────────────────────────────────────────┘
```

Two real architecture modes change the actual data routing (`simulation/engine.py`):

* **Traditional** — ground software displays decoded telemetry directly.
* **Digital Twin** — telemetry first updates the twin; the ground displays measured values plus the twin's estimate
  and forecast, and commands pass through the twin for advice. **The firmware always keeps final command validation.**

See [documentation/ARCHITECTURE.md](documentation/ARCHITECTURE.md) and [documentation/DATA_FLOW.md](documentation/DATA_FLOW.md).

## Installation

CubeTwin needs **Python 3.11 or newer** (3.10 works) with **Tkinter**. There is nothing to `pip install`.
It runs on **macOS** and **Windows** (and Linux), with Tk 8.6 or Tk 9.

### macOS
1. Install Python from <https://www.python.org/downloads/> (its installer includes Tk) — recommended, **or** with
   Homebrew: `brew install python python-tk`.
2. Check: `python3 -c "import tkinter; print(tkinter.TkVersion)"`.
3. Both work. On the development Mac, Tk 8.6 (python.org 3.13) opened the 2×2 Live View in about 1.5 s and Tk 9.0
   (Homebrew 3.14) in about 4.5 s; after that both animated at 26–30 frames per second.
4. Text is the same size on Tk 8.6 and Tk 9. Tk 9 on macOS draws fonts a third larger than requested; CubeTwin
   measures this at start-up and compensates, so labels keep their native (Apple) size and nothing is cut off.

### Windows
1. Install Python from <https://www.python.org/downloads/>; tick **"tcl/tk and IDLE"** and **"Add python.exe to PATH"**.
2. Use `py` instead of `python3` if `python3` is not found: `py main.py`.
3. Windows 10 and 11 are supported. The app is DPI aware: at 125 %, 150 % or 200 % display scaling, text stays sharp
   and fonts, spacing, gauges, charts and window sizes grow together. The title bar follows the dark/light theme,
   the taskbar shows CubeTwin's icon, and shortcuts use **Ctrl** (⌘ on macOS).

### Linux
1. Debian/Ubuntu: `sudo apt install python3 python3-tk` · Fedora: `sudo dnf install python3 python3-tkinter`.
2. Check: `python3 -c "import tkinter"`.

## Running the application

```bash
python3 main.py            # dark theme
python3 main.py --light    # light theme
python3 main.py --version
```

**Display size.** The layout adapts to the window: on a small laptop screen the dashboard puts the four views above
the status and orbit panels, the speed control moves to its own row and the bottom dock shows icons only (names stay
in the tooltips). **A− / A+** change the text size; every panel re-measures itself. To make the whole interface
larger or smaller than the system setting, set `CUBETWIN_UI_SCALE` (for example `1.25`) before starting:

```bash
CUBETWIN_UI_SCALE=1.25 python3 main.py          # macOS / Linux
```

```bash
set CUBETWIN_UI_SCALE=1.25 && py main.py        # Windows (Command Prompt)
```

The dashboard opens with four workspace cards (Hardware, Firmware, Digital Twin, Software) and the supporting
workspaces (Communication Explorer, Lifecycle, Architecture & Source Explorer, Experiments, Build Your Own Digital Twin,
Traditional vs Digital Twin, About, License & Legal). Use **Start / Pause / Step / Reset**, the **speed** selector (values
below 1× are slow-motion learning) and the **architecture switch**. *Open all four* and *Live View* tile the four layer
windows 2×2. Space toggles run/pause. Every event in the timeline has **Inspect source** to jump to the code that
produced it.

## Running experiments

Open **Engineering Experiments** from the dashboard. 42 experiments are grouped into Beginner (10), Intermediate (10),
Digital Twin (14) and Advanced (8). Each has a learning objective, background, prerequisites, editable parameters,
procedure, expected output, equations, source code, suggested modifications, verification checks and limitations.
Press **Run**: the experiment runs on its own isolated simulation in the background and reports actual vs expected
output with checks computed from the run. See [documentation/EXPERIMENT_GUIDE.md](documentation/EXPERIMENT_GUIDE.md).

From a terminal, without a window:

```bash
python3 main.py --self-test          # core checks + the 10 beginner experiments
python3 main.py --self-test --full   # all 42 experiments
```

## Running tests

```bash
python3 -m compileall .
python3 -m unittest discover -v
```

The GUI smoke test (`tests/test_ui.py`) skips itself when Tkinter or a display is unavailable.

## Project directory structure

```text
main.py                 entry point (version check, friendly Tk error, --self-test)
config.py               settings, links, disclaimers, paths
hardware/               simulated physical satellite (battery, solar, EPS, OBC, payload, sensors, thermal, interfaces)
firmware/               embedded controller, device drivers, telemetry encoder, command handler, safety manager, bench
communication/          ICD, CTP protocol, link channel with faults, transports (in-process, localhost socket), up/downlink
digital_twin/           twin, synchronisation, battery and thermal models, prediction & validation, anomaly detection
software/               ground station (8 operations), mission control, command service, telemetry store
simulation/             deterministic engine, clock, environment/orbit, fault injection, event bus
ui/                     Tkinter dashboard and workspaces, theme, components, charts, code viewer
explorer/               AST source index and the safe function-experiment registry
experiments/            experiment framework, catalogue and 42 experiments on isolated engines
curriculum/             lifecycle content, tutorial chapters, concepts, build_your_own/ companion code
documentation/          nine guides (architecture, modules, data flow, protocol, lifecycle, physics, tutorial, hardware, experiments)
tests/                  unittest suites (hardware, firmware, communication, twin, simulation, integration, learning, UI)
assets/                 Gamyaa logos (proprietary)
LICENSE · TERMS_AND_CONDITIONS.md · PRIVACY_POLICY.md · THIRD_PARTY_LICENSES.md
```

## Module responsibilities

| Package | Responsibility | Must not |
|---|---|---|
| `hardware` | Physical truth: energy, heat, sensors, payload | know about firmware or the twin |
| `firmware` | Read registers, convert, validate, schedule, protect, execute and acknowledge commands | touch hardware objects directly |
| `communication` | Encode/decode frames, CRC, sequence tracking, link faults, transport | interpret engineering meaning |
| `digital_twin` | Estimate, predict, detect anomalies, validate itself, advise on commands | override the firmware |
| `software` | Ground operations, display with provenance, command lifecycle, storage and analysis | bypass the link |
| `simulation` | Time, environment, wiring of the layers, fault injection, events | contain UI code |
| `ui` | Show and drive everything | contain engineering logic |

Details: [documentation/MODULE_GUIDE.md](documentation/MODULE_GUIDE.md).

## How to modify the source

* Open **Architecture & Source Explorer** to find the code behind any behaviour (search, call graph, imports, tests).
* Change a file, restart CubeTwin and run `python3 -m unittest discover -v`.
* Keep the layer rules in the table above; the tests check several of them.

### How to create a new sensor
1. Add a `SensorSpec` and a physical source value in `hardware/sensors.py` (noise, valid range).
2. Expose it through a register in `hardware/interfaces.py` (`SimulatedHardwareAdapter.read_register`).
3. Write a `DeviceDriver` subclass in `firmware/device_drivers.py` with `convert(raw)` and register it in
   `create_sensor_drivers()`.
4. Add a `TelemetryChannelDef` in `communication/icd.py`.
5. Add a test. The *Add a new sensor* experiment shows a complete worked example.

### How to add a new firmware command
1. Add a `CommandCode` and its `CommandDef` (parameters as `ParameterDef`, limits) in `communication/icd.py`.
2. Add a safety rule, if any, in `firmware/safety_manager.py` (`check_command`).
3. Execute it in `firmware/command_handler.py` and report the result in the acknowledgement.
4. If its effect is visible in telemetry, teach `software/command_service.py` how to reconcile it.
5. Test it end to end (see `tests/test_integration.py`).

### How to extend telemetry
Add the value to the housekeeping body in `firmware/telemetry_encoder.py`, document it in `communication/icd.py`, and
use it in `digital_twin/state_synchronization.py` or the ground display. JSON payloads let old receivers ignore new
channels (see the *Add a new telemetry parameter* experiment).

### How to add a new mathematical model
Put the equations in a pure function in `digital_twin/` (like `battery_model.propagate_soc`), add its parameters to
`TwinModelParameters`, call it from `prediction.py` or `satellite_twin.py`, and validate it against the simulated truth
with an experiment (see *Develop a new mathematical model*).

### How to develop a Digital Twin
Follow **Build Your Own Digital Twin** in the application (15 chapters, one runnable file each in
`curriculum/build_your_own/`) and [documentation/BUILD_YOUR_OWN_DIGITAL_TWIN.md](documentation/BUILD_YOUR_OWN_DIGITAL_TWIN.md).

### How to connect physical hardware in future
Implement `HardwareInterface` for your device (ESP32, Arduino, Raspberry Pi …); drivers, firmware logic and the twin
stay unchanged. Real hardware is never enabled automatically. Read
[documentation/HARDWARE_INTEGRATION.md](documentation/HARDWARE_INTEGRATION.md) first — it covers electrical protection,
isolation and verification.

## Known limitations

* Physics is deliberately simple: energy-accounting battery (no electrochemistry or ageing), single-node thermal model,
  fixed eclipse schedule (no beta angle), no attitude dynamics, no radiation effects.
* The CubeTwin Teaching Protocol is **not CCSDS**; its command "security" is a teaching example only.
* Firmware is emulated in Python with simulated timing; it is not real-time and not flight firmware.
* The safety rules are simplified illustrations, not flight-qualified protection.
* The lifecycle content is generic and illustrative; real programmes tailor reviews and gates.
* Tkinter cannot render GPU effects; animations are tuned for clarity and modest CPU use. The focused window animates
  at up to 30 frames per second and background windows take turns, so many open windows lower their update rate
  rather than the whole application's. Opening several large windows at once takes a few seconds with Tk 9 on macOS.

## Licence and credits

Educational & Research purpose only. Not for commercial use. All rights reserved —
**Gamyaa Aero Systems Private Limited, Bangalore, India**. See [LICENSE](LICENSE),
[TERMS_AND_CONDITIONS.md](TERMS_AND_CONDITIONS.md), [PRIVACY_POLICY.md](PRIVACY_POLICY.md) and
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

* CubeTwin — <https://cubetwin.gamyaa.in/> · <https://cubetwin.ev.engineer>
* Gamyaa Aero Systems — <https://gamyaa.in/>
* EV Society — <https://www.evsociety.org/>
* Researcher: Sudarshana Karkala — <https://aerospace.ishavasyam.org/about/sudarshana-karkala>
