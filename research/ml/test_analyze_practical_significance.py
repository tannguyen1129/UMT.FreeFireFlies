"""Synthetic tests for analyze_practical_significance (no real outcome is read)."""

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analyze_practical_significance import (
    EVALUATION_OPENS, PLAN_SHA256, analyze, check_ready, epa_category, vn_aqi, vn_category,
)

HERE = Path(__file__).resolve().parent
START = datetime(2030, 1, 1, tzinfo=timezone.utc)


class CategoryTest(unittest.TestCase):
    def test_vn_aqi_follows_decision_1459_table_2(self):
        for concentration, aqi in [(0, 0), (25, 50), (50, 100), (80, 150), (150, 200), (250, 300), (350, 400), (500, 500), (900, 500)]:
            self.assertEqual(vn_aqi(concentration), aqi)
        self.assertEqual(vn_aqi(12.5), 25)
        self.assertEqual(vn_aqi(-3), 0)

    def test_vn_category_uses_the_rounded_index(self):
        self.assertEqual(vn_category(25.0), 0)   # AQI 50: Tot
        self.assertEqual(vn_category(25.2), 0)   # AQI 50.4 -> 50: still Tot
        self.assertEqual(vn_category(25.3), 1)   # AQI 50.6 -> 51: Trung binh
        self.assertEqual(vn_category(50.0), 1)   # AQI 100
        self.assertEqual(vn_category(50.3), 2)   # AQI 100.9 -> 101: Kem
        self.assertEqual(vn_category(80.5), 2)   # AQI 150.36 -> 150: still Kem
        self.assertEqual(vn_category(80.8), 3)   # AQI 150.57 -> 151: Xau
        self.assertEqual(vn_category(200), 4)    # Rat xau
        self.assertEqual(vn_category(260), 5)    # Nguy hai

    def test_epa_2024_breakpoints_with_truncation(self):
        cases = [(9.0, 0), (9.09, 0), (9.1, 1), (35.4, 1), (35.49, 1), (35.5, 2), (55.4, 2), (55.5, 3),
                 (125.4, 3), (125.5, 4), (225.4, 4), (225.5, 5), (-1, 0)]
        for concentration, category in cases:
            self.assertEqual(epa_category(concentration), category, concentration)


def rows(n_hours: int, truth, persistence, dynamic, v2, horizon: int = 2):
    out = []
    for i in range(n_hours):
        for grid in ("G1", "G2"):
            out.append({"grid_point_code": grid, "horizon_hours": horizon,
                        "target_timestamp": (START + timedelta(hours=i)).isoformat(),
                        "persistence_prediction": persistence(i), "dynamic_prediction": dynamic(i), "hybrid_prediction": v2(i)})
    outcomes = {(g, START + timedelta(hours=i)): truth(i) for i in range(n_hours) for g in ("G1", "G2")}
    return out, outcomes


class AnalysisTest(unittest.TestCase):
    def test_perfect_v2_beats_lagging_persistence(self):
        truth = lambda i: 20.0 if (i // 6) % 2 == 0 else 60.0   # alternating clean / polluted 6 h blocks
        lag = lambda i: truth(max(i - 2, 0))
        predictions, outcomes = rows(96, truth, lag, truth, truth)
        result = analyze(predictions, outcomes)["2"]
        self.assertEqual(result["keys"], 192)
        self.assertEqual(result["scales"]["us_epa_2024"]["v2"]["accuracy"], 1.0)
        self.assertLess(result["scales"]["us_epa_2024"]["persistence"]["accuracy"], 1.0)
        v2 = result["events"]["epa_unhealthy_or_worse"]["v2"]
        self.assertEqual((v2["misses"], v2["false_alarms"], v2["csi"]), (0, 0, 1.0))
        persistence = result["events"]["epa_unhealthy_or_worse"]["persistence"]
        self.assertGreater(persistence["misses"], 0)
        self.assertEqual(persistence["observed_events"], v2["observed_events"])
        comparison = result["comparisons"]["v2_minus_persistence"]
        self.assertGreater(comparison["us_epa_2024_accuracy"]["difference"], 0)
        low, high = comparison["us_epa_2024_accuracy"]["ci95_block24h"]
        self.assertLessEqual(low, comparison["us_epa_2024_accuracy"]["difference"])
        self.assertGreater(high, 0)
        self.assertGreater(comparison["epa_unhealthy_or_worse_csi"]["difference"], 0)
        self.assertEqual(sum(map(sum, result["scales"]["vn_aqi"]["v2"]["confusion_rows_observed_cols_forecast"]["counts"])), 192)

    def test_invalid_keys_are_excluded_and_undefined_ratios_are_null(self):
        clean = lambda i: 5.0
        predictions, outcomes = rows(30, clean, clean, clean, clean)
        predictions[0]["dynamic_prediction"] = None            # not a valid key
        del outcomes[("G2", START)]                             # no outcome
        result = analyze(predictions, outcomes)["2"]
        self.assertEqual(result["keys"], 58)
        event = result["events"]["vn_kem_or_worse"]["v2"]
        self.assertEqual(event["observed_events"], 0)
        self.assertIsNone(event["pod"])
        self.assertIsNone(event["csi"])
        self.assertIsNone(result["comparisons"]["v2_minus_persistence"]["vn_kem_or_worse_csi"]["difference"])
        self.assertEqual(analyze([], {})["1"]["keys"], 0)


class GuardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.meta = {"checksums_sha256": {"air_quality.parquet": "a" * 64}}

    def write_evaluation(self, used):
        path = self.root / "evaluation.json"
        path.write_text(json.dumps({"primary_outcome": {"dataset_checksums_sha256": used}}))
        (self.root / "checksums.json").write_text(json.dumps({"evaluation.json": hashlib.sha256(path.read_bytes()).hexdigest()}))

    def test_blinded_before_evaluation_opens(self):
        self.write_evaluation(self.meta["checksums_sha256"])
        with self.assertRaisesRegex(RuntimeError, "blinded until"):
            check_ready(EVALUATION_OPENS - timedelta(seconds=1), self.root, self.meta)

    def test_requires_the_v2_evaluation_and_its_snapshot(self):
        with self.assertRaisesRegex(RuntimeError, "not found"):
            check_ready(EVALUATION_OPENS, self.root, self.meta)
        self.write_evaluation({"air_quality.parquet": "b" * 64})
        with self.assertRaisesRegex(RuntimeError, "differs"):
            check_ready(EVALUATION_OPENS, self.root, self.meta)
        self.write_evaluation(self.meta["checksums_sha256"])
        self.assertEqual(len(check_ready(EVALUATION_OPENS, self.root, self.meta)), 64)

    def test_registered_plan_matches(self):
        plan = HERE / "protocols/practical-significance-plan.json"
        self.assertEqual(hashlib.sha256(plan.read_bytes()).hexdigest(), PLAN_SHA256)


if __name__ == "__main__":
    unittest.main()
