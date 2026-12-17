"""Prospective V3 forecaster.

Reads the shadow event store read-only through pipeline.features (cutoff = origin) and
appends forecasts to a separate, append-only store. Minimal runtime: numpy + LightGBM.
Inference must equal adaptive/bundle.py Candidate.forecast (see test_serving.py).
"""

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

# isort: split
import lightgbm as lgb

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT / "adaptive")]
from pipeline.events import FIELDS, canonical, sha, stamp, utc  # noqa: E402
from pipeline.features import Missing, asof, build  # noqa: E402
from selector import predict  # noqa: E402

COLS = [
    "pm2_5",
    "wind_speed",
    "wind_direction",
    "hour_sin",
    "hour_cos",
    "day_sin",
    "day_cos",
    "latitude",
    "longitude",
]
SOURCES = {"aq_source": "openweathermap", "weather_source": "open-meteo"}
# Before any observation eligible as a 1h target exists (window [origin+15m, origin+1h]).
DEADLINE = timedelta(minutes=15)
OFFICIAL = "V3-B1-M3"
MODELS = ("Persistence", OFFICIAL, "M3-raw")
STORE = """
CREATE TABLE IF NOT EXISTS issues(
 origin TEXT PRIMARY KEY, issued_at TEXT NOT NULL, status TEXT NOT NULL,
 detail TEXT NOT NULL, record_hash TEXT, artifact_hash TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS forecasts(
 origin TEXT NOT NULL, grid_id TEXT NOT NULL, h INTEGER NOT NULL, model TEXT NOT NULL,
 value REAL NOT NULL, alpha REAL, path TEXT NOT NULL,
 PRIMARY KEY(origin, grid_id, h, model)) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS issues_frozen BEFORE UPDATE ON issues BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS issues_kept BEFORE DELETE ON issues BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_frozen BEFORE UPDATE ON forecasts BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_kept BEFORE DELETE ON forecasts BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""
STORE_ID = 310005


class Conflict(RuntimeError):
    """A re-issued origin differs from the committed record."""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def artifact_files(results):
    results = Path(results)
    return {
        "adaptive/results/bundle.json": results / "bundle.json",
        "adaptive/results/candidate.json": results / "candidate.json",
        "adaptive/results/weights.json": results / "weights.json",
        "adaptive/results/m3_h2.txt": results / "m3_h2.txt",
        "adaptive/results/m3_h3.txt": results / "m3_h3.txt",
        "adaptive/selector.py": ROOT / "adaptive/selector.py",
        "pipeline/features.py": ROOT / "pipeline/features.py",
        "pipeline/events.py": ROOT / "pipeline/events.py",
        "serving/forecaster.py": Path(__file__).resolve(),
    }


def artifact_set(results):
    """One hash over every file that defines a forecast, stored with each issue."""
    hashes = {k: digest(v) for k, v in artifact_files(results).items()}
    return sha(canonical(hashes).encode()), hashes


def encode(x, mean, std):
    z = ((x - mean) / std).astype("f")
    lag = z[23 - np.arange(24), :, 0].T  # node x 24, newest first
    return np.concatenate([lag, z[23, :, 1:]], axis=1)


class Model:
    def __init__(self, results):
        results = Path(results)
        self.spec = json.loads((results / "bundle.json").read_text())
        for name, expected in self.spec["hashes"].items():
            if digest(results / name) != expected:
                raise ValueError(f"artifact hash {name}")
        self.cfg = json.loads((results / "candidate.json").read_text())
        if (
            self.cfg["model"] != OFFICIAL
            or self.cfg["selector"] != digest(ROOT / "adaptive/selector.py")
            or self.spec["columns"] != COLS
        ):
            raise ValueError("selector or schema drift")
        self.trees = [
            lgb.Booster(model_file=str(results / f"m3_h{h}.txt")) for h in (2, 3)
        ]
        self.mean = np.array(self.spec["mean"])
        self.std = np.array(self.spec["std"])
        self.hash, self.hashes = artifact_set(results)

    def forecast(self, record):
        origin = utc(record["origin"])
        if (
            origin < utc(self.spec["forecast_valid_from"])
            or utc(record["cutoff"]) != origin
        ):
            raise ValueError("outside time contract")
        if record["nodes"] != self.spec["nodes"] or record["fields"] != FIELDS:
            raise ValueError("schema mismatch")
        hist = np.asarray(record["history"], float)
        if hist.shape != (24, len(self.spec["nodes"]), len(FIELDS)):
            raise ValueError("window mismatch")
        x = hist[:, :, [FIELDS.index(k) for k in COLS]]
        if not np.allclose(x[-1, :, -2:], self.spec["coords"], rtol=0, atol=1e-6):
            raise ValueError("grid mismatch")
        p = np.repeat(x[-1, :, 0, None], 3, 1)
        if np.any(p < 0) or not np.isfinite(p).all():
            raise ValueError("invalid current AQ")
        good = (
            np.isfinite(x[:, :, 0]).all(0)
            & (x[:, :, 0] >= 0).all(0)
            & np.isfinite(x[-1]).all(1)
            & (x[-1, :, 1] >= 0)
            & (x[-1, :, 2] >= 0)
            & (x[-1, :, 2] <= 360)
        )
        m = np.full_like(p, np.nan)
        if good.any():
            xv = encode(x, self.mean, self.std)[good]
            for h, tree in enumerate(self.trees, 1):
                m[good, h] = np.maximum(0, p[good, h] + tree.predict(xv, num_threads=1))
        v3, alpha = predict(self.cfg, p, m)
        return p, m, v3, alpha, good


def open_shadow(path):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=60)
    db.row_factory = sqlite3.Row
    return db


def open_store(path):
    db = sqlite3.connect(path, timeout=60)
    found = db.execute("PRAGMA application_id").fetchone()[0]
    if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] and found != STORE_ID:
        db.close()
        raise ValueError("not a V3 forecast store")
    db.executescript(f"PRAGMA application_id={STORE_ID};" + STORE)
    return db


def compute(shadow, grid, model, origin):
    """Rows (grid_id, h, model, value, alpha, path) for one origin. Pure function of inputs <= origin."""
    try:
        record = build(shadow, grid, origin, **SOURCES)
    except Missing as error:
        # Builder could not form a record: persistence wherever the current value exists.
        rows = []
        for point in sorted(grid["points"], key=lambda p: p["id"]):
            try:
                values, _ = asof(shadow, point["id"], SOURCES["aq_source"], origin, origin)
            except Missing:
                continue
            pm = float(values["pm2_5"])
            for h in (1, 2, 3):
                rows.append((point["id"], h, "Persistence", pm, None, "persistence"))
                rows.append((point["id"], h, OFFICIAL, pm, 0.0, "fallback:missing_inputs"))
        return "fallback", str(error), None, rows
    p, m, v3, alpha, good = model.forecast(record)
    rows = []
    for j, g in enumerate(record["nodes"]):
        for h in (1, 2, 3):
            i = h - 1
            rows.append((g, h, "Persistence", float(p[j, i]), None, "persistence"))
            path = "persistence" if h == 1 else ("model" if good[j] else "fallback:invalid_channel")
            rows.append((g, h, OFFICIAL, float(v3[j, i]), float(alpha[j, i]), path))
            if h > 1 and good[j]:
                rows.append((g, h, "M3-raw", float(m[j, i]), 1.0, "model"))
    return "ok", "", sha(canonical(record).encode()), rows


def committed(store, origin):
    issue = store.execute(
        "SELECT status, detail, record_hash, artifact_hash FROM issues WHERE origin=?",
        (origin,),
    ).fetchone()
    rows = store.execute(
        "SELECT grid_id, h, model, value, alpha, path FROM forecasts WHERE origin=?"
        " ORDER BY grid_id, h, model",
        (origin,),
    ).fetchall()
    return issue, rows


def issue(shadow, store, grid, model, origin, now, clock=None):
    """Issue one origin. Re-issuing verifies byte equality; late first issues are refused."""
    origin, now = utc(origin), utc(now)
    if origin.minute or origin.second or origin.microsecond:
        raise ValueError("origin must be on the hour")
    if now < origin:
        raise ValueError("origin in the future")
    key = stamp(origin)
    status, detail, record_hash, rows = compute(shadow, grid, model, origin)
    rows = sorted(rows, key=lambda r: (r[0], r[1], r[2]))
    old_issue, old_rows = committed(store, key)
    if old_issue:
        if tuple(old_issue) != (status, detail, record_hash, model.hash) or [
            tuple(r) for r in old_rows
        ] != rows:
            raise Conflict(f"re-issue of {key} differs from the committed record")
        return {"origin": key, "result": "verified_identical", "rows": len(rows)}
    if now - origin > DEADLINE:
        return {"origin": key, "result": "late_refused"}
    issued_at = stamp((clock or now_utc)())
    if utc(issued_at) - origin > DEADLINE:
        return {"origin": key, "result": "late_refused"}
    with store:
        store.execute(
            "INSERT INTO issues VALUES(?,?,?,?,?,?)",
            (key, issued_at, status, detail, record_hash, model.hash),
        )
        store.executemany(
            "INSERT INTO forecasts VALUES(?,?,?,?,?,?,?)", [(key, *r) for r in rows]
        )
    return {"origin": key, "result": "issued", "status": status, "rows": len(rows), "issued_at": issued_at}


def now_utc():
    return datetime.now(timezone.utc)


def hours(first, last):
    t = utc(first)
    while t <= utc(last):
        yield t
        t += timedelta(hours=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["run", "verify"])
    ap.add_argument("--shadow", required=True)
    ap.add_argument("--store", required=True)
    ap.add_argument("--grid", required=True)
    ap.add_argument("--results", default=str(ROOT / "adaptive/results"))
    ap.add_argument("--first", help="verify: first origin")
    ap.add_argument("--last", help="verify: last origin")
    ap.add_argument("--v2-models", help="model root with the frozen V2 artifacts; enables secondary comparators")
    a = ap.parse_args(argv)
    grid = json.loads(Path(a.grid).read_text())
    model = Model(a.results)
    shadow = open_shadow(a.shadow)
    store = open_store(a.store)
    now = now_utc()
    comps = None
    if a.v2_models:
        import comparators

        comparators.open_tables(store)
    if a.command == "run":
        origin = now.replace(minute=0, second=0, microsecond=0)
        out = issue(shadow, store, grid, model, origin, now)
        out["artifact_hash"] = model.hash
        print(json.dumps(out))
        if not a.v2_models:
            return 0
        try:  # the official forecast is already committed; comparators never block it
            comps = comparators.V2Comparators(a.v2_models)
            extra = comparators.issue(shadow, store, grid, comps, origin, now, DEADLINE, now_utc)
            print(json.dumps({**extra, "comparator_hash": comps.hash}))
            return 0
        except Exception as error:
            print(json.dumps({"origin": out["origin"], "comparators": "error", "detail": f"{type(error).__name__}: {error}"}))
            return 3
    if a.v2_models:
        comps = comparators.V2Comparators(a.v2_models)
    bad = 0
    for origin in hours(a.first, a.last):
        key = stamp(origin)
        if not committed(store, key)[0]:
            print(json.dumps({"origin": key, "result": "not_issued"}))
            continue
        try:
            print(json.dumps(issue(shadow, store, grid, model, origin, now)))
        except Conflict as error:
            bad += 1
            print(json.dumps({"origin": key, "result": "CONFLICT", "detail": str(error)}))
        if comps and store.execute("SELECT 1 FROM comparator_issues WHERE origin=?", (key,)).fetchone():
            try:
                print(json.dumps(comparators.issue(shadow, store, grid, comps, origin, now, DEADLINE, now_utc)))
            except comparators.ComparatorConflict as error:
                bad += 1
                print(json.dumps({"origin": key, "comparators": "CONFLICT", "detail": str(error)}))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
