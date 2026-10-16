import unittest
from datetime import datetime, timezone

from safe_selector import select_forecast


ORIGIN = datetime(2026, 10, 17, tzinfo=timezone.utc)
PROVENANCE = {"selector_manifest_sha256": "abc", "dataset_id": "green-aqi-v3"}


def choose(**overrides):
    values = {
        "horizon_hours": 2,
        "origin_timestamp": ORIGIN,
        "origin_observed_at": ORIGIN,
        "origin_pm25": 20.0,
        "persistence_prediction": 20.0,
        "dynamic_prediction": 22.0,
        "dynamic_available": True,
        "selector_manifest_valid": True,
        "correction_q95": 5.0,
        "provenance": PROVENANCE,
    }
    values.update(overrides)
    return select_forecast(**values)


class SafeSelectorTest(unittest.TestCase):
    def test_all_nine_primary_outcomes(self):
        cases = [
            ({"horizon_hours": 4}, "unavailable_invalid_horizon", None),
            ({"origin_pm25": None}, "unavailable_origin_pm25", None),
            ({"persistence_prediction": None}, "unavailable_persistence", None),
            ({"horizon_hours": 1}, "baseline_required_h1", "persistence"),
            ({"dynamic_available": False}, "baseline_dynamic_unavailable", "persistence"),
            ({"selector_manifest_valid": False}, "unavailable_selector_manifest", None),
            ({"origin_pm25": 35.0}, "baseline_high_origin_pm25", "persistence"),
            ({"dynamic_prediction": 26.0}, "baseline_correction_out_of_range", "persistence"),
            ({}, "dynamic_within_guardrails", "residual-dynamic-stgnn"),
        ]
        for changes, reason, model in cases:
            with self.subTest(reason=reason):
                result = choose(**changes)
                self.assertEqual(result["primary_reason"], reason)
                self.assertEqual(result["selected_model"], model)
                self.assertTrue(result["explanation_vi"])
                self.assertEqual(result["provenance"], PROVENANCE)

    def test_precedence_keeps_other_conditions_as_flags(self):
        result = choose(dynamic_available=False, origin_pm25=40.0)

        self.assertEqual(result["primary_reason"], "baseline_dynamic_unavailable")
        self.assertIn("high_origin_pm25", result["secondary_flags"])

    def test_boundaries_and_invalid_values_fail_closed(self):
        self.assertEqual(
            choose(dynamic_prediction=25.0)["primary_reason"],
            "dynamic_within_guardrails",
        )
        self.assertEqual(
            choose(origin_observed_at=ORIGIN.replace(hour=1))["primary_reason"],
            "unavailable_origin_pm25",
        )
        self.assertEqual(
            choose(dynamic_prediction=float("nan"))["primary_reason"],
            "baseline_dynamic_unavailable",
        )


if __name__ == "__main__":
    unittest.main()
