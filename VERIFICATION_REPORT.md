# CubeTwin Learning Lab — delivery and verification report

Date: 17 December 2026 · Version 1.0.0 · First Principles Edition

This report separates what was **verified** (with the command that verified it)
from what was **not verified**, what is **simplified**, what is **conceptual**,
and what is **future work**. No result below is invented: every "verified" line
was produced by running the code on the development machine (macOS, Apple
Silicon).

## 1. What was delivered

| Area | Delivered |
|---|---|
| Engine | Deterministic fixed-step engine, seeded randomness, bounded histories, two real architecture modes |
| Layers | Hardware (simulated), firmware (emulated), communication (CTP + faults + in-process/localhost-socket), Digital Twin, application software (8 operations) |
| Workspaces | Dashboard + Hardware, Firmware, Digital Twin, Software, Communication Explorer, Architecture & Source Explorer, Lifecycle, Experiments, Build Your Own Digital Twin, Traditional vs Digital Twin, About, License & Legal (12 workspaces) |
| Learning | 42 experiments (10 / 10 / 14 / 8), 11 safe function experiments, 15 tutorial chapters with runnable companion code, 18 lifecycle stages, 11 gates, 14 roles |
| UI | Dark/light themes, text size, tooltips, animated satellite scene, sliding tab bars, switches/chips, eased gauges, Live View 2×2, shared event timeline with source inspection, slow motion |
| Docs | README + 9 guides in `documentation/`, legal texts, this report |
| Tests | 8 unittest modules (hardware, firmware, communication, digital twin, simulation, integration, learning, UI) |
| Package | `dist/CubeTwin-Learning-Lab.zip` |

## 2. Verified

Machine: macOS 26 (Darwin 25.6), Apple Silicon, 8 cores, screen 1440×900 points. Interpreters: Homebrew Python
3.10.16 (no Tkinter), python.org Python 3.13 with Tk 8.6.17, Homebrew Python 3.14.6 with Tk 9.0.2. A macOS
background service (`mediaanalysisd`) was using about 2.3 CPU cores during the measurements.

| Check | Command | Result |
|---|---|---|
| Byte-compile | `python3 -m compileall .` on 3.10, 3.13 and 3.14 | exit 0 on all three |
| Full test suite, no GUI | `python3 -m unittest discover -v` on 3.10 | 63 tests, OK, 2 skipped (GUI tests: no Tkinter), 129 s |
| Full test suite, with GUI | same, on 3.13 / Tk 8.6 | 68 tests, OK, none skipped, 121 s (before the UI redesign; the 73-test runs are listed below) |
| GUI smoke test on Tk 9 | `python3.14 -m unittest tests.test_ui -v` | 7 tests, OK, 173 s |
| Communication tests on 3.14 | `python3.14 -m unittest tests.test_communication` | OK (part of an 11-test run, 299 s) |
| All 42 experiments | `python3 main.py --self-test --full` (3.10) | 3 core checks + 42 experiments passed, 43.9 s |
| Package | unzip `dist/CubeTwin-Learning-Lab.zip` to an empty folder, `python3 main.py --self-test` | passed (10 beginner experiments, 12.6 s) |
| Experiments through the UI | scripted run of every experiment in the Experiments window (3.13) | 42/42 finished with all checks passed, 0 UI errors |
| Tutorial code | `tests/test_learning.py` runs each of the 15 chapter files in its own process | all exit 0 with output |
| Code hygiene | AST scan in `tests/test_learning.py` | no `eval`/`exec` calls; every `.py` file has a module docstring |
| Documentation | link and file-reference check over README and `documentation/` | every relative link, file path and cited function/class exists |

What the tests cover (selection): battery energy accounting and limits, solar and thermal equations, sensor faults,
firmware drivers, safety rules, command execution and acknowledgement, watchdog reset, autonomous safe mode;
CRC-16/CCITT-FALSE check value 0x29B1 and agreement with `binascii.crc_hqx`, detection of every single-bit error,
sequence tracking, link faults, localhost-socket round trip; twin synchronisation, prediction, what-if isolation,
anomaly detection without false alarms over 1800 s, staleness and reconciliation; deterministic replay, bounded
histories, real routing differences between the two architectures, the twin never changing the satellite, the
firmware keeping the final say; every workspace opening, switching tabs, closing and reopening, theme switching,
resizing; the no-op-skipping canvas; staggered window updates.

### Rendering performance (measured, not estimated)

The final step found and fixed a rendering bottleneck. Every window that repaints in a frame costs a roughly fixed
compositing price, and animated canvases were re-applying unchanged values (≈500 redundant item updates per second).
Fixes: `ui/fast_canvas.py` (skip no-op canvas updates), staggered updates for background windows, and no redundant
`deiconify`/idle flush when tiling.

| Scenario | Before | After |
|---|---|---|
| Dashboard alone, Tk 8.6 | 22 fps | 28–29 fps |
| Live View (4 windows tiled), Tk 8.6 | 7.7–8.6 fps | opens in ≈1.4 s, then 30 fps (29.9 with a window focused) |
| Live View, Tk 9.0 | loop stalled (<1 fps for 8+ s) | opens in 4.1–4.8 s, then 26–29 fps |

Frame rates were measured by timestamping the application's frame callback; they are not visual measurements.

### UI redesign and macOS / Windows sizing (December 2026)

The interface was redesigned (dashboard overview, dock, ring gauges, status list, orbit view) without changing what
any control does. Text and layout were then made independent of the platform's font scaling:

