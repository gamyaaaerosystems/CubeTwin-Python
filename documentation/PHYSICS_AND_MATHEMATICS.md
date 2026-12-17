# Physics and mathematics

All models are deliberately simple so they can be checked by hand. Default
values are from `hardware/` and `digital_twin/`.

## Solar power — `hardware/solar_panel.py`
P = G · A · η · max(0, cos θ) · (1 − d)

* G = 1361 W/m² solar irradiance, A = 0.042 m² cell area, η = 0.295, θ = incidence angle, d = degradation.
* Default array: ≈ 14.6 W in full sunlight. In eclipse P = 0.
* Hand check: 1361 × 0.06 × 0.28 × cos 60° = 11.43 W.

## Electrical power balance — `hardware/eps.py`
P_net = P_solar − Σ P_load ;  P_battery = P_net − P_shunt + P_unmet

Loads at the start: OBC 0.9 W, EPS board 0.25 W, transceiver 1.2 W, sensors 0.35 W,
ADCS 0.5 W, payload 0 W (≈ 5 W active plus warm-up). The EPS shunts surplus
when the battery is full and reports unmet demand when it is empty.

## Battery energy — `hardware/battery.py`, `digital_twin/battery_model.py`
E_stored changes by P·Δt, with efficiency on the way in and out:

SOC(t+Δt) = SOC(t) + (P_in · η_c − P_out / η_d) · Δt / 3600 / C · 100

* C = 30 Wh, η_c = η_d = 0.95, limits 3 … 100 %.
* Terminal voltage: V = V_ocv(SOC) + I · R with R = 0.12 Ω (I > 0 while charging).
* Hand check (ideal η): 3 W load for 2100 s from 30 Wh → ΔSOC = −3 × 2100 / 3600 / 30 × 100 = −5.83 %.

## Thermal — `hardware/thermal.py`, `digital_twin/thermal_model.py`
C · dT/dt = max(0, α · G · A_abs − P_solar_exported) + P_dissipated − ε · σ · A_rad · (T⁴ − T_sink⁴)

(sunlight absorbed by the body, minus the part the solar cells export as electricity, plus the electrical
power dissipated inside, minus what is radiated to space)

* C = 3600 J/K, α = 0.7, A_abs = 0.034 m², ε = 0.85, A_rad = 0.14 m², T_sink = −20 °C,
  σ = 5.670374419 × 10⁻⁸ W m⁻² K⁻⁴; temperatures in kelvin inside T⁴.
* Integrated with explicit Euler on the engine time step.
* Equilibrium: set dT/dt = 0 and solve for T (`equilibrium_temperature`).

## Orbit and illumination — `simulation/environment.py`
Period 5640 s (≈ 94 min, 500 km), eclipse 2100 s, initial phase 2940 s (eclipse
begins ≈ 600 s after start). No beta-angle variation.

## Sensors — `hardware/sensors.py`, `firmware/device_drivers.py`
measurement = truth + 𝒩(0, σ²) (+ bias), then quantised by the ADC or I²C device.

* 12-bit ADC: counts = round(V_pin / 3.3 × 4095); battery divider ÷3 ⇒ 1 count ≈ 2.42 mV.
* Quantisation noise σ_q = LSB / √12 ≈ 0.70 mV for battery voltage.
* Faults: BIAS, NOISY (×20 noise), STUCK, INVALID (out of range), MISSING (no response).

## Digital Twin estimation — `digital_twin/satellite_twin.py`
Between packets: propagate with the models. On a packet sampled at t_s:

x̂(t_s) ← x̂(t_s) + K · (z − x̂(t_s)),  K = 0.7 for SOC and temperature,

then propagate to *now*. Uncertainty grows with time without data (≈ 2 %/h for
SOC) and shrinks on correction. Freshness: FRESH if age ≤ 2.5 × sampling period,
STALE if age > 6 × sampling period.

## Prediction — `digital_twin/prediction.py`
The same equations run forward on a copy of the state under a stated scenario
(orbit schedule or forced illumination, payload on/off, extra load), 30 s
steps by default. Outputs: SOC and temperature trajectories, minimum SOC, time
to a threshold, energy deficit and the eclipse response (entry, exit, depth of
discharge). Short-horizon predictions are stored and scored against later
telemetry (`PredictionValidator`).

## Anomaly detection — `digital_twin/anomaly_detection.py`
Residual r = observed − expected, raised when |r| exceeds a threshold for a
number of consecutive samples (persistence 2): load residual 1 W, SOC residual
6 %, temperature sensor disagreement 4 °C, thermal residual 8 °C, stuck sensor
after 8 identical samples, plus staleness.

## Trends — `software/mission_control.py`
Least-squares slope: b = Σ(t − t̄)(v − v̄) / Σ(t − t̄)².
