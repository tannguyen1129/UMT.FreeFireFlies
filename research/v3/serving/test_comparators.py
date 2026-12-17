"""The V2 comparator adapter must equal the unchanged V2 create_record on identical inputs."""

import os
import shutil
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import forecaster as fc  # noqa: E402
import test_serving as ts  # noqa: E402

from pipeline.events import WEATHER, connect, utc  # noqa: E402


def model_root():
    for path in (
        os.environ.get("V2_MODEL_ROOT"),
        "/app/experiments",
        str(HERE.parents[3] / "UMT.FreeFireFlies/experiments"),
    ):
        if path and (Path(path) / "safe-selector-v1/model-manifest.json").exists():
            return Path(path)
    return None


ROOT = model_root()
try:
    import torch  # noqa: F401

    import comparators as cp
except Exception as error:  # pragma: no cover
    cp, IMPORT_ERROR = None, error
else:
    IMPORT_ERROR = None


@unittest.skipIf(cp is None or ROOT is None, f"V2 runtime unavailable: {IMPORT_ERROR or 'no model root'}")
class V2Adapter(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        db = connect(self.dir / "shadow.sqlite")
        # PM above 35 at some points so the selector exercises both branches.
        ts.fill(db)
        db.close()
        self.shadow = fc.open_shadow(self.dir / "shadow.sqlite")
        self.addCleanup(self.shadow.close)
        self.comps = cp.V2Comparators(ROOT)

    def test_equals_v2_create_record(self):
        import prospective_forecast as pf

        record = fc.build(self.shadow, ts.GRID, ts.O, **fc.SOURCES)
        for row in record["history"]:  # lift a few points over the V2 threshold
            for j in (0, 4, 9):
                row[j][0] += 40.0
        dynamic, hybrid = self.comps.forecast(record, ts.GRID)
        slots = pf.hourly_slots(ts.O)
        aq_rows, weather_rows = {}, {}
        for j, node in enumerate(record["nodes"]):
            aq_rows[node] = [{"observed_at": s, "pm2_5": record["history"][i][j][0]} for i, s in enumerate(slots)]
            weather_rows[node] = {
                s: dict(zip(WEATHER, record["history"][i][j][1:8], strict=True)) for i, s in enumerate(slots)
            }
        manifest = pf.load_json(ROOT / "safe-selector-v1/model-manifest.json")
        manifest["manifest_sha256"] = cp.V2_MODEL_MANIFEST_SHA256
        ref = pf.create_record(ts.O, ts.GRID, aq_rows, weather_rows, ROOT, manifest, None)
        reasons = set()
        for p in ref["predictions"]:
            key = (p["grid_point_code"], p["horizon_hours"])
            self.assertEqual(dynamic[key], p["dynamic_prediction"])
            self.assertEqual(hybrid[key][0], p["hybrid_prediction"])
            self.assertEqual(hybrid[key][1], p["primary_reason"])
            reasons.add(p["primary_reason"])
        self.assertEqual(reasons, {"persistence_h1", "dynamic_high_origin_pm25", "persistence_below_threshold"})

    def test_issue_verify_and_store(self):
        store = fc.open_store(self.dir / "f.sqlite")
        self.addCleanup(store.close)
        cp.open_tables(store)
        now = ts.O + timedelta(minutes=7)
        first = cp.issue(self.shadow, store, ts.GRID, self.comps, ts.O, now, fc.DEADLINE, lambda: now)
        self.assertEqual((first["comparators"], first["rows"]), ("issued", 150))
        again = cp.issue(self.shadow, store, ts.GRID, self.comps, ts.O, ts.O + timedelta(hours=5), fc.DEADLINE, lambda: now)
        self.assertEqual(again["comparators"], "verified_identical")
        late = cp.issue(self.shadow, store, ts.GRID, self.comps, ts.O + timedelta(hours=1), ts.O + timedelta(minutes=120), fc.DEADLINE, lambda: ts.O + timedelta(minutes=120))
        self.assertEqual(late["comparators"], "late_refused")
        with self.assertRaises(Exception):
            store.execute("DELETE FROM comparator_forecasts")
        h1 = store.execute(
            "SELECT count(*) FROM comparator_forecasts WHERE model=? AND h=1 AND path='persistence_h1'", (cp.SELECTOR,)
        ).fetchone()[0]
        self.assertEqual(h1, 25)
        self.assertTrue(utc(store.execute("SELECT issued_at FROM comparator_issues").fetchone()[0]) == now)

    def test_tampered_artifact_rejected(self):
        copy = self.dir / "models"
        shutil.copytree(ROOT / "safe-selector-v1", copy / "safe-selector-v1")
        for h in (1, 2, 3):
            name = f"m5.3-rolling-h{h}-f7-residual-dynamic-stgnn"
            (copy / name).mkdir()
            for f in ("model.pt", "scaler.json", "dynamic-graph.json", "config.json"):
                shutil.copy(ROOT / name / f, copy / name / f)
        cp.V2Comparators(copy)
        with (copy / "m5.3-rolling-h2-f7-residual-dynamic-stgnn/scaler.json").open("a") as f:
            f.write(" ")
        with self.assertRaises(RuntimeError):
            cp.V2Comparators(copy)


if __name__ == "__main__":
    unittest.main()
