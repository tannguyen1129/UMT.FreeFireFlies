"""Synthetic end-to-end tests for evaluate_safe_selector (no real outcomes are read)."""

import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from evaluate_safe_selector import evaluate
from safe_selector import select_forecast


HERE = Path(__file__).resolve().parent
START = datetime(2030, 1, 1, tzinfo=timezone.utc)
ORIGINS = 8
GRIDS = [f"G{index:03d}" for index in range(25)]
HIGH_GRID = "G000"
Q95 = {2: 5.0, 3: 5.0}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


def truth(grid: str, timestamp: datetime) -> float:
    """Linear +1 µg/m³ per hour; HIGH_GRID sits above the 35 µg/m³ guardrail."""
    hours = (timestamp - START).total_seconds() / 3600
    base = 40.0 if grid == HIGH_GRID else 10.0 + GRIDS.index(grid) * 0.1
    return base + hours


def iso(value: datetime) -> str:
    return value.isoformat()


class Fixture:
    def __init__(self, root: Path):
        self.root = root
        hour = timedelta(hours=1)
        end = START + ORIGINS * hour
        self.protocol = json.loads((HERE / "protocols/safe-selector-v1.json").read_text(encoding="utf-8"))
        self.protocol["future_window"].update(
            origin_start_inclusive=iso(START),
            origin_end_exclusive=iso(end),
            evaluation_opens=iso(end + 3 * hour),
        )
        self.protocol["weekly_blocks"] = [[iso(START + 2 * i * hour), iso(START + 2 * (i + 1) * hour)] for i in range(4)]

        selector_dir = root / "experiments/safe-selector-v1"
        write_json(
            selector_dir / "selector-manifest.json",
            {"thresholds": {str(h): {"correction_q95": v} for h, v in Q95.items()}},
        )
        write_json(selector_dir / "checksums.json", {"selector-manifest.json": sha(selector_dir / "selector-manifest.json")})
        (root / "experiments/model-x").mkdir(parents=True)
        (root / "experiments/model-x/model.pt").write_bytes(b"weights")
        write_json(
            selector_dir / "model-manifest.json",
            {
                "selector_manifest_sha256": sha(selector_dir / "selector-manifest.json"),
                "models": {"2": {"experiment_id": "model-x", "checksums_sha256": {"model.pt": sha(root / "experiments/model-x/model.pt")}}},
            },
        )
        self.protocol["selector_manifest"].update(
            sha256=sha(selector_dir / "selector-manifest.json"),
            selector_source_sha256=sha(HERE / "safe_selector.py"),
            thresholds={str(h): v for h, v in Q95.items()},
        )
        self.protocol["prospective_inference"]["model_manifest_sha256"] = sha(selector_dir / "model-manifest.json")
        self.protocol_path = root / "protocol.json"
        write_json(self.protocol_path, self.protocol)

        self.forecasts = root / "forecasts"
        for index in range(ORIGINS):
            origin = START + index * hour
            self.write_artifact(origin)

        dataset = root / "datasets/green-aqi-v4-future"
        dataset.mkdir(parents=True)
        rows = []
        timestamp = START
        while timestamp < end + 3 * hour:
            for grid in GRIDS:
                rows.append({"timestamp": timestamp, "grid_point_code": grid, "pm2_5": truth(grid, timestamp), "is_missing": False})
            timestamp += hour
        pq.write_table(
            pa.Table.from_pylist(
                rows,
                schema=pa.schema([
                    ("timestamp", pa.timestamp("ms", tz="UTC")),
                    ("grid_point_code", pa.string()),
                    ("pm2_5", pa.float64()),
                    ("is_missing", pa.bool_()),
                ]),
            ),
            dataset / "air_quality.parquet",
        )
        write_json(
            dataset / "metadata.json",
            {
                "dataset_id": "green-aqi-v4-future",
                "start_time": iso(START),
                "end_time": iso(end + 3 * hour),
                "checksums_sha256": {"air_quality.parquet": sha(dataset / "air_quality.parquet")},
                "missing_data_statistics": {},
            },
        )
        self.dataset = dataset
        self.selector_dir = selector_dir

    def write_artifact(self, origin: datetime, mutate=None) -> None:
        predictions = []
        for horizon in (1, 2, 3):
            for grid in GRIDS:
                persistence = truth(grid, origin)
                # Dynamic is perfect on normal grids and 5 µg/m³ too high on the high grid.
                dynamic = persistence + horizon + (5.0 if grid == HIGH_GRID else 0.0)
                decision = select_forecast(
                    horizon_hours=horizon,
                    origin_timestamp=origin,
                    origin_observed_at=origin,
                    origin_pm25=persistence,
                    persistence_prediction=persistence,
                    dynamic_prediction=dynamic,
                    dynamic_available=True,
                    selector_manifest_valid=True,
                    correction_q95=Q95.get(horizon),
                    provenance={},
                )
                predictions.append({
                    "grid_point_code": grid,
                    "horizon_hours": horizon,
                    "forecast_origin": iso(origin),
                    "target_timestamp": iso(origin + timedelta(hours=horizon)),
                    "persistence_prediction": persistence,
                    "dynamic_prediction": dynamic,
                    "hybrid_prediction": decision["prediction"],
                    "selected_model": decision["selected_model"],
                    "primary_reason": decision["primary_reason"],
                    "secondary_flags": decision["secondary_flags"],
                })
        record = {
            "schema_version": "safe-selector-prospective-forecast-v1",
            "forecast_origin": iso(origin),
            "blinded": True,
            "run_status": "ok",
            "model_manifest_sha256": self.protocol["prospective_inference"]["model_manifest_sha256"],
            "selector_manifest_sha256": self.protocol["selector_manifest"]["sha256"],
            "input_provenance": [{"grid_point_code": g, "slot": iso(origin), "aq_source_observed_at": iso(origin)} for g in GRIDS],
            "predictions": predictions,
        }
        if mutate:
            mutate(record)
        path = self.forecasts / f"{origin.strftime('%Y%m%dT%H0000Z')}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            os.chmod(path, 0o644)
        path.write_text(json.dumps(record), encoding="utf-8")

    def run(self, now=None):
        return evaluate(
            protocol_path=self.protocol_path,
            selector_dir=self.selector_dir,
            selector_source=HERE / "safe_selector.py",
            model_root=self.root / "experiments",
            forecasts_dir=self.forecasts,
            dataset_dir=self.dataset,
            now=now or START + timedelta(days=1),
            protocol_sha256=sha(self.protocol_path),
        )


class EvaluateSafeSelectorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fixture = Fixture(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_good_selector_passes_every_gate(self):
        result = self.fixture.run()
        self.assertEqual({k: v["passed"] for k, v in result["gates"].items() if not v["passed"]}, {})
        self.assertTrue(result["supported"])
        self.assertEqual(result["integrity"]["present_origins"], ORIGINS)
        self.assertEqual(result["horizons"]["2"]["valid_keys"], ORIGINS * len(GRIDS))
        self.assertAlmostEqual(result["horizons"]["2"]["pooled"]["dynamic"]["mae"], 5.0 / len(GRIDS))
        self.assertEqual(result["horizons"]["2"]["high_origin_pm25_slice"]["hybrid"]["n"], ORIGINS)

    def test_refuses_before_evaluation_opens(self):
        with self.assertRaisesRegex(RuntimeError, "embargoed"):
            self.fixture.run(now=START)

    def test_tampered_hybrid_fails_integrity_gate(self):
        def mutate(record):
            record["predictions"][-1]["hybrid_prediction"] += 0.5
        self.fixture.write_artifact(START, mutate)
        result = self.fixture.run()
        self.assertEqual(result["integrity"]["selector_replay_mismatches"], 1)
        self.assertFalse(result["gates"]["artifact_integrity_and_no_leakage"]["passed"])
        self.assertFalse(result["supported"])

    def test_feature_after_origin_fails_leakage_gate(self):
        def mutate(record):
            record["input_provenance"][0]["aq_source_observed_at"] = iso(START + timedelta(minutes=5))
        self.fixture.write_artifact(START, mutate)
        result = self.fixture.run()
        self.assertEqual(result["integrity"]["integrity_problems"], {"feature_after_origin": 1})
        self.assertFalse(result["gates"]["artifact_integrity_and_no_leakage"]["passed"])

    def test_missing_origin_is_reported_and_excluded(self):
        (self.fixture.forecasts / f"{START.strftime('%Y%m%dT%H0000Z')}.json").unlink()
        result = self.fixture.run()
        self.assertEqual(result["integrity"]["missing_origins"], [iso(START)])
        self.assertEqual(result["horizons"]["3"]["valid_keys"], (ORIGINS - 1) * len(GRIDS))

    def test_worse_hybrid_is_a_null_result(self):
        # Hybrid always picks a dynamic forecast that is wrong by 4 µg/m³: worse than persistence at h2.
        for index in range(ORIGINS):
            origin = START + timedelta(hours=index)

            def mutate(record):
                for row in record["predictions"]:
                    if row["horizon_hours"] > 1 and row["grid_point_code"] != HIGH_GRID:
                        row["dynamic_prediction"] = row["persistence_prediction"] - 4.0
                        row["hybrid_prediction"] = row["dynamic_prediction"]
            self.fixture.write_artifact(origin, mutate)
        result = self.fixture.run()
        self.assertFalse(result["gates"]["h2_h3_pooled_better_than_persistence"]["passed"])
        self.assertFalse(result["supported"])

    def test_wrong_protocol_checksum_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "protocol checksum"):
            evaluate(
                protocol_path=self.fixture.protocol_path,
                selector_dir=self.fixture.selector_dir,
                selector_source=HERE / "safe_selector.py",
                model_root=self.fixture.root / "experiments",
                forecasts_dir=self.fixture.forecasts,
                dataset_dir=self.fixture.dataset,
                now=START + timedelta(days=1),
            )


if __name__ == "__main__":
    unittest.main()
