# Data flow

## Telemetry: from a battery to a number on the screen

```text
Battery voltage 7.95 V (truth, hardware/battery.py)
  └► divider ÷3 → 2.65 V at the ADC pin → 12-bit ADC → raw 3289      (hardware/interfaces.py)
      └► AdcVoltageDriver.convert(3289) = 3289/4095 × 3.3 × 3 = 7.951 V (firmware/device_drivers.py)
          └► SafetyManager.validate_measurement → VALID (5.5 … 8.6 V)   (firmware/safety_manager.py)
              └► housekeeping body {"channels": {"BATT_V": {...}}}      (firmware/telemetry_encoder.py)
                  └► CTP frame: header | JSON | CRC-16                 (communication/protocol.py)
                      └► link: latency, loss, corruption …             (communication/link_channel.py)
                          └► receiver: sync, length, CRC, sequence     → ACCEPTED / GAP / DUPLICATE / …
                              ├─ Traditional: ground stores and displays (RECEIVED, with age)
                              └─ Digital Twin: twin corrects its estimate, predicts, checks anomalies;
                                 ground displays RECEIVED + ESTIMATED + FORECAST
```

Each arrow publishes an engineering event on the bus with its module and
function; the event timeline's **Inspect source** opens exactly that code.

## Commands: from a button to a changed satellite

| Stage | Where | What happens |
|---|---|---|
| REQUESTED | `software/ground_station.py` | Operator asks for a command. |
| VALIDATED | `software/command_service.py` | Checked against the ICD (code, parameters, ranges). |
| TRANSMITTED | `simulation/engine.py` | Encoded and put on the uplink (DT mode: via the twin, which may add an advisory). |
| RECEIVED | `firmware/embedded_controller.py` | Frame decoded on board. |
| ACCEPTED | `firmware/command_handler.py` | Safety manager allows it — or the command is REJECTED with a reason. |
| EXECUTED | `firmware/command_handler.py` | Action applied (payload power, mode, sampling …). |
| ACKNOWLEDGED | `software/command_service.py` | Matching ACK (same command ID) received on the ground. |
| RECONCILED | `software/command_service.py` | Later telemetry shows the expected state. |

## Truth, observation, estimate, prediction

| Kind | Source | Who may read it |
|---|---|---|
| Truth | `engine.truth_history` (simulator) | The UI's "truth" overlays and experiments, for teaching only — never the twin or the ground. |
| Observed | Telemetry after the link | Ground and twin. |
| Estimated | Twin propagation + correction | Ground (DT mode). |
| Predicted | Twin forecasts and what-if | Ground (DT mode), validated later against observations. |

## Time

All layers share the engine clock. Telemetry carries the on-board **sampling
time**; freshness is measured from it, not from reception. The twin propagates
its models to the sampling time before correcting, then forward to *now*.
