"""Digital Twin experiments: synchronisation, estimation, prediction, anomalies and what-if.

Every run uses private engines. The twin's models are separate, simpler
implementations (energy accounting, fixed orbit schedule, expected-load model)
whose parameters start at the design values; they only learn about the
satellite through telemetry, so the errors shown are genuine estimation and
model errors.
"""

from __future__ import annotations

import copy
import math
from dataclasses import replace
from typing import Any, Optional

from communication.icd import CommandCode
from digital_twin.prediction import IlluminationScenario, PredictionScenario
from experiments.framework import Check, ExperimentDefinition, ExperimentResult, Parameter, close, isolated_engine
from hardware.sensors import SensorFault
from simulation.engine import ArchitectureMode, SimulationEngine

LEVEL = "Digital Twin"
MODEL_NOTE = "Twin models are simplified (energy-accounting battery, single-node thermal, fixed orbit schedule)."


def _rms(values: list[float]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else float("nan")


def _display(engine: SimulationEngine, key: str) -> Optional[float]:
    for value in engine.ground.current_view(engine.time_s):
        if value.key == key and isinstance(value.value, (int, float)):
            return float(value.value)
    return None


def _truth_soc(engine: SimulationEngine, t: float) -> Optional[float]:
    snap = engine.truth_at(round(t))
    return snap.battery_soc_percent if snap else None


# --------------------------------------------------------------------------- runners
def _intro(v: dict[str, Any]) -> ExperimentResult:
    rows, truth = {}, {}
    for mode in (ArchitectureMode.TRADITIONAL, ArchitectureMode.DIGITAL_TWIN):
        engine = isolated_engine(architecture=mode)
        engine.run_for(v["duration"])
        analysis = engine.ground.analyse(engine.time_s)
        rows[mode] = (engine.ground.route_description(), _display(engine, "BATT_SOC"), _display(engine, "EST_SOC"),
                      (analysis.result or {}).get("twin_forecast"))
        truth[mode] = engine.truth_history[-1].battery_soc_percent
        close(engine)
    trad, dt = rows[ArchitectureMode.TRADITIONAL], rows[ArchitectureMode.DIGITAL_TWIN]
    return ExperimentResult(
        [("Traditional route", trad[0]), ("Traditional shows", f"last measured SOC {trad[1]:.3f} % — no estimate, no forecast"),
         ("Digital Twin route", dt[0]), ("Digital Twin shows", f"measured {dt[1]:.3f} %, estimated now {dt[2]:.3f} %"),
         ("Twin forecast", str(dt[3])), ("True SOC (both runs)", f"{truth[ArchitectureMode.TRADITIONAL]:.4f} % / "
                                                                  f"{truth[ArchitectureMode.DIGITAL_TWIN]:.4f} %")],
        "Same satellite, same truth — but the twin adds an estimate of 'now' and a forecast.",
        "A Digital Twin is not a nicer display: it is a synchronised model that keeps running between packets, "
        "predicts, and checks itself against reality. It never replaces the firmware.",
        [Check("The twin does not change the physical satellite",
               abs(truth[ArchitectureMode.TRADITIONAL] - truth[ArchitectureMode.DIGITAL_TWIN]) < 1e-9, ""),
         Check("Only Digital Twin mode forecasts", dt[3] is not None and trad[3] is None, "")])


def _sync(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.faults.set_link_parameter("latency_s", v["latency"])
    changes = []
    for _ in range(int(v["duration"])):
        engine.step()
        status = engine.twin.sync.status(engine.time_s).value
        if not changes or changes[-1][1] != status:
            changes.append((engine.time_s, status))
    estimate = engine.twin.estimate
    close(engine)
    first_sync = next((t for t, s in changes if s.startswith("Synchronized")), None)
    return ExperimentResult(
        [("Status changes", " → ".join(f"{s} (t={t:.0f} s)" for t, s in changes)),
         ("First synchronisation", f"t = {first_sync:.0f} s" if first_sync is not None else "never"),
         ("Estimate basis", estimate.basis if estimate else "—")],
        "NOT SYNCHRONIZED until the first valid telemetry frame arrives, then SYNCHRONIZED.",
        "Synchronisation means: take a timestamped observation, correct the model state towards it, and track how "
        "old it is. A twin that has never seen telemetry is only a design model.",
        [Check("Synchronised", first_sync is not None, ""),
         Check("Not before the first frame could arrive", first_sync is None or first_sync >= v["latency"], "")])


def _compare(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(v["duration"])
    rows = list(engine.twin.history)
    obs_err = [est - obs for (_t, obs, est, *_rest) in rows if obs is not None]
    truth_err = []
    times, est_series, truth_series = [], [], []
    for t, _obs, est, *_rest in rows:
        truth = _truth_soc(engine, t)
        if truth is not None:
            truth_err.append(est - truth)
            times.append(t)
            est_series.append(est)
            truth_series.append(truth)
    close(engine)
    return ExperimentResult(
        [("Samples", str(len(rows))), ("RMS estimate − measurement", f"{_rms(obs_err):.4f} %"),
         ("RMS estimate − truth", f"{_rms(truth_err):.4f} %"), ("Max |estimate − truth|", f"{max(map(abs, truth_err)):.4f} %")],
        "The estimate follows the truth within a fraction of a percent while telemetry flows.",
        "Measured, estimated and true values are three different things. Only a simulation lets you see the "
        "truth — on a real mission engineers only ever have the first two.",
        [Check("RMS error vs truth < 1 %", _rms(truth_err) < 1.0, f"{_rms(truth_err):.4f} %")],
        {"Twin estimate": (times, est_series), "Truth": (times, truth_series)}, "%")


def _prediction_run(v: dict[str, Any], illumination: IlluminationScenario, field_name: str):
    engine = isolated_engine(timestep_s=2.0)
    engine.run_for(60)
    payload = v.get("payload", "off") == "on"
    if payload:
        engine.ground.control(CommandCode.PAYLOAD_ON, {}, engine.time_s)
        engine.run_for(30)
    prediction = engine.twin.predict(PredictionScenario(horizon_s=v["horizon"], step_s=20.0, illumination=illumination,
                                                        payload_on=payload if payload else None))
    engine.run_for(v["horizon"])
    errors, times, predicted, actual = [], [], [], []
    for t in prediction.times[::3]:
        snap = engine.truth_at(round(t / 2) * 2)
        if snap is None:
            continue
        soc, temp = prediction.value_at(t)
        p = soc if field_name == "soc" else temp
        a = snap.battery_soc_percent if field_name == "soc" else snap.temperature_c
        errors.append(p - a)
        times.append(t)
        predicted.append(p)
        actual.append(a)
    return engine, prediction, errors, {"Predicted": (times, predicted), "Actual (truth)": (times, actual)}


def _predict_soc(v: dict[str, Any]) -> ExperimentResult:
    engine, prediction, errors, series = _prediction_run(v, IlluminationScenario.ORBIT_SCHEDULE, "soc")
    close(engine)
    return ExperimentResult(
        [("Prediction made at", f"t = {prediction.made_at:.0f} s"), ("Predicted final SOC", f"{prediction.final_soc:.3f} %"),
         ("Predicted minimum SOC", f"{prediction.min_soc:.3f} %"),
         ("Actual final SOC", f"{series['Actual (truth)'][1][-1]:.3f} %"),
         ("Max |error|", f"{max(map(abs, errors)):.3f} %"), ("Assumptions", "; ".join(prediction.assumptions[:3]))],
        "The forecast stays within about 1–2 % of what really happens over the horizon.",
        "Prediction error grows with the horizon because small model errors accumulate. That is why the twin "
        "re-synchronises with every packet and re-predicts regularly.",
        [Check("Max error < 2 %", max(map(abs, errors)) < 2.0, f"{max(map(abs, errors)):.3f} %")], series, "%")


def _eclipse(v: dict[str, Any]) -> ExperimentResult:
    engine, prediction, errors, series = _prediction_run({"horizon": 3000.0, "payload": v["payload"]},
                                                         IlluminationScenario.ORBIT_SCHEDULE, "soc")
    ecl = prediction.eclipse
    actual_exit = None
    if ecl.exit_time_s is not None:
        snap = engine.truth_at(round(ecl.exit_time_s / 2) * 2)
        actual_exit = snap.battery_soc_percent if snap else None
    close(engine)
    error = (ecl.soc_at_exit - actual_exit) if ecl.soc_at_exit is not None and actual_exit is not None else None
    return ExperimentResult(
        [("Predicted eclipse", f"{ecl.entry_time_s:.0f} s → {ecl.exit_time_s:.0f} s" if ecl.entry_time_s is not None else "none"),
         ("Predicted SOC entry → exit", f"{ecl.soc_at_entry:.2f} % → {ecl.soc_at_exit:.2f} %" if ecl.soc_at_exit else "—"),
         ("Predicted depth of discharge", f"{ecl.depth_of_discharge_percent:.2f} %" if ecl.depth_of_discharge_percent else "—"),
         ("Average deficit", f"{ecl.average_deficit_w:.2f} W" if ecl.average_deficit_w else "—"),
         ("Actual SOC at eclipse exit", f"{actual_exit:.2f} %" if actual_exit is not None else "—")],
        "Depth of discharge ≈ deficit × eclipse duration ÷ capacity; prediction close to reality.",
        "Knowing the depth of discharge before the eclipse lets operators decide whether the payload can stay on.",
        [Check("Eclipse predicted", ecl.entry_time_s is not None, ""),
         Check("SOC at exit within 2 %", error is not None and abs(error) < 2.0, f"{error}")], series, "%")


def _thermal(v: dict[str, Any]) -> ExperimentResult:
    engine, prediction, errors, series = _prediction_run(v, IlluminationScenario.ORBIT_SCHEDULE, "temperature")
    close(engine)
    return ExperimentResult(
        [("Predicted range", f"{prediction.min_temperature:.2f} … {prediction.max_temperature:.2f} °C"),
         ("Max |error|", f"{max(map(abs, errors)):.2f} K"), ("RMS error", f"{_rms(errors):.2f} K")],
        "Temperature follows the orbit; the single-node model stays within a few kelvin.",
        "Thermal behaviour is slow, so it is predictable — but the twin's thermal parameters are estimates, and "
        "the error reveals where the model is too simple.",
        [Check("Max error < 4 K", max(map(abs, errors)) < 4.0, f"{max(map(abs, errors)):.2f} K")], series, "°C")


def _power_anomaly(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(120)
    engine.faults.set_additional_load(v["extra"])
    injected = engine.time_s
    detected = None
    for _ in range(300):
        engine.step()
        if "power:load" in engine.twin.detector.active:
            detected = engine.twin.detector.active["power:load"]
            break
    threshold = engine.twin.detector.thresholds.load_residual_w
    close(engine)
    should = v["extra"] > threshold * 1.2
    return ExperimentResult(
        [("Extra load injected", f"{v['extra']:g} W at t = {injected:.0f} s"), ("Detection threshold", f"{threshold:g} W"),
         ("Detected", f"after {detected.first_detected - injected:.0f} s — {detected.description}" if detected else "no"),
         ("Residual", f"{detected.residual:+.2f} W" if detected and detected.residual is not None else "—")],
        f"Detected within seconds when the extra load exceeds {threshold:g} W; ignored when smaller.",
        "The twin knows what the load should be for the current mode. A persistent residual (measured − expected) "
        "is evidence of a fault — for example a stuck heater or a short circuit.",
        [Check("Detection matches the threshold", (detected is not None) == should or abs(v["extra"] - threshold) < threshold * 0.3,
               f"extra {v['extra']:g} W vs threshold {threshold:g} W")])


def _sensor_anomaly(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(60)
    fault = SensorFault[v["fault"]]
    engine.faults.set_sensor_fault(v["channel"], fault, bias=v["bias"])
    engine.run_for(v["duration"])
    raised = [a for a in engine.twin.detector.log if a.first_detected >= 60]
    close(engine)
    return ExperimentResult(
        [("Fault", f"{v['channel']} {fault.value}" + (f" ({v['bias']:+g})" if fault is SensorFault.BIAS else "")),
         ("Anomalies raised", "; ".join(f"[{a.category}] {a.title} at t={a.first_detected:.0f} s" for a in raised) or "none")],
        "A STUCK, INVALID or large BIAS fault produces a SENSOR (or MODEL) anomaly.",
        "The twin cross-checks sensors against each other and against its models. Note the firmware alone would "
        "keep reporting a stuck value as 'valid'.",
        [Check("Anomaly raised", bool(raised) or (fault is SensorFault.BIAS and abs(v["bias"]) < 3), f"{len(raised)}")])


def _stale(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.ground.write("sampling_period_s", int(v["period"]), 0.0)
    engine.run_for(60 + 3 * v["period"])
    sync = engine.twin.sync
    engine.faults.set_link_connected(False)
    cut = sync.latest.sampled_at if sync.latest else engine.time_s
    marks: dict[str, float] = {}
    for _ in range(int(10 * v["period"] + 30)):
        engine.step()
        f = sync.freshness(engine.time_s).value
        marks.setdefault(f, engine.time_s - cut)
        if "comm:stale" in engine.twin.detector.active:
            marks.setdefault("anomaly", engine.time_s - cut)
    fresh_th, stale_th = sync.fresh_threshold_s(), sync.stale_threshold_s()
    close(engine)
    return ExperimentResult(
        [("Sampling period", f"{v['period']:g} s"), ("Fresh threshold", f"{fresh_th:g} s"), ("Stale threshold", f"{stale_th:g} s"),
         ("Became AGING after", f"{marks.get('Aging', float('nan')):.0f} s"),
         ("Became STALE after", f"{marks.get('Stale', float('nan')):.0f} s"),
         ("Stale-telemetry anomaly after", f"{marks.get('anomaly', float('nan')):.0f} s")],
        "AGING after 2.5 × period, STALE after 6 × period (measured from the last sample time).",
        "Freshness depends on the promise the satellite makes: 30 s old data is fresh at 60 s sampling but stale at 1 s.",
        [Check("AGING at the fresh threshold", abs(marks.get("Aging", -99) - fresh_th) <= 1.01, ""),
         Check("STALE at the stale threshold", abs(marks.get("Stale", -99) - stale_th) <= 1.01, "")])


def _loss_run(v: dict[str, Any]):
    engine = isolated_engine(timestep_s=2.0)
    engine.run_for(120)
    engine.faults.set_link_connected(False)
    start = engine.time_s
    times, errors, uncertainty = [], [], []
    for _ in range(int(v["outage"] / 2)):
        engine.step()
        est = engine.twin.estimate
        truth = engine.truth_history[-1].battery_soc_percent
        times.append(engine.time_s - start)
        errors.append(est.soc_percent - truth)
        uncertainty.append(est.soc_uncertainty_percent)
    return engine, times, errors, uncertainty


def _loss_estimation(v: dict[str, Any]) -> ExperimentResult:
    engine, times, errors, uncertainty = _loss_run(v)
    basis = engine.twin.estimate.basis
    close(engine)
    within = sum(1 for e, u in zip(errors, uncertainty) if abs(e) <= u + 0.5) / len(errors)
    return ExperimentResult(
        [("Outage", f"{v['outage']:g} s"), ("Estimate basis during outage", basis),
         ("Final error vs truth", f"{errors[-1]:+.3f} %"), ("Uncertainty start → end", f"± {uncertainty[0]:.2f} → ± {uncertainty[-1]:.2f} %"),
         ("Error inside the uncertainty band", f"{within:.0%} of the time")],
        "Without telemetry the twin keeps propagating its models; the error grows slowly and the uncertainty band "
        "widens honestly.",
        "This is the key capability a traditional ground display lacks: an evidence-based estimate of the present "
        "state during loss of signal, with a stated uncertainty.",
        [Check("Uncertainty grows during the outage", uncertainty[-1] > uncertainty[0], ""),
         Check("Error stays within 3 %", max(map(abs, errors)) < 3.0, f"{max(map(abs, errors)):.3f} %")],
        {"Estimate − truth": (times, errors), "+ uncertainty": (times, uncertainty),
         "− uncertainty": (times, [-u for u in uncertainty])}, "%")


def _reconcile(v: dict[str, Any]) -> ExperimentResult:
    engine, _times, errors, _u = _loss_run(v)
    engine.faults.set_link_connected(True)
    engine.run_for(30)
    records = list(engine.twin.reconciliations)
    after = engine.twin.estimate.soc_percent - engine.truth_history[-1].battery_soc_percent
    close(engine)
    rec = records[-1] if records else None
    return ExperimentResult(
        [("Reconciliation", f"gap {rec.gap_s:.0f} s" if rec else "none"),
         ("Model vs observed SOC", f"{rec.model_soc:.3f} % vs {rec.observed_soc:.3f} % (error {rec.soc_error:+.3f} %)" if rec and rec.observed_soc is not None else "—"),
         ("Temperature", f"{rec.model_temperature:.2f} vs {rec.observed_temperature:.2f} °C" if rec and rec.observed_temperature is not None else "—"),
         ("Error before / after", f"{errors[-1]:+.3f} % → {after:+.3f} %")],
        "On the first frame after the gap the twin records how far its model drifted, then corrects to the measurement.",
        "Reconciliation turns every outage into a free model-validation experiment: the drift tells you how good "
        "the model is. Note: after correction the error against the truth can even grow slightly — the twin now "
        "trusts a noisy measurement more than its (here very accurate) model.",
        [Check("Reconciliation recorded", rec is not None, ""),
         Check("Estimate within 1 % of truth after reconnect", abs(after) < 1.0, f"{after:+.3f} %")])


def _architectures(v: dict[str, Any]) -> ExperimentResult:
    out = {}
    for mode in (ArchitectureMode.TRADITIONAL, ArchitectureMode.DIGITAL_TWIN):
        engine = isolated_engine(architecture=mode, timestep_s=2.0)
        engine.run_for(120)
        engine.faults.set_link_connected(False)
        engine.run_for(v["outage"])
        truth = engine.truth_history[-1].battery_soc_percent
        shown = _display(engine, "EST_SOC") if mode is ArchitectureMode.DIGITAL_TWIN else _display(engine, "BATT_SOC")
        out[mode] = (shown, truth, engine.ground.data_age(engine.time_s))
        close(engine)
    t, d = out[ArchitectureMode.TRADITIONAL], out[ArchitectureMode.DIGITAL_TWIN]
    return ExperimentResult(
        [("True SOC at the end", f"{t[1]:.3f} %"),
         ("Traditional display", f"{t[0]:.3f} % (last packet, {t[2]:.0f} s old) — error {t[0] - t[1]:+.3f} %"),
         ("Digital Twin display", f"{d[0]:.3f} % (estimated now) — error {d[0] - d[1]:+.3f} %")],
        "After a long outage the traditional display is frozen at the last packet; the twin's estimate is much closer.",
        "Both architectures receive identical telemetry. The difference is entirely in what the ground does with it.",
        [Check("Twin closer to the truth", abs(d[0] - d[1]) < abs(t[0] - t[1]),
               f"{abs(d[0] - d[1]):.3f} % vs {abs(t[0] - t[1]):.3f} %")])


def _what_if(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine()
    engine.run_for(120)
    before = copy.deepcopy(engine.twin.estimate)
    truth_before = engine.hardware.battery.soc_percent
    params = copy.deepcopy(engine.twin.params)
    scenario = replace(engine.twin.scenario, horizon_s=v["horizon"], payload_on=v["payload"] == "on",
                       additional_load_w=v["extra"])
    result = engine.twin.what_if(params, scenario)
    unchanged = engine.twin.estimate == before and engine.hardware.battery.soc_percent == truth_before
    close(engine)
    return ExperimentResult(
        [("Scenario", f"payload {v['payload']}, +{v['extra']:g} W, {v['horizon'] / 60:.0f} min"),
         ("Minimum SOC", f"{result.min_soc:.2f} %"), ("Final SOC", f"{result.final_soc:.2f} %"),
         ("Energy deficit", f"{result.energy_deficit_wh:.2f} Wh"),
         ("Time to 30 %", f"{result.time_to_threshold_s / 60:.0f} min" if result.time_to_threshold_s is not None else "not reached"),
         ("Twin and satellite after the run", "unchanged" if unchanged else "CHANGED")],
        "A forecast for the hypothetical scenario — while the twin's state and the satellite stay untouched.",
        "What-if analysis runs on deep copies. Engineers can ask 'what if we keep the payload on through the "
        "eclipse?' without risking the spacecraft.",
        [Check("Nothing changed", unchanged, "")],
        {"What-if SOC": (result.times, result.soc)}, "%")


def _validate(v: dict[str, Any]) -> ExperimentResult:
    engine = isolated_engine(timestep_s=2.0)
    engine.run_for(v["duration"])
    records = [r for r in engine.twin.validator.records if r.status == "VALIDATED"]
    soc = [r.soc_error for r in records if r.soc_error is not None]
    temp = [r.temperature_error for r in records if r.temperature_error is not None]
    close(engine)
    return ExperimentResult(
        [("Predictions validated", str(len(records))), ("Mean |SOC error|", f"{sum(map(abs, soc)) / len(soc):.4f} %" if soc else "—"),
         ("Mean |temperature error|", f"{sum(map(abs, temp)) / len(temp):.3f} K" if temp else "—")],
        "Short-horizon predictions are stored and scored when the matching telemetry arrives.",
        "A twin must earn trust by being checked continuously against later measurements — this is model "
        "validation in operation.",
        [Check("Predictions validated", bool(records), str(len(records))),
         Check("Mean SOC error < 1 %", bool(soc) and sum(map(abs, soc)) / len(soc) < 1.0, "")],
        {"SOC prediction error": ([r.target_time for r in records if r.soc_error is not None], soc)}, "%")


def _d(key, title, objective, background, prerequisites, files, parameters, procedure, expected, equations, sources,
       modifications, verification, runner) -> ExperimentDefinition:
    return ExperimentDefinition(key, LEVEL, title, objective, background, prerequisites,
                                ["Digital Twin", "Communication", "Software"], files, parameters, procedure, expected,
                                equations, sources, modifications, verification, [MODEL_NOTE], runner)


TWIN = "digital_twin/satellite_twin.py"
EXPERIMENTS = [
    _d("dt_intro", "Introduce the Digital Twin", "See what a twin adds to the same telemetry.",
       "In Traditional mode the ground displays decoded packets. In Digital Twin mode telemetry first updates a model "
       "that estimates the present and predicts the future.", ["Generate telemetry"], [TWIN, "software/ground_station.py"],
       [Parameter("duration", "Run for", 300.0, 60, 3600, "s")], ["Run both architectures with the same seed", "Compare displays"],
       "Identical truth; extra estimate and forecast with the twin.", ["x̂(t) = model(x̂(t₀), u, t − t₀)"],
       [(TWIN, "SatelliteTwin.ingest"), ("software/ground_station.py", "GroundStation.current_view")],
       ["Switch architecture in the main window and watch the routing animation"], ["Truth unchanged", "Forecast only with twin"], _intro),
    _d("dt_sync", "Synchronize observed state", "Watch the twin go from unsynchronised to synchronised.",
       "Each valid frame corrects the model state; status depends on the age of the latest observation.",
       ["Introduce the Digital Twin"], [TWIN, "digital_twin/state_synchronization.py"],
       [Parameter("latency", "Link latency", 2.0, 0, 30, "s"), Parameter("duration", "Run for", 60.0, 20, 600, "s")],
       ["Set a latency", "Run", "Read the status timeline"], "First sync shortly after the first frame arrives.",
       ["x̂ ← x̂ + K·(z − x̂)"], [("digital_twin/state_synchronization.py", "StateSynchronizer.apply")],
       ["Increase latency to 30 s"], ["Synchronised", "Causality"], _sync),
    _d("dt_compare", "Compare measured and estimated states", "Quantify the twin's estimation error.",
       "The estimate blends model propagation with measurements; the simulator also knows the truth.",
       ["Synchronize observed state"], [TWIN], [Parameter("duration", "Run for", 900.0, 120, 6000, "s")],
       ["Run", "Compare estimate, measurement and truth"], "RMS error well below 1 %.", ["RMS = √(Σe²/N)"],
       [(TWIN, "SatelliteTwin.advance")], ["Change soc_gain in the twin window"], ["RMS < 1 %"], _compare),
    _d("dt_predict_soc", "Predict future battery SOC", "Forecast SOC and compare with what actually happens.",
       "The twin propagates its battery and power models forward under stated assumptions.",
       ["Compare measured and estimated states"], ["digital_twin/prediction.py"],
       [Parameter("horizon", "Horizon", 1800.0, 300, 6000, "s"), Parameter("payload", "Payload", "off", choices=("off", "on"))],
       ["Predict at t=60 s", "Run the real system for the horizon", "Compare"], "Max error below 2 %.",
       ["SOC(t+Δt) = SOC(t) + P_net·Δt·η / C"], [("digital_twin/prediction.py", "predict")],
       ["Set a wrong capacity in the twin parameters"], ["Max error < 2 %"], _predict_soc),
    _d("dt_eclipse", "Predict eclipse discharge", "Forecast depth of discharge across the next eclipse.",
       "With the orbit schedule the twin knows when eclipse starts and how long it lasts.",
       ["Predict future battery SOC"], ["digital_twin/prediction.py"],
       [Parameter("payload", "Payload during the eclipse", "off", choices=("off", "on"))],
       ["Predict 3000 s ahead", "Compare SOC at eclipse exit"], "Prediction within 2 % at eclipse exit.",
       ["DoD = P_deficit · T_eclipse / C"], [("digital_twin/prediction.py", "predict")],
       ["Turn the payload on before the eclipse"], ["Eclipse predicted", "Exit SOC within 2 %"], _eclipse),
    _d("dt_thermal", "Perform thermal prediction", "Forecast temperature across the orbit.",
       "A single-node thermal model with absorbed sunlight, internal dissipation and radiation to space.",
       ["Read temperature"], ["digital_twin/thermal_model.py"], [Parameter("horizon", "Horizon", 3000.0, 300, 6000, "s")],
       ["Predict", "Run", "Compare temperatures"], "Error of a few kelvin.", ["C·dT/dt = Q_in − εσA(T⁴ − T_s⁴)"],
       [("digital_twin/thermal_model.py", "propagate_temperature")], ["Change the heat capacity parameter"],
       ["Max error < 4 K"], _thermal),
    _d("dt_power_anomaly", "Detect abnormal power consumption", "Inject an unexpected load and watch the detector.",
       "Expected load depends on mode and payload state; a persistent residual raises an anomaly.",
       ["Calculate power balance"], ["digital_twin/anomaly_detection.py"], [Parameter("extra", "Unexpected load", 3.0, 0, 20, "W")],
       ["Run 120 s", "Inject the load", "Measure time to detection"], "Detected above the 1 W threshold.",
       ["r = P_measured − P_expected"], [("digital_twin/anomaly_detection.py", "AnomalyDetector.evaluate")],
       ["Try 0.5 W and 1.5 W", "Change load_residual_w"], ["Detection vs threshold"], _power_anomaly),
    _d("dt_sensor_anomaly", "Detect sensor anomalies", "Break a sensor and see how the twin notices.",
       "Stuck, invalid and biased sensors are found by range checks, cross-checks and model residuals.",
       ["Introduce sensor noise"], ["digital_twin/anomaly_detection.py", "hardware/sensors.py"],
       [Parameter("channel", "Sensor", "TEMP_OBC", choices=("TEMP_OBC", "TEMP_BATT", "BATT_SOC")),
        Parameter("fault", "Fault", "BIAS", choices=("STUCK", "BIAS", "INVALID", "NOISY")),
        Parameter("bias", "Bias", 8.0, -50, 50), Parameter("duration", "Observe for", 240.0, 30, 3000, "s")],
       ["Choose a fault", "Run", "Read the anomaly log"], "A SENSOR or MODEL anomaly.", ["|T_obc − T_batt| > 4 °C"],
       [("digital_twin/anomaly_detection.py", "AnomalyDetector.evaluate")], ["Bias of 3 °C — detected?"], ["Anomaly raised"],
       _sensor_anomaly),
    _d("dt_stale", "Analyse stale telemetry", "Measure when data becomes aging and stale.",
       "Freshness thresholds are multiples of the sampling period the satellite reports.",
       ["Disconnect and reconnect communication"], ["digital_twin/state_synchronization.py"],
       [Parameter("period", "Sampling period", 5, 1, 30, "s")], ["Set the period", "Cut the link", "Time the transitions"],
       "AGING at 2.5×, STALE at 6× the period.", ["fresh ⇔ age ≤ 2.5·Δt", "stale ⇔ age > 6·Δt"],
       [("digital_twin/state_synchronization.py", "StateSynchronizer.freshness")], ["Change FRESH_FACTOR in config.py"],
       ["AGING threshold", "STALE threshold"], _stale),
    _d("dt_loss", "Continue model estimation during communication loss", "Watch the estimate and its uncertainty during an outage.",
       "Without measurements the twin propagates models only; uncertainty grows with time.",
       ["Analyse stale telemetry"], [TWIN], [Parameter("outage", "Outage", 1200.0, 120, 6000, "s")],
       ["Cut the link", "Compare estimate with truth", "Watch the band widen"], "Slow drift inside a widening band.",
       ["σ(t) = σ₀ + k·t"], [(TWIN, "SatelliteTwin.advance")], ["Make the twin's capacity 10 % wrong"],
       ["Uncertainty grows", "Error < 3 %"], _loss_estimation),
    _d("dt_reconcile", "Reconcile state after communication recovery", "Measure model drift when the link returns.",
       "The first frame after a gap is compared with the model before correcting.",
       ["Continue model estimation during communication loss"], [TWIN], [Parameter("outage", "Outage", 900.0, 120, 6000, "s")],
       ["Cut the link", "Reconnect", "Read the reconciliation record"], "A record of the drift, then a corrected estimate.",
       ["drift = z − x̂"], [(TWIN, "SatelliteTwin.ingest")], ["Inject extra load during the outage"],
       ["Record exists", "Close to truth after reconnect"], _reconcile),
    _d("dt_architectures", "Compare traditional and Digital Twin architectures", "Same outage, two architectures, two answers.",
       "Traditional ground software can only show the last packet; the twin estimates the present.",
       ["Introduce the Digital Twin"], ["simulation/engine.py", "software/ground_station.py"],
       [Parameter("outage", "Outage", 1500.0, 120, 6000, "s")], ["Run both with an outage", "Compare displayed SOC to truth"],
       "The twin's value is closer to the truth.", ["error = displayed − true"],
       [("simulation/engine.py", "SimulationEngine.set_architecture")], ["Try a short outage — is the twin still better?"],
       ["Twin closer"], _architectures),
    _d("dt_what_if", "Perform independent what-if simulations", "Ask a hypothetical question without touching anything.",
       "What-if runs use deep copies of the twin's parameters and state.", ["Predict future battery SOC"],
       [TWIN, "digital_twin/prediction.py"],
       [Parameter("payload", "Payload", "on", choices=("on", "off")), Parameter("extra", "Extra load", 2.0, 0, 20, "W"),
        Parameter("horizon", "Horizon", 5400.0, 600, 20000, "s")],
       ["Choose a scenario", "Run the what-if", "Confirm the twin and satellite are unchanged"],
       "A forecast; nothing changed.", ["same equations as prediction"], [(TWIN, "SatelliteTwin.what_if")],
       ["Find the largest load that keeps SOC above 30 %"], ["Nothing changed"], _what_if),
    _d("dt_validate", "Compare predictions with subsequent measurements", "Score the twin's own predictions.",
       "Short-horizon predictions are stored and matched with telemetry that arrives later.",
       ["Predict future battery SOC"], ["digital_twin/prediction.py"], [Parameter("duration", "Run for", 1800.0, 600, 6000, "s")],
       ["Run", "Read validated predictions and their errors"], "Errors well below 1 %.", ["e = ŷ(t) − z(t)"],
       [("digital_twin/prediction.py", "PredictionValidator.validate")], ["Shorten the validation horizon"],
       ["Validated", "Mean error < 1 %"], _validate),
]
