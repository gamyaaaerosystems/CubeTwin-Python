"""Hardware models: battery, solar, eclipse, payload, sensors, thermal and power balance."""

import math
import unittest

from experiments.framework import close, illumination_choice, isolated_engine
from hardware.battery import open_circuit_voltage, terminal_voltage, update_soc
from hardware.solar_panel import solar_power_physics
from hardware.thermal import lumped_temperature_step


class BatteryTests(unittest.TestCase):
    def test_charging_increases_soc_by_energy_balance(self):
        r = update_soc(30, 80, 14, 6, 1800)
        self.assertAlmostEqual(r.new_soc_percent, 80 + 8 * 0.5 / 30 * 100, places=6)

    def test_discharging_decreases_soc(self):
        r = update_soc(30, 50, 0, 6, 3600)
        self.assertAlmostEqual(r.new_soc_percent, 30.0, places=6)

    def test_soc_limits(self):
        self.assertEqual(update_soc(30, 99, 50, 0, 3600).new_soc_percent, 100.0)
        self.assertEqual(update_soc(30, 1, 0, 50, 3600).new_soc_percent, 0.0)

    def test_efficiency_reduces_stored_energy(self):
        ideal = update_soc(30, 50, 10, 0, 3600).new_soc_percent
        lossy = update_soc(30, 50, 10, 0, 3600, charge_efficiency=0.9).new_soc_percent
        self.assertLess(lossy, ideal)

    def test_ocv_monotonic_and_terminal_drop(self):
        values = [open_circuit_voltage(s) for s in range(0, 101, 5)]
        self.assertTrue(all(b >= a for a, b in zip(values, values[1:])))
        ocv = open_circuit_voltage(60)
        self.assertLess(terminal_voltage(ocv, -10, 0.1), ocv)


class SolarAndThermalTests(unittest.TestCase):
    def test_solar_generation_formula(self):
        p = solar_power_physics(1361, 0.06, 0.28, 60)
        self.assertAlmostEqual(p, 1361 * 0.06 * 0.28 * 0.5, places=6)

    def test_no_power_from_behind(self):
        self.assertEqual(solar_power_physics(1361, 0.06, 0.28, 120), 0.0)

    def test_thermal_step_cools_without_heat(self):
        r = lumped_temperature_step(20, 0, 3600, 0.85, 0.14, -20, 60)
        self.assertLess(r.new_temperature_c, 20)
        sigma = 5.670374419e-8
        expected_out = 0.85 * sigma * 0.14 * ((293.15) ** 4 - (253.15) ** 4)
        self.assertAlmostEqual(r.heat_out_w, expected_out, places=6)


class SatelliteTests(unittest.TestCase):
    def test_power_balance_closes(self):
        for mode in ("sunlight", "eclipse"):
            engine = isolated_engine(illumination=illumination_choice(mode))
            engine.run_for(60)
            s = engine.truth_history[-1]
            net = s.solar_power_w - s.consumed_power_w
            self.assertAlmostEqual(net, s.battery_power_w + s.shunted_power_w - s.unmet_power_w, places=6)
            close(engine)

    def test_eclipse_behaviour(self):
        engine = isolated_engine(timestep_s=5.0)
        engine.run_for(5640)
        eclipse = [s for s in engine.truth_history if not s.in_sunlight]
        self.assertTrue(eclipse)
        self.assertTrue(all(s.solar_power_w == 0 for s in eclipse))
        self.assertAlmostEqual(eclipse[-1].time_s - eclipse[0].time_s + 5, 2100, delta=15)
        close(engine)

    def test_payload_consumption(self):
        engine = isolated_engine()
        engine.run_for(10)
        before = engine.truth_history[-1].consumed_power_w
        engine.firmware.set_payload_power(True, "test")
        engine.run_for(60)
        after = engine.truth_history[-1]
        self.assertEqual(after.payload_state, "ACTIVE")
        self.assertGreater(after.consumed_power_w, before + 2)
        close(engine)

    def test_sensor_noise_is_seeded_and_bounded(self):
        engine = isolated_engine()
        engine.run_for(30)
        m = engine.firmware.measurements["BATT_V"]
        truth = engine.truth_at(m.sampled_at)
        self.assertLess(abs(m.value - truth.battery_voltage_v), 0.05)
        close(engine)


if __name__ == "__main__":
    unittest.main()
