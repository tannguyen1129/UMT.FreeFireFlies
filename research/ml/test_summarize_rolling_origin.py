"""Synthetic tests for summarize_rolling_origin (model subsets, horizon guard, per-model gates)."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from summarize_rolling_origin import load_experiment

HERE = Path(__file__).resolve().parent
START = datetime(2030, 1, 1, tzinfo=timezone.utc)


def write_experiment(root: Path, name: str, error: float, horizon: int = 1) -> None:
    directory = root / name
    directory.mkdir(parents=True)
    rows = []
    for grid in ("G1", "G2", "G3"):
        for hour in range(12):
            truth = 10.0 + hour
            rows.append({"split": "test", "grid_point_code": grid, "horizon_hours": horizon,
                         "target_timestamp": START + timedelta(hours=hour), "y_true": truth,
                         "y_pred": truth + (error if hour % 2 else -error)})
    pq.write_table(pa.Table.from_pylist(rows), directory / "predictions.parquet")
    digest = hashlib.sha256((directory / "predictions.parquet").read_bytes()).hexdigest()
    (directory / "checksums.json").write_text(json.dumps({"predictions.parquet": digest}))


class SummarizeRollingOriginTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_summary(self, models: str, horizon: int = 1) -> dict:
        out = self.root / f"out-{models}-{horizon}"
        subprocess.run([sys.executable, str(HERE / "summarize_rolling_origin.py"), "--experiments-root", str(self.root),
                        "--output-dir", str(out), "--experiment-prefix", "x", "--folds", "f1,f2",
                        "--models", models, "--forecast-horizon-hours", str(horizon), "--required-fold-wins", "2"],
                       check=True, capture_output=True, cwd=HERE)
        return json.loads((out / "rolling-origin-summary.json").read_text())

    def test_model_subset_is_supported(self):
        for fold in ("f1", "f2"):
            write_experiment(self.root, f"x-{fold}-persistence", 2.0)
            write_experiment(self.root, f"x-{fold}-xgboost", 1.0)
        report = self.run_summary("persistence,xgboost")
        self.assertEqual(report["promotion_candidate"], "xgboost")
        self.assertTrue(report["promotion_gate"]["passed"])

    def test_gates_are_reported_for_every_candidate(self):
        for fold in ("f1", "f2"):
            write_experiment(self.root, f"x-{fold}-persistence", 2.0)
            write_experiment(self.root, f"x-{fold}-xgboost", 1.0)
            write_experiment(self.root, f"x-{fold}-lstm", 3.0)
        report = self.run_summary("persistence,xgboost,lstm")
        self.assertEqual({m: g["passed"] for m, g in report["gates_by_model"].items()}, {"xgboost": True, "lstm": False})
        self.assertIn("selection on test", report["promotion_selection_note"])

    def test_wrong_horizon_is_rejected(self):
        write_experiment(self.root, "x-f1-persistence", 2.0, horizon=3)
        with self.assertRaisesRegex(RuntimeError, "expected 1"):
            load_experiment(self.root / "x-f1-persistence", 1)


if __name__ == "__main__":
    unittest.main()
