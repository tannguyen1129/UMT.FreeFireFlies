"""Secondary comparators: frozen V2 models run on the V3 record (common cutoff).

Calls the unchanged V2 functions research/ml/prospective_forecast.infer_dynamic and
select_v2 on the tensor that pipeline.features.build produced for V3. V3 FIELDS equal
V2 FEATURE_NAMES, so the record history is the V2 feature tensor. Artifacts are checked
against the registered V2 model manifest. No decision gate depends on these models.
Inputs differ from the V2 system in one way: weather is ICON Single Runs, not the
Open-Meteo best-match forecast that V2 fetched at run time.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT.parent / "ml")]
from pipeline.events import canonical, sha, stamp, utc  # noqa: E402
from pipeline.features import Missing, build  # noqa: E402

V2_MODEL_MANIFEST_SHA256 = "a4720114e57f4310e59f35d99239effa51a4f1d248ea3c0a7d834cceaaa431d9"
V2_SELECTOR_MANIFEST_SHA256 = "3d56917563f78efa3d47ca7811b16dfb3a7a6eaa68119df58e4291b574200d79"
# Named V2-ICON: frozen V2 models under V3 (ICON) inputs, not the original V2 system.
DYNAMIC, SELECTOR = "V2-ICON-Dynamic-STGNN", "V2-ICON-Safe-Selector"


class ComparatorConflict(RuntimeError):
    """A re-issued comparator origin differs from the committed record."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS comparator_issues(
 origin TEXT PRIMARY KEY, issued_at TEXT NOT NULL, status TEXT NOT NULL,
 detail TEXT NOT NULL, record_hash TEXT, artifact_hash TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS comparator_forecasts(
 origin TEXT NOT NULL, grid_id TEXT NOT NULL, h INTEGER NOT NULL, model TEXT NOT NULL,
 value REAL NOT NULL, path TEXT NOT NULL,
 PRIMARY KEY(origin, grid_id, h, model)) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS ci_frozen BEFORE UPDATE ON comparator_issues BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS ci_kept BEFORE DELETE ON comparator_issues BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS cf_frozen BEFORE UPDATE ON comparator_forecasts BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS cf_kept BEFORE DELETE ON comparator_forecasts BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""


class V2Comparators:
    def __init__(self, model_root):
        import prospective_forecast as pf
        from run_static_stgnn import FEATURE_NAMES

        self.pf, self.names = pf, list(FEATURE_NAMES)
        self.root = Path(model_root)
        manifest_path = self.root / "safe-selector-v1/model-manifest.json"
        selector_path = self.root / "safe-selector-v1/selector-manifest.json"
        if pf.sha256(manifest_path) != V2_MODEL_MANIFEST_SHA256:
            raise ValueError("V2 model manifest differs from the registered one")
        if pf.sha256(selector_path) != V2_SELECTOR_MANIFEST_SHA256:
            raise ValueError("V2 selector manifest differs from the registered one")
        self.manifest = pf.load_json(manifest_path)
        pf.verify_model_artifacts(self.root, self.manifest)
        code = {
            name: pf.sha256(ROOT.parent / "ml" / name)
            for name in ("prospective_forecast.py", "run_static_stgnn.py", "run_dynamic_stgnn.py", "run_persistence.py")
        }
        code["serving/comparators.py"] = pf.sha256(Path(__file__).resolve())
        self.hash = sha(canonical({"manifest": V2_MODEL_MANIFEST_SHA256, **code}).encode())

    def forecast(self, record, grid):
        if record["fields"] != self.names:
            raise ValueError("V3 record fields differ from V2 feature names")
        features, nodes = record["history"], record["nodes"]
        persistence = [float(row[0]) for row in features[-1]]
        dynamic, hybrid = {}, {}
        for h in (1, 2, 3):
            item = self.manifest["models"][str(h)]
            dyn = self.pf.infer_dynamic(self.root / item["experiment_id"], nodes, grid, features)
            for j, node in enumerate(nodes):
                value, _, reason = self.pf.select_v2(h, persistence[j], dyn[j])
                dynamic[node, h] = dyn[j]
                hybrid[node, h] = (value, reason)
        return dynamic, hybrid


def open_tables(store):
    store.executescript(SCHEMA)


def compute(shadow, grid, comps, origin):
    try:
        record = build(shadow, grid, origin, aq_source="openweathermap", weather_source="open-meteo")
    except Missing as error:
        return "missing_inputs", str(error), None, []
    dynamic, hybrid = comps.forecast(record, grid)
    rows = []
    for (node, h), value in dynamic.items():
        rows.append((node, h, DYNAMIC, float(value), "model"))
        rows.append((node, h, SELECTOR, float(hybrid[node, h][0]), hybrid[node, h][1]))
    return "ok", "", sha(canonical(record).encode()), sorted(rows)


def issue(shadow, store, grid, comps, origin, now, deadline, clock):
    origin, now = utc(origin), utc(now)
    key = stamp(origin)
    status, detail, record_hash, rows = compute(shadow, grid, comps, origin)
    old = store.execute(
        "SELECT status, detail, record_hash, artifact_hash FROM comparator_issues WHERE origin=?", (key,)
    ).fetchone()
    if old:
        prior = store.execute(
            "SELECT grid_id, h, model, value, path FROM comparator_forecasts WHERE origin=? ORDER BY grid_id, h, model",
            (key,),
        ).fetchall()
        if tuple(old) != (status, detail, record_hash, comps.hash) or [tuple(r) for r in prior] != rows:
            raise ComparatorConflict(f"comparator re-issue of {key} differs from the committed record")
        return {"origin": key, "comparators": "verified_identical", "rows": len(rows)}
    issued_at = stamp(clock())
    if now - origin > deadline or utc(issued_at) - origin > deadline:
        return {"origin": key, "comparators": "late_refused"}
    with store:
        store.execute(
            "INSERT INTO comparator_issues VALUES(?,?,?,?,?,?)",
            (key, issued_at, status, detail, record_hash, comps.hash),
        )
        store.executemany(
            "INSERT INTO comparator_forecasts VALUES(?,?,?,?,?,?)", [(key, *r) for r in rows]
        )
    return {"origin": key, "comparators": "issued", "status": status, "rows": len(rows)}