* **Tk 9 on macOS** (Homebrew Python 3.14) drew every font 4/3 larger than Tk 8.6, which cut off labels across the
  app. Measured on this Mac: a 13 px body font had a line height of 20 px on Tk 9.0.2 and 15 px on Tk 8.6.17. Fonts
  are now pixel-sized and compensated after a start-up measurement; both Tk versions now measure identically
  (body 15 px, caption 13 px line height).
* **Windows display scaling** is followed through `tk scaling` (fonts, spacing, gauges, charts, table columns, window
  sizes). It was exercised on macOS with `CUBETWIN_UI_SCALE` = 1.25, 1.5 and 2.0.

| Check | Result |
|---|---|
| Full test suite, 3.13 / Tk 8.6 | 73 tests, OK, 52.6 s |
| Full test suite, 3.14 / Tk 9.0.2 | 73 tests, OK, 122.1 s |
| Full test suite, 3.10 (no Tkinter) | 73 tests, OK, 12 skipped (need Tkinter), 28.2 s |
| Package | `dist/CubeTwin-Learning-Lab.zip` rebuilt (132 files); unpacked copy passes `main.py --self-test` |
| Byte-compile on 3.10, 3.13, 3.14 | exit 0 on all three |
| Clipping scan: all 13 windows open, every visible label and button compared with the width it is given | 0 clipped at: Tk 8.6 default; Tk 9 default; Tk 8.6 text 0.8×; Tk 9 text 1.3×; Tk 9 light theme, text 1.5×; simulated 150 %; simulated 125 % with text 1.2×. No internal errors in any run |
| Same scan at simulated 200 % on a 1440×900 screen (window narrower than the app's minimum size) | 5 items clipped: controls in the Communication side pane (a draggable split) and the tutorial's fixed-width ASCII diagram |
| Screenshots reviewed | dashboard and all 12 workspaces (dark, Tk 8.6); dashboard, Firmware and Lifecycle (Tk 9); all 13 windows at simulated 150 %; dashboard, Software and Communication in the light theme at simulated 150 % |

The new tests in `tests/test_ui.py` check that the body font is not inflated, that `CUBETWIN_UI_SCALE` scales fonts
and spacing, ellipsis fitting, and Markdown paragraph joining.

## 3. Not verified (and why)

* **Visual appearance, in part.** Screenshots were reviewed for the windows listed in section 2 (UI redesign), but not
  every tab of every window, and the light theme only for three windows. The clipping scan checks widget widths, not
  overlaps inside canvases.
* **Windows and Linux were not run.** Only macOS was available. The Windows paths (DPI awareness, dark title bar
  through DWM, taskbar AppUserModelID, Segoe UI / Cascadia Mono fonts, 120-unit wheel deltas, Ctrl shortcuts,
  UTF-8 file and subprocess I/O, no console window for the in-app test runner) follow the documented Windows APIs,
  and display scaling was simulated on macOS, but none of it was executed on Windows.
* **Python 3.11 and 3.12** were not available; 3.10, 3.13 and 3.14 were tested.
* **Long-duration runs** (hours of wall-clock time) were not performed; memory is bounded by design (`deque(maxlen)`).
* **Legal texts** (LICENSE, Terms, Privacy, third-party notices) have not been reviewed by a lawyer.

## 4. Simplified (educational models)

* Battery: energy accounting with constant efficiency and a piecewise-linear OCV curve; no electrochemistry, ageing
  or temperature effects.
* Thermal: one lumped node, constant effective sink temperature, explicit Euler integration.
* Solar: G·A·η·cosθ with a fixed sun-pointing geometry; eclipse from a fixed schedule (no beta angle).
* Sensors: Gaussian noise plus ADC/I²C quantisation and five fault types.
* Firmware: emulated in Python on the simulation clock — not real-time, not flight firmware.
* Safety rules: simplified illustrations, not flight-qualified protection.
* Communication: CubeTwin Teaching Protocol — **not CCSDS**; the session token is a demonstration, not security.
* Twin estimation: constant-gain observer, linear uncertainty growth; not a Kalman filter.

## 5. Conceptual (shown, not implemented as working systems)

* ADCS appears as a load and a board in the scene; attitude dynamics are not simulated.
* The lifecycle stages, review gates and roles are descriptive teaching content; no reviews are executed and no
  certification or flight-readiness results are produced.
* Physical-hardware integration is documented and demonstrated only with a mock adapter and a fake serial port;
  real hardware access is disabled by default.

## 6. Future work

* Visual review and polish on Windows and Linux; high-contrast theme.
* Optional attitude (ADCS) model, beta-angle eclipse geometry, battery temperature effects.
* Kalman-filter variant of the twin's estimator as an advanced experiment.
* Recorded-data replay mode and a real serial adapter example (opt-in, with safety checklist).
* Automated layout tests for every window at minimum supported size.

## 7. Licence change (please note)

The repository's initial commit (75a045f) contained an **MIT License** (copyright "gamyaaaerosystems"). At the
owner's request it was **replaced** with an Educational & Research Use License (non-commercial, all rights reserved,
Gamyaa Aero Systems Private Limited, Bangalore, India). The new LICENSE notes that copies obtained under the earlier
MIT commit may remain covered by MIT. Terms & Conditions, a Privacy Policy and a third-party license list were added.
Third-party notices (Python/PSF, Tcl/Tk, SQLite) are preserved; there are no pip dependencies.

## 8. Known limitations

See the README's *Known limitations* section. In short: simplified physics, teaching protocol, emulated firmware,
Tkinter rendering limits (frame rate drops with many animated windows open on a slow machine), and results that need
independent validation before any real-world use.
