import json
import unittest

import numpy as np

from data import forecasts, grid, nodes, repo, retro

# isort: split
from prospective_forecast import infer_dynamic, select_v2

from evaluate import read, scores
from run import HERE, design, frozen, gate, split


class Benchmark(unittest.TestCase):
    def test_embargo(self):
        for n, days in [(672, 7), (2230, 14)]:
            seen = set()
            for tr, val in split(n, days):
                self.assertLess(max(tr) + 3, min(val))
                self.assertFalse(seen.intersection(val))
                seen.update(val)
                self.assertEqual(np.min(tr), 23)
            self.assertEqual(len(seen), 3 * 24 * days)

    def test_gate(self):
        for p in (34.99, 35, 35.01):
            np.testing.assert_array_equal(
                gate(np.full(3, p), np.full(3, 7)),
                [select_v2(h, p, 7)[0] for h in (1, 2, 3)],
            )

    def test_scores(self):
        result = scores(np.array([1, 3]), np.array([2, 2]))
        self.assertEqual(result["mae"], 1)
        self.assertEqual(result["r2"], 0)
        self.assertIsNone(scores(np.ones(3), np.ones(3))["r2"])

    def test_panels(self):
        for label, n in [("R", 1008), ("F", 504)]:
            _, m = read(HERE / "results", label)
            self.assertEqual(m["y"].shape, (n, 25, 3))
            np.testing.assert_array_equal(m["M6_gate"], gate(m["M0"], m["M6"]))
            np.testing.assert_array_equal(m["M1"][23:, :, 0], m["M0"][:-23, :, 0])
            np.testing.assert_array_equal(m["M1"][21:, :, 2], m["M0"][:-21, :, 0])

    def test_archived(self):
        _, m = read(HERE / "results", "F")
        rec = list(forecasts())[-1]
        for r in rec["predictions"]:
            idx = (-1, nodes.index(r["grid_point_code"]), r["horizon_hours"] - 1)
            self.assertEqual(m["M7"][idx], r["hybrid_prediction"])

    def test_frozen_reference(self):
        times, v, _, _, _ = retro()
        x, _, adj = design(times[:30], v[:30])
        p, _ = frozen(x, adj, np.array([23]))
        root = repo / "experiments"
        config = json.loads((root / "safe-selector-v1/model-manifest.json").read_text())
        for h in range(3):
            folder = root / config["models"][str(h + 1)]["experiment_id"]
            ref = infer_dynamic(folder, nodes, {"points": grid}, x[:24].tolist())
            np.testing.assert_allclose(p[0, :, h], ref, atol=1e-5)
