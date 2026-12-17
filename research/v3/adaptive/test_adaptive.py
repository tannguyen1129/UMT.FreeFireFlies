import csv
import unittest
from datetime import UTC, datetime

import numpy as np
import pyarrow.parquet as pq

from bundle import FIELDS, Candidate
from experiment import FALLBACK, HERE, roll, select
from selector import fit, folds, group, predict

OUT = HERE / "results"


class Tests(unittest.TestCase):
    def test_weights(self):
        p = np.ones((72, 2, 3)) * 30
        m = p + 10
        y = p + np.array([10, 2, 7])
        cfg = fit(p, m, y, p - 1)
        np.testing.assert_allclose(cfg["B1"]["default"], [0, 0.2, 0.7])
        self.assertEqual(cfg["C"]["groups"]["3:1"]["alpha"], 1)
        self.assertEqual(cfg["C"]["groups"]["2:1"]["alpha"], 0)

    def test_ties_and_rare(self):
        p = np.ones((23, 2, 3))
        self.assertEqual(fit(p, p, p, p)["A"]["default"], [0, 0, 0])
        cfg = fit(p, p + 1, p + 1, p - 1)
        self.assertEqual(cfg["C"]["groups"]["2:1"]["alpha"], 0)
        self.assertEqual(cfg["B2"]["groups"]["3:1"]["alpha"], cfg["B1"]["default"][2])

    def test_boundary(self):
        p = np.array([34, 34, 35, 35, 35])
        self.assertEqual(
            group(p, p + 1, np.array([34, 33, 36, 34, np.nan])).tolist(),
            [0, 1, 2, 3, -1],
        )

    def test_missing(self):
        p = np.array([1.0, 1.0, 1.0])
        for m in [None, [9, np.nan, -9], [9, np.inf, np.nan]]:
            a, b = predict({"default": [0, 0.5, 1]}, p, m)
            np.testing.assert_array_equal(a, p)
            self.assertFalse(b.any())
        with self.assertRaises(ValueError):
            predict({"default": [0, 0, 0]}, [1, 1, np.nan])

    def test_bounds(self):
        for weights in ([0.2, 0.5, 1], [0, -0.1, 1], [0, 1, 1.1], [0, 0, np.nan]):
            with self.assertRaises(ValueError):
                predict({"default": weights}, [1, 1, 1], [2, 2, 2])

    def test_embargo(self):
        for train, val in folds(504):
            self.assertLess(train.stop - 1 + 3, val.start)
        with self.assertRaises(ValueError):
            list(folds(300))

    def test_future_labels(self):
        p = np.ones((504, 2, 3)) * 30
        d = {"M0": p, "M3": p + 5, "M4": p + 4, "M6": p - 3, "y": p + 4}
        a, _, _ = roll(datetime(2026, 1, 1, tzinfo=UTC), d, p - 1)
        d["y"][165:] = 0
        b, _, _ = roll(datetime(2026, 1, 1, tzinfo=UTC), d, p - 1)
        for k in a:
            np.testing.assert_array_equal(a[k][:168], b[k][:168])

    def test_decision(self):
        with (OUT / "metrics.csv").open() as f:
            rows = [
                {
                    k: v if k in ["model", "panel", "base"] else float(v)
                    for k, v in row.items()
                }
                for row in csv.DictReader(f)
            ]
        key, passed = select(rows)
        self.assertEqual(key, "V3-B1-M3")
        self.assertEqual(sum(all(v.values()) for v in passed.values()), 4)
        for row in rows:
            row["gain_pct"] = 0
        self.assertEqual(select(rows)[0], FALLBACK)

    def test_independent_metrics(self):
        with (OUT / "metrics.csv").open() as f:
            metrics = list(csv.DictReader(f))
        for panel, n in [("F", 336), ("R", 840)]:
            table = pq.read_table(OUT / f"{panel}_selector.parquet")
            self.assertEqual(len(table), n * 75)
            h = table["h"].to_numpy()
            p = table[FALLBACK].to_numpy()
            for row in metrics:
                if row["panel"] != panel:
                    continue
                k = row["model"]
                a = table[k + "_alpha"].to_numpy()
                self.assertTrue(((a >= 0) & (a <= 1)).all())
                np.testing.assert_array_equal(table[k].to_numpy()[h == 1], p[h == 1])
                mask = h == int(row["h"]) if row["h"] != "0" else h > 1
                err = table[k].to_numpy()[mask] - table["y"].to_numpy()[mask]
                self.assertAlmostEqual(
                    sum(map(abs, err)) / len(err), float(row["mae"]), places=9
                )

    def test_bundle(self):
        model = Candidate(OUT)
        x = np.ones((24, 25, len(FIELDS)))
        x[:, :, -2:] = model.spec["coords"]
        x[:, :, 0] = 15
        record = {
            "history": x,
            "origin": "2026-12-16T01:00Z",
            "cutoff": "2026-12-16T01:00Z",
            "nodes": model.spec["nodes"],
            "fields": FIELDS,
        }
        vals, a = model.forecast(record)
        self.assertTrue(np.isfinite(vals).all())
        np.testing.assert_array_equal(vals[:, 0], 15)
        np.testing.assert_allclose(a[0], [0, 0.2, 0.15])
        x[-1, 0, 4] = np.nan
        np.testing.assert_array_equal(model.forecast(record)[0][0], [15] * 3)
        with self.assertRaises(ValueError):
            model.forecast(record | {"cutoff": "2026-12-16T01:01Z"})
        with self.assertRaises(ValueError):
            model.forecast(record | {"fields": FIELDS[::-1]})
