import unittest
from datetime import datetime, timezone

from m5_3_slice_analysis import assign_slices, paired_metrics


class M53SliceAnalysisTest(unittest.TestCase):
    def test_assigns_predeclared_local_time_and_environment_slices(self):
        row = {
            "grid_point_code": "HCMC-G004",
            "target_timestamp": datetime(2026, 10, 10, 1, tzinfo=timezone.utc),
            "y_true": 40.0,
        }
        weather = {"rain": 0.2, "wind_speed": 2.5}

        slices = assign_slices(row, weather, origin_pm25=30.0)

        self.assertEqual(slices["hour_band"], "morning_peak_06_09")
        self.assertEqual(slices["day_type"], "weekend")
        self.assertEqual(slices["rain"], "rain")
        self.assertEqual(slices["wind"], "high_ge_2ms")
        self.assertEqual(slices["pm25_level"], "high_ge_35")
        self.assertEqual(slices["pm25_change"], "rising_ge_5")

    def test_paired_metrics_reports_candidate_minus_baseline(self):
        pairs = [
            {"y_true": 10.0, "baseline_pred": 8.0, "candidate_pred": 9.0},
            {"y_true": 20.0, "baseline_pred": 17.0, "candidate_pred": 18.0},
        ]

        result = paired_metrics(pairs)

        self.assertEqual(result["sample_count"], 2)
        self.assertEqual(result["mae_delta"], -1.0)
        self.assertEqual(result["candidate_error_win_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
