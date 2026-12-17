# Satellite engineering lifecycle

*From Mission Concept to End-of-Life.* The **Satellite Engineering Lifecycle**
workspace presents eighteen stages on an interactive timeline. For each stage it
shows purpose, activities, responsibilities, inputs, outputs, deliverables,
dependencies, skills, typical tools, verification responsibilities, risks,
review criteria, the Digital Twin's contribution and the related modules in
this project. Content lives in `curriculum/lifecycle.py`.

## Stages

| # | Stage | Phase | Gate at the end |
|---|---|---|---|
| 1 | Mission concept | Pre-phase A | MCR |
| 2 | Mission feasibility | Phase A | — |
| 3 | Requirements definition | Phase A | SRR |
| 4 | System architecture | Phase A/B | SDR |
| 5 | Preliminary design | Phase B | PDR |
| 6 | Detailed design | Phase C | CDR |
| 7 | Hardware development | Phase C/D | — |
| 8 | Firmware development | Phase C/D | — |
| 9 | Application software development | Phase C/D | — |
| 10 | Digital Twin development | Phase C/D | — |
| 11 | Subsystem integration | Phase D | SIR |
| 12 | System integration | Phase D | — |
| 13 | Verification and validation | Phase D | TRR |
| 14 | Environmental testing | Phase D | — |
| 15 | Acceptance | Phase D | SAR |
| 16 | Launch readiness | Phase D | ORR / FRR |
| 17 | Mission operations | Phase E | MRR (where applicable) |
| 18 | End-of-life and closeout | Phase F | — |

## Illustrative review gates

MCR Mission Concept Review · SRR System Requirements Review · SDR System
Definition Review · PDR Preliminary Design Review · CDR Critical Design Review ·
SIR System Integration Review · TRR Test Readiness Review · SAR System
Acceptance Review · ORR Operational Readiness Review · FRR Flight Readiness
Review · MRR Mission Readiness Review (where applicable).

**Actual review names, applicability and sequencing vary by programme.** Small
educational CubeSat projects often combine or tailor them. CubeTwin never
generates flight-readiness or certification results.

## Roles

Mission architect · Systems engineer · Mechanical engineer · Electronics
engineer · EPS engineer · Embedded firmware engineer · Communication engineer ·
Software engineer · Digital Twin engineer · Simulation engineer · Integration
engineer · Test engineer · Quality engineer · Mission operations engineer.

The *Engineering roles* tab describes each role and lists the stages it works in.

## How engineers collaborate

Systems engineers keep the whole consistent: each requirement has an owner and a
verification method, each interface has an agreed control document (here:
`communication/icd.py` and `hardware/interfaces.py`). Discipline engineers design
their parts; integration and test engineers prove the parts work together;
quality engineers ensure the process is followed; operations engineers bring
"how will we fly this?" into every review.

## Where the Digital Twin helps

* **Concept and feasibility** — energy and orbit models test whether concepts close.
* **Design** — model parameters from datasheets; what-if trades before hardware exists.
* **Development and integration** — the twin acts as a virtual satellite for firmware and ground-software testing.
* **Verification** — analysis of cases that cannot be tested on the ground; models recalibrated with test data.
* **Operations** — estimates between passes, eclipse forecasts, anomaly detection, validated predictions.
* **Closeout** — the twin's validation history informs the next mission.
