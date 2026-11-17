"""Synthetic end-to-end tests for evaluate_selector_v2_prospective (no real outcomes are read)."""

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from evaluate_selector_v2_prospective import evaluate
from prospective_forecast import SELECTOR_ID, select_v2

HERE = Path(__file__).resolve().parent
START = datetime(2030, 1, 1, tzinfo=timezone.utc)
ORIGINS = 8
HOUR = timedelta(hours=1)
GRIDS = [f"G{i:03d}" for i in range(25)]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


class Fixture:
    def __init__(self, root: Path, high_grids: int = 13):
        self.root, self.high = root, set(GRIDS[:high_grids])
        end = START + ORIGINS * HOUR
        model_dir = root / "experiments/model-x"
        model_dir.mkdir(parents=True)
        (model_dir / "model.pt").write_bytes(b"weights")
        self.manifest = root / "experiments/safe-selector-v1/model-manifest.json"
        write_json(self.manifest, {"selector_manifest_sha256": "s" * 64,
                                   "models": {"2": {"experiment_id": "model-x", "checksums_sha256": {"model.pt": sha(model_dir / "model.pt")}}}})
        protocol = json.loads((HERE / "protocols/safe-selector-v2-prospective.json").read_text(encoding="utf-8"))
        protocol["models"]["model_manifest_sha256"] = sha(self.manifest)
        protocol["future_window"].update(origin_start_inclusive=START.isoformat(), origin_end_exclusive=end.isoformat(),
                                         evaluation_opens=(end + 3 * HOUR).isoformat())
        protocol["blocks"] = [[(START + 2 * i * HOUR).isoformat(), (START + 2 * (i + 1) * HOUR).isoformat()] for i in range(4)]
        self.protocol = root / "protocol.json"
        write_json(self.protocol, protocol)
        self.forecasts = root / "forecasts"
        for i in range(ORIGINS):
            self.write_artifact(START + i * HOUR)
        self.primary = self.write_dataset("green-aqi-v6-first-release", 0.0, end)
        self.secondary = self.write_dataset("green-aqi-v6-future", 3.0, end)

    def truth(self, grid: str, t: datetime) -> float:
        return (40.0 if grid in self.high else 10.0) + (t - START) / HOUR

    def write_artifact(self, origin: datetime, mutate=None) -> None:
        predictions = []
        for h in (1, 2, 3):
            for grid in GRIDS:
                p = self.truth(grid, origin)
                # Dynamic is exact where PM2.5 is high and equals persistence elsewhere.
                d = self.truth(grid, origin + h * HOUR) if grid in self.high else p
                value, model, reason = select_v2(h, p, d)
                predictions.append({"grid_point_code": grid, "horizon_hours": h, "forecast_origin": origin.isoformat(),
                                    "target_timestamp": (origin + h * HOUR).isoformat(), "persistence_prediction": p,
                                    "dynamic_prediction": d, "hybrid_prediction": value, "selected_model": model,
                                    "primary_reason": reason, "secondary_flags": []})
        record = {"schema_version": "safe-selector-prospective-forecast-v1", "selector_id": SELECTOR_ID,
                  "forecast_origin": origin.isoformat(), "blinded": True, "run_status": "ok",
                  "model_manifest_sha256": sha(self.manifest), "selector_manifest_sha256": "s" * 64,
                  "input_provenance": [{"grid_point_code": g, "slot": origin.isoformat(), "aq_source_observed_at": origin.isoformat()} for g in GRIDS],
                  "predictions": predictions}
        if mutate:
            mutate(record)
        path = self.forecasts / f"{origin.strftime('%Y%m%dT%H0000Z')}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding="utf-8")

    def write_dataset(self, dataset_id: str, offset: float, end: datetime) -> Path:
        directory = self.root / "datasets" / dataset_id
        directory.mkdir(parents=True)
        rows, t = [], START + HOUR
        while t < end + 3 * HOUR:
            rows += [{"timestamp": t, "grid_point_code": g, "pm2_5": self.truth(g, t) + offset, "is_missing": False} for g in GRIDS]
            t += HOUR
        pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema([("timestamp", pa.timestamp("ms", tz="UTC")), ("grid_point_code", pa.string()),
                                                                    ("pm2_5", pa.float64()), ("is_missing", pa.bool_())])), directory / "air_quality.parquet")
        write_json(directory / "metadata.json", {"dataset_id": dataset_id, "start_time": (START + HOUR).isoformat(),
                                                 "end_time": (end + 3 * HOUR).isoformat(), "missing_data_statistics": {},
                                                 "checksums_sha256": {"air_quality.parquet": sha(directory / "air_quality.parquet")}})
        return directory

    def run(self, now=None, secondary=True):
        return evaluate(protocol_path=self.protocol, model_manifest_path=self.manifest, model_root=self.root / "experiments",
                        forecasts_dir=self.forecasts, primary_dir=self.primary, secondary_dir=self.secondary if secondary else None,
                        now=now or START + timedelta(days=1), protocol_sha256=sha(self.protocol))


