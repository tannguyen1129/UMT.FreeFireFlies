import unittest

from build_matched_dataset import validate_traffic_rows


class MatchedDatasetTest(unittest.TestCase):
    def test_requires_two_half_hour_samples_per_hour(self):
        rows = [{"sample_count": 2}, {"sample_count": 2}]
        validate_traffic_rows(rows, expected_rows=2)

        with self.assertRaisesRegex(RuntimeError, "two samples"):
            validate_traffic_rows([{"sample_count": 1}], expected_rows=1)

    def test_requires_the_expected_matched_grid_hours(self):
        with self.assertRaisesRegex(RuntimeError, "expected 2"):
            validate_traffic_rows([{"sample_count": 2}], expected_rows=2)


if __name__ == "__main__":
    unittest.main()
