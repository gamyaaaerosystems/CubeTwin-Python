"""Satellite engineering lifecycle: 18 stages, illustrative review gates and roles.

Content is educational and generic. Actual review names, applicability and
sequencing vary by programme and agency; nothing here is a certification or a
flight-readiness result.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewGate:
    code: str
    name: str
    question: str


@dataclass(frozen=True)
class Stage:
    number: int
    name: str
    phase: str
    purpose: str
    activities: list[str]
    responsibilities: str
    inputs: list[str]
    outputs: list[str]
    deliverables: list[str]
    dependencies: list[str]
    skills: list[str]
    tools: list[str]
    verification: str
    risks: list[str]
    review_criteria: list[str]
    twin_contribution: str
    project_modules: list[str]
    roles: list[str]
    gate: str = ""


GATES = {g.code: g for g in [
    ReviewGate("MCR", "Mission Concept Review", "Is the mission worth doing and is the concept feasible?"),
    ReviewGate("SRR", "System Requirements Review", "Are the requirements complete, verifiable and agreed?"),
    ReviewGate("SDR", "System Definition Review", "Does the architecture satisfy the requirements?"),
    ReviewGate("PDR", "Preliminary Design Review", "Is the preliminary design mature enough to start detailed design?"),
    ReviewGate("CDR", "Critical Design Review", "Is the detailed design ready to build?"),
    ReviewGate("SIR", "System Integration Review", "Are components, procedures and facilities ready for integration?"),
    ReviewGate("TRR", "Test Readiness Review", "Are test articles, procedures and facilities ready for testing?"),
    ReviewGate("SAR", "System Acceptance Review", "Does the built system meet its requirements with acceptable risk?"),
    ReviewGate("ORR", "Operational Readiness Review", "Are the operations team, procedures and ground systems ready?"),
    ReviewGate("FRR", "Flight Readiness Review", "Is the system ready for launch?"),
    ReviewGate("MRR", "Mission Readiness Review", "Where applicable: is the whole mission ready to proceed?"),
]}

GATE_NOTE = ("Illustrative gates based on common aerospace practice. Actual review names, applicability and sequencing "
             "vary by programme; small educational CubeSat projects often combine or tailor them.")

ROLES = {
    "Mission architect": "Defines the mission objectives, concept of operations and top-level trade-offs.",
    "Systems engineer": "Owns requirements, interfaces, budgets (mass, power, link) and the verification plan.",
    "Mechanical engineer": "Structure, mechanisms, mass properties and mechanical environment.",
    "Electronics engineer": "Boards, schematics, layout, component selection and electrical interfaces.",
    "EPS engineer": "Solar arrays, batteries, power conditioning, power budget and protection.",
    "Embedded firmware engineer": "On-board software: drivers, scheduling, safety logic, command handling.",
    "Communication engineer": "Radio, antennas, link budget, protocols and ground-station interfaces.",
    "Software engineer": "Ground software, operations tools, data processing and archiving.",
    "Digital Twin engineer": "Models, synchronisation, prediction, validation and the twin's data pipeline.",
    "Simulation engineer": "Environment, physics and test simulators; model credibility.",
    "Integration engineer": "Assembles subsystems, procedures, harnesses and integration testing.",
    "Test engineer": "Test plans, procedures, facilities and reports (functional and environmental).",
    "Quality engineer": "Processes, non-conformances, configuration control and product assurance.",
    "Mission operations engineer": "Flight procedures, planning, anomaly response and on-orbit operations.",
}

COLLABORATION = (
    "Systems engineers keep everyone consistent: every requirement has an owner and a verification method, and every "
    "interface (electrical, data, mechanical, thermal) has an agreed control document. Discipline engineers design their "
    "part, integration and test engineers prove the parts work together, quality engineers make sure the process is "
    "followed, and operations engineers bring 'how will we fly this?' into every review. The Digital Twin engineer works "
    "across all of them: the twin is built from their models and data, and it feeds back evidence at every stage."
)


def _s(*items: str) -> list[str]:
    return list(items)


STAGES = [
    Stage(1, "Mission concept", "Pre-phase A", "Decide what the mission must achieve and why.",
          _s("Define objectives and stakeholders", "Sketch concepts of operation", "Rough mass/power/cost estimates"),
          "Mission architect leads; systems engineer supports with early budgets.",
          _s("Science or training goals", "Stakeholder needs"), _s("Mission statement", "Candidate concepts"),
          _s("Concept study report"), _s("Funding and stakeholder support"), _s("Systems thinking", "Orbital basics", "Communication"),
          _s("Spreadsheets", "Orbit tools", "Trade-study templates"), "Peer review of assumptions and estimates.",
          _s("Unclear objectives", "Over-ambitious scope"), _s("Objectives clear and measurable", "At least one feasible concept"),
          "A coarse twin (energy and orbit models) can test whether a concept closes its power budget.",
          _s("simulation/environment.py", "hardware/satellite.py"), _s("Mission architect", "Systems engineer"), "MCR"),
    Stage(2, "Mission feasibility", "Phase A", "Show that at least one concept can meet the objectives within constraints.",
          _s("Trade studies", "Preliminary budgets", "Technology readiness assessment", "Risk identification"),
          "Systems engineer leads trades; discipline engineers provide estimates.",
          _s("Concept study", "Constraints (cost, schedule, launch)"), _s("Selected concept", "Risk list"),
          _s("Feasibility report", "Preliminary budgets"), _s("Mission concept"), _s("Trade-off analysis", "Estimation"),
          _s("Spreadsheets", "Simple simulations (e.g. Python)"), "Independent check of budgets and margins.",
          _s("Hidden technology risks", "Optimistic margins"), _s("Budgets close with margin", "Top risks have mitigations"),
          "Early what-if runs explore margins (eclipse length, payload duty cycle) before hardware exists.",
          _s("digital_twin/prediction.py"), _s("Systems engineer", "Mission architect", "EPS engineer", "Communication engineer")),
    Stage(3, "Requirements definition", "Phase A", "Turn objectives into verifiable requirements.",
          _s("Write system and subsystem requirements", "Define verification methods", "Allocate budgets"),
          "Systems engineer owns the requirement set; every requirement gets an owner.",
          _s("Selected concept", "Standards and launcher rules"), _s("Requirements baseline", "Verification matrix"),
          _s("System requirements document", "Interface requirements"), _s("Feasibility results"),
          _s("Requirements writing", "Verification planning"), _s("Requirements management tools", "Spreadsheets"),
          "Every requirement checked for being necessary, unambiguous and verifiable.",
          _s("Untestable requirements", "Missing interface requirements"), _s("Requirements complete and verifiable"),
          "Twin requirements (accuracy, latency, update rate) are written alongside the satellite's.",
          _s("communication/icd.py", "config.py"), _s("Systems engineer", "Quality engineer"), "SRR"),
    Stage(4, "System architecture", "Phase A/B", "Partition the system into subsystems and interfaces.",
          _s("Functional and physical architecture", "Interface definition", "Data and power architecture"),
          "Systems engineer leads; all disciplines review interfaces.",
          _s("Requirements baseline"), _s("Architecture description", "Interface control documents"),
          _s("Architecture document", "Block diagrams", "ICDs"), _s("Requirements"), _s("Architecture modelling", "Interface design"),
          _s("Block-diagram tools", "Model-based systems engineering tools"), "Traceability from requirements to architecture elements.",
          _s("Interfaces defined too late", "Single points of failure"), _s("All requirements allocated", "Interfaces defined"),
          "The twin's own architecture (data flow, synchronisation points) is defined here.",
          _s("hardware/interfaces.py", "communication/icd.py", "simulation/engine.py"),
          _s("Systems engineer", "Digital Twin engineer", "Communication engineer"), "SDR"),
    Stage(5, "Preliminary design", "Phase B", "Choose design solutions for every subsystem.",
          _s("Component selection", "Preliminary analyses (power, thermal, link)", "Breadboards and prototypes"),
          "Discipline engineers design; systems engineer manages budgets and margins.",
          _s("Architecture", "ICDs"), _s("Preliminary design", "Updated budgets"), _s("Design and analysis reports"),
          _s("Architecture"), _s("Analysis", "Prototyping"), _s("CAD", "Circuit simulation", "Thermal analysis tools"),
          "Analyses reviewed; prototypes tested against key requirements.",
          _s("Immature technology", "Budget overruns"), _s("Design meets requirements with margin"),
          "Model parameters (capacity, heat capacity, efficiency) are first estimated from datasheets.",
          _s("hardware/component_catalog.py", "digital_twin/battery_model.py"),
          _s("Electronics engineer", "EPS engineer", "Mechanical engineer", "Simulation engineer"), "PDR"),
    Stage(6, "Detailed design", "Phase C", "Complete the design to the level needed to build it.",
          _s("Detailed drawings and schematics", "Firmware design", "Final analyses"),
          "Discipline engineers complete designs; quality engineer checks processes.",
          _s("Preliminary design"), _s("Build-to documentation"), _s("Drawings", "Schematics", "Software design"),
          _s("PDR closure"), _s("Detailed design", "Documentation"), _s("CAD/ECAD", "Version control", "Static analysis"),
          "Design reviews and analysis cross-checks.", _s("Late design changes", "Incomplete documentation"),
          _s("Design complete", "Producible and testable"),
          "The twin's models are refined to the detailed design and reviewed like any other design artefact.",
          _s("firmware/embedded_controller.py", "digital_twin/thermal_model.py"),
          _s("Electronics engineer", "Embedded firmware engineer", "Mechanical engineer", "Quality engineer"), "CDR"),
    Stage(7, "Hardware development", "Phase C/D", "Build and test the physical units.",
          _s("Manufacturing", "Board bring-up", "Unit testing"), "Electronics and mechanical engineers; quality oversight.",
          _s("Build-to documentation"), _s("Tested units"), _s("Hardware units", "Unit test reports"), _s("CDR"),
          _s("Assembly", "Measurement", "Debugging"), _s("Oscilloscopes", "Power supplies", "Test fixtures"),
          "Unit tests against unit requirements.", _s("Manufacturing defects", "Supply delays"),
          _s("Units pass acceptance tests"), "Measured unit data calibrate the twin's parameters.",
          _s("hardware/"), _s("Electronics engineer", "Mechanical engineer", "EPS engineer", "Quality engineer")),
    Stage(8, "Firmware development", "Phase C/D", "Implement and verify on-board software.",
          _s("Drivers and hardware abstraction", "Scheduling and safety logic", "Command handling", "Unit and hardware-in-the-loop tests"),
          "Embedded firmware engineer; test engineer for independent verification.",
          _s("Software requirements", "Hardware interfaces"), _s("Verified firmware builds"), _s("Source", "Test reports"),
          _s("Hardware interface definitions"), _s("Embedded C/Python", "Real-time design", "Testing"),
          _s("Compilers", "Debuggers", "Version control", "Unit-test frameworks"), "Unit, integration and hardware-in-the-loop testing.",
          _s("Timing bugs", "Untested fault paths"), _s("All software requirements verified"),
          "The twin serves as a virtual satellite for firmware testing before hardware exists.",
          _s("firmware/"), _s("Embedded firmware engineer", "Test engineer")),
    Stage(9, "Application software development", "Phase C/D", "Build the ground and operations software.",
          _s("Telemetry display and archiving", "Command tools", "Analysis"), "Software engineer with operations input.",
          _s("Operations concept", "ICD"), _s("Ground software"), _s("Software releases", "User manuals"), _s("ICD"),
          _s("Software engineering", "Data handling", "UI design"), _s("Python", "Databases", "Version control"),
          "Tests with recorded and simulated telemetry.", _s("ICD mismatches", "Usability problems"),
          _s("Operations scenarios executed successfully"), "Ground software is tested against the twin's simulated telemetry.",
          _s("software/", "ui/"), _s("Software engineer", "Mission operations engineer")),
    Stage(10, "Digital Twin development", "Phase C/D", "Build, synchronise and validate the twin.",
          _s("Model implementation", "Synchronisation", "Prediction and anomaly detection", "Validation against test data"),
          "Digital Twin engineer with simulation and discipline engineers.",
          _s("Design models", "Unit test data"), _s("Validated twin"), _s("Twin software", "Validation report"),
          _s("Detailed design", "Test data"), _s("Modelling", "Estimation", "Software"), _s("Python", "Simulation tools"),
          "Model predictions compared with independent measurements.", _s("Over-trusting unvalidated models"),
          _s("Accuracy requirements met on independent data"),
          "This is where the twin itself is built — this application teaches exactly this stage.",
          _s("digital_twin/"), _s("Digital Twin engineer", "Simulation engineer", "Systems engineer")),
    Stage(11, "Subsystem integration", "Phase D", "Combine units into working subsystems.",
          _s("Assembly", "Interface checks", "Subsystem functional tests"), "Integration engineer.",
          _s("Tested units"), _s("Integrated subsystems"), _s("Integration reports"), _s("Units and firmware"),
          _s("Integration", "Troubleshooting"), _s("Harness testers", "Ground support equipment"),
          "Interface and functional tests.", _s("Interface mismatches"), _s("Subsystems meet functional requirements"),
          "The twin predicts expected subsystem behaviour; deviations point to integration errors.",
          _s("hardware/eps.py", "firmware/device_drivers.py"), _s("Integration engineer", "Electronics engineer", "Embedded firmware engineer"), "SIR"),
    Stage(12, "System integration", "Phase D", "Assemble the complete satellite.",
          _s("Full assembly", "End-to-end functional tests", "Communication tests with the ground"), "Integration engineer.",
          _s("Integrated subsystems"), _s("Integrated satellite"), _s("System test reports"), _s("Subsystem integration"),
          _s("System testing"), _s("Ground station", "EGSE"), "End-to-end tests from ground command to telemetry.",
          _s("Emergent system behaviour"), _s("All end-to-end functions demonstrated"),
          "End-to-end tests run against both the satellite and the twin, comparing results.",
          _s("simulation/engine.py", "communication/"), _s("Integration engineer", "Communication engineer", "Software engineer")),
    Stage(13, "Verification and validation", "Phase D", "Prove requirements are met (verification) and the mission need is met (validation).",
          _s("Execute verification matrix", "Analysis, inspection, demonstration, test", "Close non-conformances"),
          "Test engineer and systems engineer; quality oversight.", _s("Verification matrix"), _s("Verification evidence"),
          _s("Verification reports"), _s("System integration"), _s("Test design", "Analysis"), _s("Test facilities", "Analysis tools"),
          "Each requirement closed with evidence.", _s("Gaps in verification coverage"), _s("All requirements verified"),
          "The twin supports analysis-based verification of cases that cannot be tested on the ground.",
          _s("tests/"), _s("Test engineer", "Systems engineer", "Quality engineer"), "TRR"),
    Stage(14, "Environmental testing", "Phase D", "Show the satellite survives launch and space environments.",
          _s("Vibration", "Thermal vacuum", "EMC"), "Test engineer with mechanical and thermal engineers.",
          _s("Test-ready satellite"), _s("Environmental test results"), _s("Test reports"), _s("TRR"),
          _s("Environmental testing"), _s("Shaker", "Thermal vacuum chamber"), "Tests per launcher and programme rules.",
          _s("Test damage", "Facility availability"), _s("Passed without unacceptable anomalies"),
          "Thermal-vacuum data validate and recalibrate the twin's thermal model.",
          _s("hardware/thermal.py", "digital_twin/thermal_model.py"), _s("Test engineer", "Mechanical engineer", "Quality engineer")),
    Stage(15, "Acceptance", "Phase D", "Formally accept the satellite as built and verified.",
          _s("Review all evidence", "Close open items"), "Systems engineer and quality engineer.",
          _s("Verification and test evidence"), _s("Acceptance decision"), _s("Acceptance data package"), _s("All testing"),
          _s("Review", "Configuration management"), _s("Document management"), "Review of the acceptance data package.",
          _s("Unresolved non-conformances"), _s("Evidence complete; residual risk accepted"),
          "The twin's validated state becomes the baseline for operations.",
          _s("documentation/"), _s("Systems engineer", "Quality engineer"), "SAR"),
    Stage(16, "Launch readiness", "Phase D", "Prepare satellite, operations and ground for launch.",
          _s("Shipping and integration with the launcher", "Operations rehearsals", "Ground station readiness"),
          "Mission operations and systems engineers.", _s("Accepted satellite"), _s("Readiness decisions"),
          _s("Operations procedures", "Rehearsal reports"), _s("Acceptance"), _s("Operations planning"),
          _s("Ground segment", "Simulators"), "Rehearsals of launch and early operations.",
          _s("Untrained team", "Untested procedures"), _s("Team, procedures and ground systems ready"),
          "Rehearsals use the twin as a training simulator for the operations team.",
          _s("software/", "digital_twin/"), _s("Mission operations engineer", "Systems engineer"), "ORR / FRR"),
    Stage(17, "Mission operations", "Phase E", "Operate the satellite to achieve the mission.",
          _s("Commissioning", "Routine operations", "Anomaly response", "Planning"), "Mission operations engineers.",
          _s("Telemetry", "Plans"), _s("Mission data", "Operations logs"), _s("Data products", "Reports"), _s("Launch"),
          _s("Operations", "Analysis"), _s("Ground software", "Digital Twin"), "Continuous monitoring and trend analysis.",
          _s("Anomalies", "Ageing", "Operator error"), _s("Mission objectives achieved"),
          "The twin estimates the state between passes, predicts eclipse discharge and flags anomalies.",
          _s("software/ground_station.py", "digital_twin/satellite_twin.py"),
          _s("Mission operations engineer", "Digital Twin engineer", "Software engineer"), "MRR (where applicable)"),
    Stage(18, "End-of-life and closeout", "Phase F", "Retire the satellite safely and preserve knowledge.",
          _s("Passivation and disposal", "Data archiving", "Lessons learned"), "Mission operations and systems engineers.",
          _s("Mission status"), _s("Closed mission"), _s("Final report", "Archive"), _s("Mission completion"),
          _s("Planning", "Documentation"), _s("Archives"), "Verification that disposal requirements are met.",
          _s("Debris", "Lost knowledge"), _s("Disposal complete; archive and lessons recorded"),
          "The twin's validation history becomes evidence for the next mission's models.",
          _s("documentation/"), _s("Mission operations engineer", "Systems engineer", "Quality engineer")),
]