class EvaluateV2ProspectiveTest(unittest.TestCase):
    def fixture(self, **kwargs):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Fixture(Path(temp.name), **kwargs)

    def test_good_selector_passes_every_gate(self):
        result = self.fixture().run()
        self.assertEqual([k for k, v in result["gates"].items() if not v["passed"]], [])
        self.assertTrue(result["supported"])
        self.assertIn("h2_h3_block_and_grid_majority", result["gates"])
        self.assertEqual(result["integrity"]["selector_replay_mismatches"], 0)

    def test_secondary_outcome_is_reported_but_not_gated(self):
        result = self.fixture().run()
        secondary = result["secondary_revised_history_non_gating"]["horizons"]["2"]["pooled"]
        self.assertGreater(secondary["persistence"]["mae"], result["horizons"]["2"]["pooled"]["persistence"]["mae"])
        self.assertTrue(result["supported"])
        self.assertIsNone(self.fixture().run(secondary=False)["secondary_revised_history_non_gating"])

    def test_refuses_before_evaluation_opens(self):
        with self.assertRaisesRegex(RuntimeError, "embargoed"):
            self.fixture().run(now=START)

    def test_tampered_hybrid_fails_integrity(self):
        fixture = self.fixture()
        fixture.write_artifact(START, lambda r: r["predictions"][-1].update(hybrid_prediction=r["predictions"][-1]["hybrid_prediction"] + 0.5))
        result = fixture.run()
        self.assertEqual(result["integrity"]["selector_replay_mismatches"], 1)
        self.assertFalse(result["gates"]["artifact_integrity_and_no_leakage"]["passed"])

    def test_wrong_selector_id_fails_integrity(self):
        fixture = self.fixture()
        fixture.write_artifact(START, lambda r: r.update(selector_id="safe-selector-v1"))
        self.assertEqual(fixture.run()["integrity"]["integrity_problems"], {"selector_id_mismatch": 1})

    def test_no_high_pm_fails_safety_gate(self):
        result = self.fixture(high_grids=0).run()
        self.assertFalse(result["gates"]["high_origin_pm25_safety"]["passed"])
        self.assertFalse(result["supported"])

    def test_non_gating_reports_do_not_change_the_verdict(self):
        result = self.fixture().run()
        self.assertTrue(result["supported"])
        boot = result["secondary_block_bootstrap_non_gating"]
        self.assertFalse(boot["gating"])
        self.assertEqual(set(boot["horizons"]), {"1", "2", "3"})
        self.assertEqual(set(boot["horizons"]["2"]["ci95_by_block_length_hours"]), {"24", "12", "48"})
        self.assertEqual(boot["horizons"]["2"]["gated_iid_ci95"],
                         result["horizons"]["2"]["hybrid_minus_persistence_mae_timestamp_bootstrap_95_ci"])
        registered = {g["id"] for g in json.loads((HERE / "protocols/safe-selector-v2-prospective.json").read_text(encoding="utf-8"))["success_gates"]}
        self.assertEqual(set(result["gates"]), registered)
        self.assertIsNone(result["lock"])

    def test_input_audit_counts_whole_hour_inputs(self):
        fixture = self.fixture()
        clean = fixture.run()["input_series_audit_non_gating"]
        self.assertEqual(clean["whole_hour_aq_inputs"], ORIGINS * len(GRIDS))  # fixture inputs sit on the hour
        def off_hour(record):
            for item in record["input_provenance"]:
                item["aq_source_observed_at"] = (START - timedelta(minutes=20)).isoformat()
        for i in range(ORIGINS):
            fixture.write_artifact(START + i * HOUR, off_hour)
        def one_whole_hour(record):
            off_hour(record)
            record["input_provenance"][0]["aq_source_observed_at"] = START.isoformat()
        fixture.write_artifact(START + HOUR, one_whole_hour)
        audit = fixture.run()["input_series_audit_non_gating"]
        self.assertFalse(audit["gating"])
        self.assertEqual(audit["aq_inputs"], ORIGINS * len(GRIDS))
        self.assertEqual(audit["whole_hour_aq_inputs"], 1)
        self.assertEqual(audit["origins_with_whole_hour_aq_inputs"], [(START + HOUR).isoformat()])

    def test_lock_requires_snapshot_frozen_from_locked_sql(self):
        fixture = self.fixture()
        lock = {"lock_sha256": "l" * 64, "files_sha256": {"research/sql/aq_first_release_hourly.sql": "q" * 64}}
        with self.assertRaisesRegex(RuntimeError, "locked first-release SQL"):
            evaluate(protocol_path=fixture.protocol, model_manifest_path=fixture.manifest, model_root=fixture.root / "experiments",
                     forecasts_dir=fixture.forecasts, primary_dir=fixture.primary, secondary_dir=None,
                     now=START + timedelta(days=1), protocol_sha256=sha(fixture.protocol), lock=lock)
        metadata_path = fixture.primary / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["definition_sql_sha256"] = "q" * 64
        write_json(metadata_path, metadata)
        result = evaluate(protocol_path=fixture.protocol, model_manifest_path=fixture.manifest, model_root=fixture.root / "experiments",
                          forecasts_dir=fixture.forecasts, primary_dir=fixture.primary, secondary_dir=None,
                          now=START + timedelta(days=1), protocol_sha256=sha(fixture.protocol), lock=lock)
        self.assertEqual(result["lock"], lock)

    def test_wrong_protocol_checksum_is_rejected(self):
        fixture = self.fixture()
        with self.assertRaisesRegex(RuntimeError, "protocol checksum"):
            evaluate(protocol_path=fixture.protocol, model_manifest_path=fixture.manifest, model_root=fixture.root / "experiments",
                     forecasts_dir=fixture.forecasts, primary_dir=fixture.primary, secondary_dir=None, now=START + timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
