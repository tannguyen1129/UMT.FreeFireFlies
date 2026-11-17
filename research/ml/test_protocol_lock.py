"""Tests for the v2 prospective lock addendum, the pinned first-release SQL and the block bootstrap."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from block_bootstrap import block_bootstrap_report, moving_block_bootstrap_ci
from evaluate_selector_v2_prospective import PROTOCOL_SHA256
from freeze_first_release import first_release_select
from protocol_lock import DEFAULT_LOCK, FIRST_RELEASE_SQL, file_sha256, verify_lock
from summarize_traffic_ablation import bootstrap_mean_ci

REPO = Path(__file__).resolve().parents[2]


class RepositoryLockTest(unittest.TestCase):
    def test_committed_lock_matches_the_repository(self):
        """Fails if any locked file is edited after the lock was published."""
        lock = verify_lock(REPO / DEFAULT_LOCK, REPO, PROTOCOL_SHA256)
        self.assertIn(FIRST_RELEASE_SQL, lock["files_sha256"])
        self.assertIn("research/ml/evaluate_selector_v2_prospective.py", lock["files_sha256"])

    def test_pinned_sql_select_is_extracted(self):
        select = first_release_select((REPO / FIRST_RELEASE_SQL).read_text(encoding="utf-8"))
        self.assertTrue(select.startswith("SELECT DISTINCT ON"))
        self.assertIn("FROM air_quality_observations o", select)
        self.assertIn("ORDER BY", select)
        self.assertNotIn(";", select)
        self.assertNotIn("%", select)  # safe inside a parameterised psycopg query

    def test_sql_without_view_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "could not find"):
            first_release_select("SELECT 1;")


class VerifyLockTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "research/sql").mkdir(parents=True)
        (self.root / FIRST_RELEASE_SQL).write_text("select 1", encoding="utf-8")
        (self.root / "a.py").write_text("x = 1", encoding="utf-8")
        self.lock = self.root / "lock.json"
        self.write_lock()

    def write_lock(self, **overrides):
        value = {"lock_id": "safe-selector-v2-prospective-lock", "protocol_sha256": "p" * 64,
                 "files_sha256": {FIRST_RELEASE_SQL: file_sha256(self.root / FIRST_RELEASE_SQL),
                                  "a.py": file_sha256(self.root / "a.py")}}
        value.update(overrides)
        self.lock.write_text(json.dumps(value), encoding="utf-8")

    def test_matching_files_pass_and_report_lock_checksum(self):
        result = verify_lock(self.lock, self.root, "p" * 64)
        self.assertEqual(result["lock_sha256"], file_sha256(self.lock))

    def test_changed_file_is_rejected(self):
        (self.root / "a.py").write_text("x = 2", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "a.py': 'changed"):
            verify_lock(self.lock, self.root, "p" * 64)

    def test_missing_file_is_rejected(self):
        (self.root / "a.py").unlink()
        with self.assertRaisesRegex(RuntimeError, "missing"):
            verify_lock(self.lock, self.root, "p" * 64)

    def test_other_protocol_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "different protocol"):
            verify_lock(self.lock, self.root, "q" * 64)

    def test_lock_must_pin_the_sql(self):
        self.write_lock(files_sha256={"a.py": file_sha256(self.root / "a.py")})
        with self.assertRaisesRegex(RuntimeError, "does not pin"):
            verify_lock(self.lock, self.root, "p" * 64)


class BlockBootstrapTest(unittest.TestCase):
    def test_block_length_one_matches_iid_width(self):
        values = np.random.default_rng(0).normal(size=500)
        block = moving_block_bootstrap_ci(values, 1, seed=1)
        iid = bootstrap_mean_ci(values, seed=1)
        self.assertAlmostEqual(block[1] - block[0], iid[1] - iid[0], delta=0.02)

    def test_autocorrelated_series_gets_a_wider_interval(self):
        rng = np.random.default_rng(3)
        values = np.zeros(672)
        for i in range(1, len(values)):  # AR(1), phi = 0.9 (hourly PM2.5-like persistence)
            values[i] = 0.9 * values[i - 1] + rng.normal()
        iid = bootstrap_mean_ci(values, seed=1)
        block = moving_block_bootstrap_ci(values, 24, seed=1)
        self.assertGreater(block[1] - block[0], 2 * (iid[1] - iid[0]))

    def test_report_uses_time_order_and_is_non_gating_shape(self):
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        rows = [{"target_timestamp": (start + timedelta(hours=h)).isoformat(), "y_true": 10.0,
                 "hybrid_prediction": 9.0, "persistence_prediction": 12.0} for h in range(48)]
        report = block_bootstrap_report(rows, 2, lambda v: datetime.fromisoformat(v))
        self.assertEqual(report["target_timestamps"], 48)
        self.assertAlmostEqual(report["mean_delta"], -1.0)
        self.assertEqual(set(report["ci95_by_block_length_hours"]), {"24", "12", "48"})
        self.assertTrue(report["ci95_by_block_length_hours"]["24"]["entirely_below_zero"])

    def test_empty_series(self):
        self.assertIsNone(moving_block_bootstrap_ci(np.array([]), 24, seed=1))


if __name__ == "__main__":
    unittest.main()
