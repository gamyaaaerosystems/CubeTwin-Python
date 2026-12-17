"""Chapter 01 — Understand the physical system.

Before writing a single model, list what exists physically, what can be
measured, what can be commanded and which quantities describe its state.
Run:  python3 system.py
"""

PHYSICAL_ENTITIES = {
    "battery": "stores energy (Wh); state = state of charge, voltage, temperature",
    "solar_panel": "converts sunlight to electrical power (W)",
    "payload": "the camera the mission exists for; a large electrical load",
    "computer": "runs the firmware; reads sensors, executes commands",
}
SENSORS = {"BATT_V": "battery voltage (V)", "BATT_SOC": "state of charge (%)", "TEMP": "temperature (°C)",
           "SOLAR_P": "solar power (W)"}
ACTUATORS = {"payload_switch": "turns the payload on/off"}
STATE_VARIABLES = ["soc_percent", "temperature_c", "payload_on", "in_sunlight"]

if __name__ == "__main__":
    print("Entities:")
    for name, role in PHYSICAL_ENTITIES.items():
        print(f"  {name:12s} {role}")
    print("Sensors:", ", ".join(SENSORS))
    print("Actuators:", ", ".join(ACTUATORS))
    print("State variables:", ", ".join(STATE_VARIABLES))
