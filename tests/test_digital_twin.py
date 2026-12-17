"""Digital Twin: synchronisation, estimation, prediction, what-if isolation, anomalies, staleness, reconciliation."""

import copy
import unittest
from dataclasses import replace

from digital_twin.prediction import PredictionScenario
from digital_twin.state_synchronization import Freshness, SyncStatus
from experiments.framework import close, isolated_engine


class TwinTests(unittest.TestCase):
    def test_synchronises_after_first_frame(self):
        engine = isolated_engine()
        self.assertIs(engine.twin.sync.status(engine.time_s), SyncStatus.NOT_SYNCHRONIZED)
        engine.run_for(10)
        self.assertIs(engine.twin.sync.status(engine.time_s), SyncStatus.SYNCHRONIZED)
        close(engine)

    def test_estimate_tracks_truth(self):
        engine = isolated_engine()
        engine.run_for(900)
        error = engine.twin.estimate.soc_percent - engine.truth_history[-1].battery_soc_percent
        self.assertLess(abs(error), 1.0)
        close(engine)

    def test_prediction_matches_later_truth(self):
        engine = isolated_engine(timestep_s=2.0)
        engine.run_for(60)
        prediction = engine.twin.predict(PredictionScenario(horizon_s=1800, step_s=20))
        engine.run_for(1800)
        soc, _temp = prediction.value_at(engine.time_s)
        self.assertLess(abs(soc - engine.truth_history[-1].battery_soc_percent), 2.0)
        close(engine)

    def test_what_if_changes_nothing(self):
        engine = isolated_engine()
        engine.run_for(120)
        before = copy.deepcopy(engine.twin.estimate)
        hardware_soc = engine.hardware.battery.soc_percent
        engine.twin.what_if(copy.deepcopy(engine.twin.params), replace(engine.twin.scenario, payload_on=True, additional_load_w=5))
        self.assertEqual(engine.twin.estimate, before)
        self.assertEqual(engine.hardware.battery.soc_percent, hardware_soc)
        close(engine)

    def test_power_anomaly_detected(self):
        engine = isolated_engine()
        engine.run_for(120)
        engine.faults.set_additional_load(3.0)
        engine.run_for(60)
        self.assertIn("power:load", engine.twin.detector.active)
        close(engine)

    def test_no_false_alarm_in_nominal_run(self):
        engine = isolated_engine()
        engine.run_for(1800)
        self.assertEqual([a.key for a in engine.twin.detector.log], [])
        close(engine)

    def test_staleness_and_model_only_estimation(self):
        engine = isolated_engine()
        engine.run_for(60)
        engine.faults.set_link_connected(False)
        engine.run_for(120)
        self.assertIs(engine.twin.sync.freshness(engine.time_s), Freshness.STALE)
        self.assertIs(engine.twin.sync.status(engine.time_s), SyncStatus.STALE)
        self.assertIn("model-only", engine.twin.estimate.basis)
        close(engine)

    def test_reconciliation_after_gap(self):
        engine = isolated_engine()
        engine.run_for(60)
        engine.faults.set_link_connected(False)
        engine.run_for(300)
        engine.faults.set_link_connected(True)
        engine.run_for(20)
        self.assertTrue(engine.twin.reconciliations)
        self.assertLess(abs(engine.twin.reconciliations[-1].soc_error), 1.0)
        close(engine)

    def test_predictions_validated(self):
        engine = isolated_engine(timestep_s=2.0)
        engine.run_for(1800)
        validated = [r for r in engine.twin.validator.records if r.status == "VALIDATED"]
        self.assertTrue(validated)
        close(engine)


if __name__ == "__main__":
    unittest.main()
