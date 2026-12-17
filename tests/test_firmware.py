"""Firmware: drivers, safety rules, command handling, watchdog and autonomous protection."""

import unittest

from communication.icd import CommandCode, OperatingMode
from experiments.framework import close, illumination_choice, isolated_engine
from firmware.device_drivers import AdcVoltageDriver, Measurement, MeasurementQuality
from firmware.safety_manager import SafetyManager


def _m(channel, value):
    return Measurement(channel, value, "", 0, 0.0, MeasurementQuality.VALID, "test", "-", 0, "-")


class DriverTests(unittest.TestCase):
    def test_adc_voltage_conversion(self):
        self.assertAlmostEqual(AdcVoltageDriver().convert(3000), 3000 / 4095 * 3.3 * 3, places=9)
        self.assertAlmostEqual(AdcVoltageDriver().convert(0), 0.0)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.safety = SafetyManager()
        self.ok = {"BATT_SOC": _m("BATT_SOC", 70), "BATT_V": _m("BATT_V", 7.8), "TEMP_OBC": _m("TEMP_OBC", 20)}

    def test_payload_allowed_when_healthy(self):
        self.assertTrue(self.safety.check_command(CommandCode.PAYLOAD_ON, {}, OperatingMode.NOMINAL, self.ok).allowed)

    def test_payload_rejected_on_low_soc(self):
        low = dict(self.ok, BATT_SOC=_m("BATT_SOC", 35))
        decision = self.safety.check_command(CommandCode.PAYLOAD_ON, {}, OperatingMode.NOMINAL, low)
        self.assertFalse(decision.allowed)
        self.assertIn("40", decision.reason)

    def test_payload_rejected_in_safe_mode(self):
        self.assertFalse(self.safety.check_command(CommandCode.PAYLOAD_ON, {}, OperatingMode.SAFE, self.ok).allowed)


class OnboardTests(unittest.TestCase):
    def test_command_executes_and_is_acknowledged(self):
        engine = isolated_engine()
        engine.run_for(20)
        record = engine.ground.control(CommandCode.SET_SAMPLING, {"period_s": 3}, engine.time_s)
        engine.run_for(30)
        self.assertEqual(record.outcome, "EXECUTED")
        self.assertEqual(engine.firmware.sampling_period_s, 3)
        self.assertIn("ACKNOWLEDGED", record.stages)
        close(engine)

    def test_watchdog_resets_hung_firmware(self):
        engine = isolated_engine()
        engine.run_for(30)
        engine.faults.hang_firmware()
        engine.run_for(20)
        self.assertEqual(engine.truth_history[-1].obc_reset_count, 1)
        self.assertFalse(engine.firmware.hung)
        close(engine)

    def test_autonomous_safe_mode_on_low_battery(self):
        engine = isolated_engine(soc=27, illumination=illumination_choice("eclipse"))
        engine.faults.set_additional_load(6)
        engine.run_for(900)
        self.assertIs(engine.firmware.mode, OperatingMode.SAFE)
        close(engine)

    def test_telemetry_generated_periodically(self):
        engine = isolated_engine()
        engine.run_for(60)
        self.assertGreaterEqual(engine.firmware.telemetry_sent, 10)
        close(engine)


if __name__ == "__main__":
    unittest.main()
