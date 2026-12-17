"""End-to-end behaviour across all layers, plus the experiment catalogue."""

import unittest

from communication.icd import CommandCode
from experiments.catalog import ALL_EXPERIMENTS
from experiments.framework import close, isolated_engine, run
from simulation.engine import ArchitectureMode

FULL_LIFECYCLE = ["REQUESTED", "VALIDATED", "TRANSMITTED", "RECEIVED", "ACCEPTED", "EXECUTED", "ACKNOWLEDGED", "RECONCILED"]


class EndToEndTests(unittest.TestCase):
    def test_command_lifecycle_in_both_architectures(self):
        for mode in ArchitectureMode:
            with self.subTest(mode=mode.name):
                engine = isolated_engine(architecture=mode)
                engine.run_for(20)
                record = engine.ground.control(CommandCode.SET_SAMPLING, {"period_s": 2}, engine.time_s)
                engine.run_for(40)
                self.assertEqual(list(record.stages), FULL_LIFECYCLE)
                close(engine)

    def test_twin_never_changes_the_satellite(self):
        a = isolated_engine(architecture=ArchitectureMode.TRADITIONAL)
        b = isolated_engine(architecture=ArchitectureMode.DIGITAL_TWIN)
        a.run_for(900)
        b.run_for(900)
        self.assertEqual(a.truth_history[-1], b.truth_history[-1])
        close(a)
        close(b)

    def test_firmware_keeps_final_say(self):
        engine = isolated_engine(soc=35, architecture=ArchitectureMode.DIGITAL_TWIN)
        engine.run_for(20)
        record = engine.ground.control(CommandCode.PAYLOAD_ON, {}, engine.time_s)
        engine.run_for(20)
        self.assertEqual(record.outcome, "REJECTED")
        self.assertFalse(engine.truth_history[-1].payload_powered)
        close(engine)

    def test_switch_mid_run_and_reset(self):
        engine = isolated_engine()
        engine.run_for(100)
        engine.set_architecture(ArchitectureMode.TRADITIONAL)
        engine.run_for(100)
        engine.set_architecture(ArchitectureMode.DIGITAL_TWIN)
        engine.run_for(100)
        self.assertGreater(engine.downlink.stats.delivered, 0)
        engine.reset()
        engine.run_for(30)
        self.assertGreater(engine.downlink.stats.delivered, 0)
        close(engine)


class ExperimentCatalogueTests(unittest.TestCase):
    def test_catalogue_complete(self):
        levels = {}
        for e in ALL_EXPERIMENTS:
            levels[e.level] = levels.get(e.level, 0) + 1
            for name in ("objective", "background", "prerequisites", "modules", "files", "parameters", "procedure",
                         "expected", "equations", "sources", "modifications", "verification", "limitations"):
                self.assertTrue(getattr(e, name), f"{e.key}: {name} is empty")
        self.assertEqual(levels, {"Beginner": 10, "Intermediate": 10, "Digital Twin": 14, "Advanced": 8})

    def test_every_experiment_passes_its_checks(self):
        for e in ALL_EXPERIMENTS:
            with self.subTest(experiment=e.key):
                result = run(e)
                self.assertTrue(result.passed, [(c.name, c.detail) for c in result.checks if not c.passed])

    def test_invalid_input_is_rejected_not_executed(self):
        result = run(ALL_EXPERIMENTS[0], {"duration": "__import__('os').system('echo hi')"})
        self.assertFalse(result.passed)


if __name__ == "__main__":
    unittest.main()
