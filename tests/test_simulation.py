"""Simulation engine: determinism, reset, bounded histories, events, architecture switching."""

import unittest

from experiments.framework import close, isolated_engine
from simulation.engine import ArchitectureMode


class EngineTests(unittest.TestCase):
    def test_deterministic_replay(self):
        a, b = isolated_engine(seed=7), isolated_engine(seed=7)
        a.run_for(600)
        b.run_for(600)
        self.assertEqual(a.truth_history[-1], b.truth_history[-1])
        self.assertEqual(a.downlink.stats, b.downlink.stats)
        close(a)
        close(b)

    def test_different_seed_different_noise(self):
        a, b = isolated_engine(seed=1), isolated_engine(seed=2)
        a.run_for(60)
        b.run_for(60)
        self.assertNotEqual(a.firmware.measurements["BATT_V"].raw, b.firmware.measurements["BATT_V"].raw)
        close(a)
        close(b)

    def test_reset_restores_initial_state(self):
        engine = isolated_engine()
        first = engine.truth_history[-1]
        engine.run_for(300)
        engine.reset()
        self.assertEqual(engine.time_s, 0.0)
        self.assertEqual(engine.truth_history[-1].battery_soc_percent, first.battery_soc_percent)
        close(engine)

    def test_histories_are_bounded(self):
        engine = isolated_engine()
        engine.run_for(60)
        self.assertIsNotNone(engine.truth_history.maxlen)
        self.assertIsNotNone(engine.downlink.traces.maxlen)
        close(engine)

    def test_events_published_with_source(self):
        engine = isolated_engine()
        engine.run_for(20)
        events = engine.bus.history()
        self.assertTrue(events)
        self.assertTrue(all(e.module.endswith(".py") for e in events))
        close(engine)

    def test_architecture_switch_changes_routing(self):
        engine = isolated_engine(architecture=ArchitectureMode.TRADITIONAL)
        engine.run_for(30)
        self.assertNotIn("Digital Twin", engine.ground.route_description())
        engine.set_architecture(ArchitectureMode.DIGITAL_TWIN)
        engine.run_for(30)
        self.assertIn("Digital Twin", engine.ground.route_description())
        close(engine)


if __name__ == "__main__":
    unittest.main()
