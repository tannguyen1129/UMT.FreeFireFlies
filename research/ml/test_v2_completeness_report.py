"""Synthetic tests for the counts-only v2 completeness report (no database)."""

import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from v2_completeness_report import artifact_counts, attention, snapshot_counts, summary_text

START = datetime(2030, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def write_artifact(directory: Path, origin: datetime, status: str = "ok", input_minute: int = 50) -> None:
    observed = (origin - HOUR).replace(minute=input_minute)
    record = {"forecast_origin": origin.isoformat(), "run_status": status,
              "input_provenance": [{"grid_point_code": "G", "aq_source_observed_at": observed.isoformat()}]}
    if status == "degraded":
        record["degraded_reason"] = "missing weather"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{origin.strftime('%Y%m%dT%H0000Z')}.json").write_text(json.dumps(record))


class CompletenessReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def report(self, now: datetime) -> dict:
        report = {"generated_at": now.isoformat(), "window": {"start": START.isoformat(), "end": (START + 48 * HOUR).isoformat()},
                  "artifacts": artifact_counts(self.root / "f", START, START + 48 * HOUR, now), "database": None,
                  "revision_snapshots": snapshot_counts(self.root / "r", START, now)}
        report["attention"] = attention(report)
        return report

    def test_clean_window_has_no_attention(self):
        for i in range(10):
            write_artifact(self.root / "f", START + i * HOUR)
        (self.root / "r").mkdir()
        with gzip.open(self.root / "r" / "20300101T090700Z.json.gz", "wt") as handle:
            json.dump({"points": {f"G{i}": [] for i in range(25)}, "errors": {}}, handle)
        report = self.report(START + 11 * HOUR)
        self.assertEqual(report["artifacts"]["per_day"]["2030-01-01"], {"due": 9, "present": 9, "ok": 9})
        self.assertEqual(report["attention"], [])
        self.assertIn("No problems found.", summary_text(report))

    def test_missing_degraded_whole_hour_and_snapshot_problems_are_flagged(self):
        write_artifact(self.root / "f", START)
        write_artifact(self.root / "f", START + HOUR, status="degraded")
        write_artifact(self.root / "f", START + 2 * HOUR, input_minute=0)
        (self.root / "r").mkdir()
        with gzip.open(self.root / "r" / "20300101T000700Z.json.gz", "wt") as handle:
            json.dump({"points": {"G0": []}, "errors": {"G1": "HTTPError"}}, handle)
        report = self.report(START + 6 * HOUR)
        notes = " | ".join(report["attention"])
        self.assertIn("1 due origin(s) have no artifact", notes)
        self.assertIn("1 degraded origin(s)", notes)
        self.assertIn("1 live input(s) came from whole-hour", notes)
        self.assertIn("snapshot file(s) with errors", notes)
        self.assertIn("minutes old", notes)
        self.assertTrue(summary_text(report).splitlines()[3].startswith("ATTENTION"))


if __name__ == "__main__":
    unittest.main()
