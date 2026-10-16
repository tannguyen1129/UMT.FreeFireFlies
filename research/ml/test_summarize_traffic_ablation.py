import unittest

import numpy as np

from summarize_traffic_ablation import bootstrap_mean_ci


class TrafficSummaryTest(unittest.TestCase):
    def test_bootstrap_ci_is_deterministic_and_tracks_direction(self):
        values = np.asarray([-2.0, -1.0, -1.0, -2.0])
        first = bootstrap_mean_ci(values, seed=42, samples=1000)
        second = bootstrap_mean_ci(values, seed=42, samples=1000)

        self.assertEqual(first, second)
        self.assertLess(first[1], 0.0)


if __name__ == "__main__":
    unittest.main()
