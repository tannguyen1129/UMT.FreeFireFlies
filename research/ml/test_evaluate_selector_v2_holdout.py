"""Checks for the v2 hold-out pipeline. The reproduction test uses data already used for training/testing (v3)."""

import unittest
from datetime import timezone
from pathlib import Path

from evaluate_selector_v2_holdout import load_snapshot, month_blocks, predict_origin, v2_select
from evaluate_safe_selector import load_json

EXPERIMENTS = Path("/experiments")
V3 = Path("/datasets/green-aqi-v3")


class SelectorV2Test(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(v2_select(1, 50.0, 40.0), (50.0, "persistence_h1"))
        self.assertEqual(v2_select(2, 35.0, 30.0), (30.0, "dynamic_high_origin_pm25"))
        self.assertEqual(v2_select(3, 34.99, 30.0), (34.99, "persistence_below_threshold"))

    def test_month_blocks(self):
        blocks = month_blocks([{"origin_start_inclusive": "2023-10-01T00:00:00Z", "origin_end_exclusive": "2024-01-01T00:00:00Z"}])
        self.assertEqual([b[0][:10] for b in blocks], ["2023-10-01", "2023-11-01", "2023-12-01"])
        self.assertEqual(blocks[-1][1][:10], "2024-01-01")


@unittest.skipUnless(V3.exists() and EXPERIMENTS.exists(), "needs VM2 datasets and experiments")
class ReproducesFrozenModelTest(unittest.TestCase):
    def test_offline_path_matches_m53_f7_test_predictions(self):
        import pyarrow.parquet as pq

        manifest = load_json(EXPERIMENTS / "safe-selector-v1/model-manifest.json")
        aq, weather, grid, _ = load_snapshot(V3, "green-aqi-v3")
        worst = 0.0
        checked = 0
        for h in (1, 2, 3):
            reference = {}
            for row in pq.read_table(EXPERIMENTS / manifest["models"][str(h)]["experiment_id"] / "predictions.parquet").to_pylist():
                if row["split"] == "test":
                    reference[(row["input_timestamp"].astimezone(timezone.utc), row["grid_point_code"])] = max(0.0, row["y_pred"])
            origins = sorted({origin for origin, _ in reference})[::24][:6]
            for origin in origins:
                result = predict_origin(origin, aq, weather, grid, EXPERIMENTS, manifest)
                self.assertIsNotNone(result)
                for index, node in enumerate(result["nodes"]):
                    if (origin, node) in reference:
                        worst = max(worst, abs(result["dynamic"][h][index] - reference[(origin, node)]))
                        checked += 1
        self.assertGreater(checked, 100)
        self.assertLess(worst, 1e-3, f"max abs diff {worst}")


if __name__ == "__main__":
    unittest.main()
