"""Concepts shown in the About window and the comparison workspace."""

from __future__ import annotations

WHAT_IS = (
    "CubeTwin is a satellite digital engineering learning and experimentation platform that integrates "
    "physical-system representations, embedded firmware, communication interfaces, mathematical models, application "
    "software and Digital Twin technology. This educational application demonstrates a Digital Twin architecture "
    "against a simulated physical system. It is not connected to a real spacecraft and is not certified for mission "
    "operations."
)

ROLES = [
    ("Satellite engineering education", "Teaches hardware, firmware, communication, software and modelling as one system."),
    ("Virtual satellite representation", "A complete simulated 3U CubeSat whose every value can be inspected."),
    ("Hardware abstraction", "Firmware reaches hardware only through a register-level interface."),
    ("Telemetry acquisition", "Sampling, encoding, framing and validating housekeeping data."),
    ("Physical and virtual state synchronization", "The twin corrects its models with timestamped telemetry."),
    ("Engineering simulation", "Deterministic, seeded simulation of power, thermal and link behaviour."),
    ("Physics-based modelling", "Energy balance, solar geometry, radiative heat transfer and sensor models."),
    ("Virtual prototyping", "Change parameters and designs before any hardware exists."),
    ("Predictive analysis", "Forecasts of SOC, eclipse discharge and temperature with stated assumptions."),
    ("Anomaly detection", "Residual-based detection of power, sensor, thermal and communication faults."),
    ("Fault experimentation", "Inject link, sensor, load and firmware faults safely."),
    ("Engineering verification support", "Every prediction is scored against later measurements."),
    ("Lifecycle understanding", "From mission concept to end-of-life, with review gates and roles."),
    ("Digital Twin development education", "A fifteen-chapter path to building your own twin."),
]

DISTINCTIONS = [
    ("3D visualization", "A picture of the object. It may move, but it contains no engineering state or physics.",
     "No data link, no model"),
    ("Digital model", "A model built from design data (e.g. a battery equation). It runs on its own, with no automatic "
     "data from the real object.", "Manual data, both directions"),
    ("Digital shadow", "A model that is updated automatically from the real object's data, but never influences it.",
     "Automatic: object → model"),
    ("Digital Twin", "A synchronised model with automatic data from the object, used to estimate, predict, validate itself "
     "and support decisions that flow back (here: command advice — the firmware keeps the final say).",
     "Automatic both ways (with safeguards)"),
    ("Traditional monitoring software", "Displays decoded telemetry and sends commands. It shows the last value it received "
     "and has no model of the present or the future.", "Displays data; no model"),
    ("Engineering simulator", "Simulates a system for design and testing, usually without live data from a specific "
     "physical unit. CubeTwin's simulated satellite is an engineering simulator; the twin is not.", "No live object"),
]

COMPARISON = [
    ("Shows", "Last decoded value", "Measured value + estimated present state + forecast"),
    ("During loss of signal", "Frozen, ageing values", "Model-only estimate with growing, stated uncertainty"),
    ("Prediction", "None", "Battery SOC, eclipse discharge, temperature"),
    ("Fault detection", "Limit checks on raw values", "Model residuals, cross-checks, staleness"),
    ("What-if analysis", "Not available", "Isolated runs on deep copies"),
    ("Command path", "Ground → uplink → firmware", "Ground → twin (advisory) → uplink → firmware"),
    ("Who validates commands", "Firmware (final)", "Firmware (final) — the twin only advises"),
    ("Self-validation", "None", "Predictions scored against later telemetry"),
    ("Complexity", "Low", "Higher: models, parameters, synchronisation to maintain"),
]
