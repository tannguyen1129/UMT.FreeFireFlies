import unittest

from run_persistence import configured_horizon_hours, sequence_bounds
from summarize_rolling_origin import FOLDS, fold_gate_name, parse_names


class M53SupportTest(unittest.TestCase):
    def test_horizons_one_to_twenty_four_are_supported(self):
        self.assertEqual(configured_horizon_hours("1"), 1)
        self.assertEqual(configured_horizon_hours("3"), 3)
        with self.assertRaisesRegex(ValueError, "between 1 and 24"):
            configured_horizon_hours("0")

    def test_sequence_ends_at_the_configured_forecast_origin(self):
        self.assertEqual(sequence_bounds(30, 24, 1), (6, 30))
        self.assertEqual(sequence_bounds(30, 24, 2), (5, 29))
        self.assertEqual(sequence_bounds(30, 24, 3), (4, 28))

    def test_comma_separated_names_are_trimmed_and_nonempty(self):
        self.assertEqual(parse_names("f5, f6,f7", "folds"), ("f5", "f6", "f7"))
        with self.assertRaisesRegex(ValueError, "folds"):
            parse_names(" , ", "folds")

    def test_m5_2_keeps_its_historical_gate_key(self):
        self.assertEqual(
            fold_gate_name(FOLDS, 3), "mae_fold_wins_at_least_3_of_4"
        )
        self.assertEqual(
            fold_gate_name(("f5", "f6", "f7"), 2), "mae_fold_wins_required"
        )


if __name__ == "__main__":
    unittest.main()
