import unittest

from run_xgboost import TRAFFIC_FEATURES, feature_names


class TrafficAblationTest(unittest.TestCase):
    def test_treatment_adds_only_registered_traffic_features(self):
        control = feature_names(["HCMC-G004"], "matched-control")
        treatment = feature_names(["HCMC-G004"], "treatment")

        self.assertEqual(treatment[: len(control)], control)
        self.assertEqual(treatment[len(control) :], list(TRAFFIC_FEATURES))

    def test_non_traffic_run_keeps_existing_feature_set(self):
        self.assertEqual(
            feature_names(["HCMC-G004"]),
            feature_names(["HCMC-G004"], "matched-control"),
        )


if __name__ == "__main__":
    unittest.main()
