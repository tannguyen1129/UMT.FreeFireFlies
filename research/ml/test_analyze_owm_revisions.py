"""Synthetic tests for analyze_owm_revisions (no real snapshot or outcome is read)."""

import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analyze_owm_revisions import (
    EARLIEST_RUN, analyze, check_registration, check_unblinding, load_snapshots, whole_hours,
)

HERE = Path(__file__).resolve().parent
START = datetime(2030, 1, 1, 1, tzinfo=timezone.utc)
HOURS = whole_hours(START, START + timedelta(hours=6))
GRIDS = ["G1", "G2"]
REVISION_AGE = 5.0  # value is FR + 2 before this age and FR + 3 after it


def fr_value(grid: str, hour_index: int) -> float:
    return 10.0 + hour_index + (50.0 if grid == "G2" else 0.0)


def write_snapshots(directory: Path, skip=lambda fetched: False, drop_point=lambda fetched, grid: False) -> None:
    """Hourly snapshots at minute 07 with a 168 h lookback, like owm_revision_snapshot.py."""
    directory.mkdir(parents=True, exist_ok=True)
    fetched = START.replace(minute=7)
    end = HOURS[-1] + timedelta(hours=172)
    while fetched <= end:
        if not skip(fetched):
            points = {}
            for grid in GRIDS:
                if drop_point(fetched, grid):
                    continue
                pairs = []
                for i, hour in enumerate(HOURS):
                    age = (fetched - hour).total_seconds() / 3600
                    if 0 <= age <= 168:
                        never_revised = grid == "G2" and i == 0
                        bump = 0.0 if never_revised else (2.0 if age < REVISION_AGE else 3.0)
                        pairs.append([int(hour.timestamp()), fr_value(grid, i) + bump])
                points[grid] = pairs
            with gzip.open(directory / f"{fetched.strftime('%Y%m%dT%H%M%S')}Z.json.gz", "wt") as handle:
                json.dump({"fetched_at": fetched.isoformat(), "points": points, "errors": {}}, handle)
        fetched += timedelta(hours=1)


def first_release() -> dict:
    return {(g, h): fr_value(g, i) for g in GRIDS for i, h in enumerate(HOURS)}


class RevisionAnalysisTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_analysis(self, rows=None, **snapshot_options):
        write_snapshots(self.root / "snaps", **snapshot_options)
        snap = load_snapshots(self.root / "snaps", HOURS, GRIDS)
        return analyze(snap, first_release(), HOURS, GRIDS, rows)

    def test_revision_by_age_settling_and_first_history(self):
        result = self.run_analysis()
        q1 = result["Q1_revision_vs_first_release"]
        n = len(GRIDS) * len(HOURS)
        # 11 of 12 keys are revised (+2 then +3); G2's first hour is never revised.
        self.assertEqual(q1["1"]["pooled"]["n"], n)
        self.assertAlmostEqual(q1["1"]["pooled"]["mae"], 2.0 * 11 / 12)
        self.assertAlmostEqual(q1["6"]["pooled"]["mae"], 3.0 * 11 / 12)
        self.assertAlmostEqual(q1["168"]["pooled"]["mae"], 3.0 * 11 / 12)
        self.assertAlmostEqual(q1["168"]["pooled"]["share_unchanged"], 1 / 12)
        self.assertEqual(q1["168"]["missing"], {"no_first_release": 0, "snapshot_gap": 0, "value_absent": 0})
        q2 = result["Q2_settling"]
        self.assertEqual(q2["defined"], n)
        self.assertAlmostEqual(q2["p90_age_hours"], REVISION_AGE + 7 / 60, places=6)
        self.assertAlmostEqual(q2["share_settled_by_hours"]["6"], 1.0)
        self.assertAlmostEqual(q2["share_final_equals_first_release"], 1 / 12)
        self.assertAlmostEqual(result["Q6_first_history_vs_first_release"]["mae"], 2.0 * 11 / 12)
        self.assertEqual(set(result["Q3_pm_level"]["168"]), {"fr_lt_35", "fr_ge_35"} | {f"fr_quintile_{q}" for q in range(1, 6)})
        self.assertEqual(result["Q3_pm_level"]["168"]["fr_ge_35"]["n"], len(HOURS))
        self.assertIsNone(result["Q5_evaluation_impact"])

    def test_gap_and_point_error_are_reported_not_interpolated(self):
        h0 = HOURS[0]
        gap = lambda f: h0 + timedelta(hours=10) <= f <= h0 + timedelta(hours=14)
        error = lambda f, g: g == "G1" and f == h0 + timedelta(hours=24, minutes=7)
        result = self.run_analysis(skip=gap, drop_point=error)
        q1 = result["Q1_revision_vs_first_release"]
        self.assertGreater(q1["12"]["missing"]["snapshot_gap"], 0)
        self.assertEqual(q1["24"]["missing"]["value_absent"], 1)
        self.assertGreater(result["Q2_settling"]["undefined"].get("value_absent_after_settling", 0), 0)

    def test_evaluation_impact_is_paired_on_identical_keys(self):
        rows = []
        for i, hour in enumerate(HOURS):
            for grid in GRIDS:
                y = fr_value(grid, i)
                rows.append({"grid_point_code": grid, "horizon_hours": 1, "target_timestamp": hour.isoformat(),
                             "persistence_prediction": y, "dynamic_prediction": y + 3.0, "hybrid_prediction": y + 3.0})
        rows.append({"grid_point_code": "G1", "horizon_hours": 1, "target_timestamp": HOURS[0].isoformat(),
                     "persistence_prediction": None, "dynamic_prediction": 1.0, "hybrid_prediction": 1.0})
        q5 = self.run_analysis(rows)["Q5_evaluation_impact"]["1"]
        self.assertEqual(q5["keys"], 12)
        self.assertEqual(q5["persistence"]["mae_vs_first_release"], 0.0)
        self.assertAlmostEqual(q5["persistence"]["age_168"]["mae_vs_revised"], 3.0 * 11 / 12)
        self.assertAlmostEqual(q5["dynamic"]["age_168"]["mean_difference_vs_first_release"], -3.0 * 11 / 12)
        low, high = q5["persistence"]["age_168"]["difference_ci95_block24h"]
        self.assertLessEqual(low, high)


class BlindingGuardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.meta = {"checksums_sha256": {"air_quality.parquet": "a" * 64}}

    def write_evaluation(self, used):
        import hashlib
        path = self.root / "evaluation.json"
        path.write_text(json.dumps({"primary_outcome": {"dataset_checksums_sha256": used}}))
        (self.root / "checksums.json").write_text(json.dumps({"evaluation.json": hashlib.sha256(path.read_bytes()).hexdigest()}))

    def test_refuses_before_the_earliest_run(self):
        self.write_evaluation(self.meta["checksums_sha256"])
        with self.assertRaisesRegex(RuntimeError, "blinded until"):
            check_unblinding(EARLIEST_RUN - timedelta(seconds=1), self.root, self.meta)

    def test_refuses_without_v2_evaluation(self):
        with self.assertRaisesRegex(RuntimeError, "evaluation.json not found"):
            check_unblinding(EARLIEST_RUN, self.root, self.meta)

    def test_refuses_other_first_release_snapshot(self):
        self.write_evaluation({"air_quality.parquet": "b" * 64})
        with self.assertRaisesRegex(RuntimeError, "differs from the one"):
            check_unblinding(EARLIEST_RUN, self.root, self.meta)

    def test_accepts_matching_snapshot_after_evaluation(self):
        self.write_evaluation(self.meta["checksums_sha256"])
        self.assertEqual(len(check_unblinding(EARLIEST_RUN, self.root, self.meta)), 64)

    def test_registered_plan_and_amendment_match(self):
        check_registration(HERE / "protocols/owm-revision-study-plan.json",
                           HERE / "protocols/owm-revision-study-plan-amendment-1.json")

    def test_tampered_amendment_is_rejected(self):
        tampered = self.root / "amendment.json"
        tampered.write_text((HERE / "protocols/owm-revision-study-plan-amendment-1.json").read_text() + " ")
        with self.assertRaisesRegex(RuntimeError, "amendment differs"):
            check_registration(HERE / "protocols/owm-revision-study-plan.json", tampered)


if __name__ == "__main__":
    unittest.main()
