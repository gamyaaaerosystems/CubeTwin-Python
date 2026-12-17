# Module guide

Every Python file has a module docstring; open any of them in the
**Architecture & Source Explorer** to read it with its classes and functions.

## hardware/ — the simulated physical satellite
| File | Purpose |
|---|---|
| `satellite.py` | `SatelliteHardware`: owns all components, steps physics, produces `HardwareSnapshot` truth. |
| `battery.py` | Energy-accounting battery: `update_soc`, OCV curve, terminal voltage (I·R). |
| `solar_panel.py` | Solar array: `solar_power_physics` (G·A·η·cosθ·(1−d)) or rated-power mode. |
| `eps.py` | Electrical power system: routes generation to loads, battery, shunt; reports unmet demand. |
| `thermal.py` | Lumped thermal node: `lumped_temperature_step` (absorbed + dissipated − radiated). |
| `sensors.py` | Sensors with seeded noise and injectable faults (bias, noisy, stuck, invalid, missing). |
| `payload.py` | Camera payload state machine OFF → WARMING_UP → ACTIVE (→ FAULT). |
| `onboard_computer.py` | OBC: GPIO lines, uptime, hardware watchdog (12 s). |
| `interfaces.py` | `HardwareInterface` (the HAL) and `SimulatedHardwareAdapter`; ADC/I²C/SPI/GPIO register map. |
| `component_catalog.py` | Datasheet-style descriptions for the hardware inspector. |

## firmware/ — embedded software (emulated, not flight firmware)
| File | Purpose |
|---|---|
| `embedded_controller.py` | Boot, scheduler tick, sampling, validation, mode logic, telemetry, commands, ACKs. |
| `device_drivers.py` | Register → engineering-unit drivers for each sensor; GPIO and SPI payload drivers. |
| `telemetry_encoder.py` | Builds housekeeping bodies and CTP packets with sequence numbers. |
| `command_handler.py` | Decodes, validates (ICD + safety) and executes commands; keeps onboard history. |
| `safety_manager.py` | Simplified protection rules: payload limits, SAFE-mode entry/exit, measurement ranges. |
| `bench.py` | Isolated firmware bench for the Firmware window's embedded-operations lab. |

## communication/ — the interface between satellite and ground
| File | Purpose |
|---|---|
| `icd.py` | Interface control: channels, limits, commands, parameters, modes. |
| `protocol.py` | CTP frames, CRC-16/CCITT-FALSE, `SequenceTracker`, frame errors. |
| `link_channel.py` | Link with latency, loss, corruption, duplication, reordering, traces and receiver verdicts. |
| `transport.py` | In-process and localhost-TCP transports behind one interface. |
| `downlink.py` / `uplink.py` | Directional links. |
| `socket_demo.py` | Stand-alone two-terminal socket demonstration. |

## digital_twin/ — the Satellite Digital Twin
| File | Purpose |
|---|---|
| `satellite_twin.py` | `SatelliteTwin`: ingest, propagate, estimate, predict, what-if, advise, reconcile. |
| `state_synchronization.py` | Observed state, freshness (fresh / aging / stale), sync status. |
| `battery_model.py` | `propagate_soc` and battery parameters (the twin's beliefs). |
| `thermal_model.py` | `propagate_temperature`, `equilibrium_temperature`. |
| `prediction.py` | Scenarios, `predict`, eclipse response, `PredictionValidator`. |
| `anomaly_detection.py` | Residual-based detection with thresholds and persistence. |

## software/ — application software
| File | Purpose |
|---|---|
| `ground_station.py` | The eight operations; display values tagged RECEIVED / ESTIMATED / FORECAST. |
| `mission_control.py` | Health summary, trends (`linear_trend`), summaries. |
| `command_service.py` | Command IDs and the eight-stage lifecycle, ACK matching, reconciliation. |
| `telemetry_store.py` | Bounded records, CSV/JSON export, optional SQLite recording. |

## simulation/
`engine.py` (wiring and step order), `simulation_clock.py`, `environment.py`
(orbit and illumination), `fault_injection.py` (every fault the UI offers),
`event_bus.py` (layer-tagged engineering events with their source location).

## Learning layer
* `explorer/source_analysis.py` — AST index: modules, classes, functions, calls, imports, callers.
* `explorer/function_registry.py` — safe, hand-written experiments on real functions (no eval/exec).
* `experiments/` — framework, catalogue and 42 experiments on isolated engines.
* `curriculum/` — lifecycle, tutorial chapters, concepts, and `build_your_own/` companion code.

## ui/
`app.py` (root, loop, registry), `dashboard.py` (overview: status list, four SOC gauges, live data path, orbit,
layer cards, timeline — each section re-flows with the window width), `workspace.py` (base window),
one file per workspace, `satellite_scene.py` (animated hardware scene),
`overview.py` (dashboard building blocks: top bar, orbit view, metric bars, status list, bottom dock),
`premium.py` (tab bar, switches, chips, gauges, animation helpers),
`fast_canvas.py` (canvas base class that skips no-op item updates),
`components.py`, `charts.py`, `code_view.py`, `event_timeline.py`, `theme.py`.

**Sizing rules (macOS and Windows).** `theme.py` defines every text size in *design pixels* and a display scale
(`Theme.ui_scale`, from `tk scaling`: 1.0 at 96 DPI, 1.5 at 150 % on Windows; pinned to 1.0 on macOS). Fonts are
pixel-sized and compensated for Tk 9's 4/3 font inflation on macOS (`font_compensation`). Use `theme.pad()` for
spacing and `theme.px()` for fixed sizes; draw canvas text at positions taken from `font.metrics("linespace")` and
shorten single-line canvas text with `overview.fit_text`. Wrapped labels in workspaces are re-wrapped to their real
width by `components.fit_wraps`; a label that manages its own wrapping sets `wrap_managed = True`.
