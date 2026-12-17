# CubeTwin Teaching Protocol (CTP)

> **This is not CCSDS.** CTP is a simplified, educational protocol. Real missions
> use standards such as CCSDS Space Packets and TM/TC transfer frames. CTP keeps
> the same ideas in a form you can read in one sitting.

## Frame layout (big-endian)

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 2 | Sync marker | `0x1A 0xCF` |
| 2 | 1 | Version | 1 |
| 3 | 1 | Message type | 1 TELEMETRY, 2 COMMAND, 3 ACK |
| 4 | 1 | Source node | 0x01 satellite, 0x10 ground segment, 0x20 Digital Twin, 0x30 application |
| 5 | 1 | Destination node | as above |
| 6 | 4 | Sequence number | unsigned 32-bit, per sender |
| 10 | 8 | Timestamp | simulation seconds, IEEE-754 double |
| 18 | 2 | Payload length N | bytes |
| 20 | N | Payload | UTF-8 JSON object |
| 20+N | 2 | CRC | CRC-16/CCITT-FALSE over bytes 2 … 19+N |

`struct` format of the header: `>2sBBBBIdH` (20 bytes).

## CRC-16/CCITT-FALSE
Polynomial 0x1021, initial value 0xFFFF, no reflection, no final XOR.
Check value: `crc16_ccitt(b"123456789") == 0x29B1`, identical to the standard
library's `binascii.crc_hqx(data, 0xFFFF)` (verified in `tests/test_communication.py`).

## Receiver verdicts
| Verdict | Meaning | Data used? |
|---|---|---|
| ACCEPTED | valid and the next expected sequence number | yes |
| GAP_DETECTED | valid, but earlier frames are missing | yes (gap recorded) |
| OUT_OF_ORDER | valid but older than the newest seen | no (late) |
| DUPLICATE | sequence number already seen | no |
| CORRUPTED | CRC mismatch | no |
| INVALID | sync, version, length or JSON error | no |

## Telemetry channels (housekeeping)

| Channel | Unit | Valid range | Sensor |
|---|---|---|---|
| BATT_V | V | 5.5 … 8.6 | ADC via ÷3 divider |
| BATT_I | A | −4 … 4 (+ charging) | I²C current monitor |
| BATT_SOC | % | 0 … 100 | I²C fuel gauge |
| SOLAR_P | W | 0 … 30 | I²C power monitor |
| LOAD_P | W | 0 … 30 | I²C power monitor |
| TEMP_BATT | °C | −40 … 85 | ADC thermistor |
| TEMP_OBC | °C | −40 … 85 | I²C digital sensor |
| SUN_SENSOR | fraction | 0 … 1 | ADC coarse sun sensor |

## Commands

| Code | Parameters | Firmware checks (simplified) |
|---|---|---|
| PAYLOAD_ON | — | SOC ≥ 40 %, not SAFE mode, battery ≥ 6.6 V, temperature −15 … 45 °C |
| PAYLOAD_OFF | — | always allowed |
| SET_MODE | mode ∈ SAFE, NOMINAL, SCIENCE | NOMINAL or SCIENCE need SOC ≥ 30 % |
| REQUEST_TELEMETRY | — | — |
| SET_SAMPLING | period_s 1 … 60 | range |
| REQUEST_DIAGNOSTIC | — | — |

Every command carries a command ID; the ACK repeats it with the outcome and reason.

## Link faults
`latency_s`, `loss_probability`, `corruption_probability`,
`duplicate_probability`, `reorder_probability` and connect/disconnect — all
seeded, so a run can be repeated exactly.

## Transports
* **In-process** (default): frames are handed over in memory.
* **Localhost socket**: the same frames travel over TCP on `127.0.0.1` with a
  length prefix. Nothing leaves the computer. Try `communication/socket_demo.py`
  in two terminals.

## Security note
The CONNECT operation issues a demonstration session token. It is a teaching illustration, **not production-grade
security**. Real command links use cryptographic authentication and encryption.
