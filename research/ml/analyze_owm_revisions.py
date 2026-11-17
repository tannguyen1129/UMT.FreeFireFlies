#!/usr/bin/env python3
"""OWM air_pollution revision study: implements protocols/owm-revision-study-plan.json
as amended by protocols/owm-revision-study-plan-amendment-1.json (descriptive, no gates).

Blinding: the first-release and revised values in the study period are the outcomes of
the safe-selector v2 prospective confirmation. The CLI refuses to run before
2026-12-22T12:00Z, unless the v2 evaluation.json exists with a valid checksum, and unless
the first-release snapshot is the one that evaluation used. Written and tested on
synthetic data only, before any study-period value was read.

Notation (plan): h_f(g, H) value of whole hour H for grid g in the snapshot fetched at f;
age a = f - H in hours; FR(g, H) first-release value; v_a, v_first, v_final as defined.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from block_bootstrap import moving_block_bootstrap_ci

PLAN_SHA256 = "e06715e715a666940650c9d85f2830d4468d4cf7686c03f34c94923551b62665"
AMENDMENT_SHA256 = "59efdd3f2bdb010d872863bb2b130376231a502abe6f2bdad1a1c44d8b8c1ba4"
STUDY_START = datetime(2026, 11, 17, 1, tzinfo=timezone.utc)
STUDY_END = datetime(2026, 12, 15, 3, tzinfo=timezone.utc)  # exclusive
EARLIEST_RUN = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
FR_DATASET_ID = "green-aqi-v6-first-release"

AGES = (1, 3, 6, 12, 24, 48, 72, 120, 168)  # 168 means v_final (amendment 1)
Q3_AGES = (24, 168)
Q5_AGES = (1, 24, 168)
TOLERANCE = 0.005
MAX_LATE_HOURS = 2.0
FINAL_MIN_AGE, FINAL_MAX_AGE = 166.0, 168.0
HIGH_PM = 35.0
BLOCK_HOURS = 24
SEED_BASE = 2042
SAMPLES = 10_000
MODELS = {"persistence": "persistence_prediction", "dynamic": "dynamic_prediction", "v2": "hybrid_prediction"}
HOUR_S = 3600.0


# ---------------------------------------------------------------- loading

def whole_hours(start: datetime, end: datetime) -> list[datetime]:
    out, cursor = [], start
    while cursor < end:
        out.append(cursor)
        cursor += timedelta(hours=1)
    return out


def load_snapshots(directory: Path, hours: list[datetime], grids: list[str]) -> dict[str, Any]:
    """Value matrices M[g][h, s] (NaN = absent) for study hours h and snapshots s in time order."""
    first, last = hours[0], hours[-1] + timedelta(hours=FINAL_MAX_AGE + MAX_LATE_HOURS + 1)
    files = []
    for path in sorted(directory.glob("*.json.gz")):
        fetched = datetime.strptime(path.name[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        if first <= fetched <= last:
            files.append((fetched, path))
    files.sort()
    hour_index = {int(h.timestamp()): i for i, h in enumerate(hours)}
    grid_index = {g: i for i, g in enumerate(grids)}
    matrix = np.full((len(grids), len(hours), len(files)), np.nan, dtype=np.float64)
    inventory = []
    for s, (fetched, path) in enumerate(files):
        inventory.append(f"{path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
        for grid, pairs in payload.get("points", {}).items():
            g = grid_index.get(grid)
            if g is None:
                continue
            for dt, value in pairs:
                h = hour_index.get(int(dt))
                if h is not None and value is not None:
                    matrix[g, h, s] = float(value)
    return {
        "fetch_epoch": np.array([f.timestamp() for f, _ in files], dtype=np.float64),
        "matrix": matrix,
        "inventory_sha256": hashlib.sha256("\n".join(inventory).encode()).hexdigest(),
        "files": len(files),
    }


# ---------------------------------------------------------------- per-key values

def lookup(snap: dict[str, Any], hours: list[datetime], grids: list[str]) -> dict[str, Any]:
    """v_a for every age, v_first, v_final, settling age and missing reasons, per (g, h)."""
    fetch = snap["fetch_epoch"]
    matrix = snap["matrix"]
    n_g, n_h = len(grids), len(hours)
    values = {a: np.full((n_g, n_h), np.nan) for a in AGES}
    reasons = {a: np.full((n_g, n_h), "", dtype=object) for a in AGES}
    first = np.full((n_g, n_h), np.nan)
    settle = np.full((n_g, n_h), np.nan)
    settle_undefined = Counter()
    for h, hour in enumerate(hours):
        base = hour.timestamp()
        lo = int(np.searchsorted(fetch, base, "left"))
        hi = int(np.searchsorted(fetch, base + FINAL_MAX_AGE * HOUR_S, "right"))  # snapshots with 0 <= age <= 168
        ages = (fetch[lo:hi] - base) / HOUR_S
        for g in range(n_g):
            series = matrix[g, h, lo:hi]
            seen = ~np.isnan(series)
            if seen.any():
                first[g, h] = series[np.argmax(seen)]
            # v_a for a < 168: first snapshot at or after H + a, at most 2 h late
            for a in AGES[:-1]:
                s = int(np.searchsorted(fetch, base + a * HOUR_S, "left"))
                if s >= len(fetch) or (fetch[s] - base) / HOUR_S - a > MAX_LATE_HOURS:
                    reasons[a][g, h] = "snapshot_gap"
                elif np.isnan(matrix[g, h, s]):
                    reasons[a][g, h] = "value_absent"
                else:
                    values[a][g, h] = matrix[g, h, s]
            # v_final: last snapshot with age <= 168 that has the value, age >= 166
            final_idx = int(np.flatnonzero(seen)[-1]) if seen.any() else -1
            if final_idx >= 0 and ages[final_idx] >= FINAL_MIN_AGE:
                values[168][g, h] = series[final_idx]
            else:
                in_range = ((ages >= FINAL_MIN_AGE) & (ages <= FINAL_MAX_AGE)).any()
                reasons[168][g, h] = "value_absent" if in_range else "snapshot_gap"
                settle_undefined["final_missing"] += 1
                continue
            # settling age (amendment 1)
            final = series[final_idx]
            changed = seen & (np.abs(series - final) >= TOLERANCE)
            changed[final_idx + 1:] = False
            start = int(np.flatnonzero(changed)[-1]) + 1 if changed[: final_idx + 1].any() else 0
            later_seen = np.flatnonzero(seen[start: final_idx + 1])
            k = start + int(later_seen[0])  # earliest observed index of the settled run
            window = slice(k, len(series))
            if (~seen[window]).any():
                settle_undefined["value_absent_after_settling"] += 1
                continue
            if len(ages[window]) > 1 and np.max(np.diff(ages[window])) > MAX_LATE_HOURS:
                settle_undefined["snapshot_gap_after_settling"] += 1
                continue
            settle[g, h] = ages[k]
    return {"values": values, "reasons": reasons, "first": first, "settle": settle,
            "settle_undefined": dict(settle_undefined)}


# ---------------------------------------------------------------- statistics

def describe(diff: np.ndarray) -> dict[str, Any]:
    """Summary of v_a - FR differences."""
    diff = diff[~np.isnan(diff)]
    if diff.size == 0:
        return {"n": 0}
    absolute = np.abs(diff)
    return {
        "n": int(diff.size),
        "mae": float(absolute.mean()),
        "median_abs": float(np.median(absolute)),
        "p90_abs": float(np.percentile(absolute, 90)),
        "max_abs": float(absolute.max()),
        "mean_signed": float(diff.mean()),
        "share_unchanged": float((absolute < TOLERANCE).mean()),
    }


def missing_counts(fr: np.ndarray, reasons: np.ndarray) -> dict[str, int]:
    counts = Counter()
    counts["no_first_release"] = int(np.isnan(fr).sum())
    for reason in ("snapshot_gap", "value_absent"):
        counts[reason] = int(((reasons == reason) & ~np.isnan(fr)).sum())
    return dict(counts)


def analyze(snap: dict[str, Any], fr: dict[tuple[str, datetime], float], hours: list[datetime], grids: list[str],
            forecast_rows: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    keys = lookup(snap, hours, grids)
    fr_m = np.array([[fr.get((g, h), np.nan) for h in hours] for g in grids], dtype=np.float64)
    values = keys["values"]

    q1 = {}
    for a in AGES:
        diff = values[a] - fr_m
        q1[str(a)] = {
            "pooled": describe(diff.ravel()),
            "per_grid": {grid: describe(diff[i]) for i, grid in enumerate(grids)},
            "missing": missing_counts(fr_m, keys["reasons"][a]),
        }

    settle = keys["settle"]
    defined = settle[~np.isnan(settle)]
    final_known = ~np.isnan(values[168]) & ~np.isnan(fr_m)
    q2 = {
        "defined": int(defined.size),
        "undefined": keys["settle_undefined"],
        "median_age_hours": None if defined.size == 0 else float(np.median(defined)),
        "p75_age_hours": None if defined.size == 0 else float(np.percentile(defined, 75)),
        "p90_age_hours": None if defined.size == 0 else float(np.percentile(defined, 90)),
        "share_settled_by_hours": {str(x): None if defined.size == 0 else float((defined <= x).mean()) for x in (6, 24, 72, 168)},
        "share_final_equals_first_release": None if not final_known.any()
        else float((np.abs(values[168] - fr_m)[final_known] < TOLERANCE).mean()),
    }

    fr_flat = fr_m.ravel()
    edges = np.nanpercentile(fr_flat, [20, 40, 60, 80]) if (~np.isnan(fr_flat)).any() else np.array([])
    q3: dict[str, Any] = {"quintile_edges": [float(x) for x in edges]}
    for a in Q3_AGES:
        diff = (values[a] - fr_m).ravel()
        relative = np.abs(diff) / np.maximum(fr_flat, 1.0)
        strata = {"fr_lt_35": fr_flat < HIGH_PM, "fr_ge_35": fr_flat >= HIGH_PM}
        if edges.size:
            bins = np.digitize(fr_flat, edges)
            strata.update({f"fr_quintile_{q + 1}": (bins == q) & ~np.isnan(fr_flat) for q in range(5)})
        q3[str(a)] = {
            name: {**describe(diff[mask]),
                   "mean_relative_abs": None if not (mask & ~np.isnan(relative)).any()
                   else float(np.nanmean(relative[mask]))}
            for name, mask in strata.items()
        }

    diff_final = values[168] - fr_m
    hour_of_day = np.array([h.hour for h in hours])
    weekday = np.array([h.weekday() for h in hours])
    q4 = {
        "by_utc_hour": {str(x): describe(diff_final[:, hour_of_day == x].ravel()) for x in range(24)},
        "by_weekday_monday_0": {str(x): describe(diff_final[:, weekday == x].ravel()) for x in range(7)},
    }

    q6 = describe((keys["first"] - fr_m).ravel())

    q5 = None if forecast_rows is None else evaluation_impact(forecast_rows, values, fr_m, hours, grids)
    return {"Q1_revision_vs_first_release": q1, "Q2_settling": q2, "Q3_pm_level": q3, "Q4_timing": q4,
            "Q5_evaluation_impact": q5, "Q6_first_history_vs_first_release": q6}


def evaluation_impact(rows: Iterable[dict[str, Any]], values: dict[int, np.ndarray], fr_m: np.ndarray,
                      hours: list[datetime], grids: list[str]) -> dict[str, Any]:
    h_index = {h: i for i, h in enumerate(hours)}
    g_index = {g: i for i, g in enumerate(grids)}
    by_horizon: dict[int, list[tuple[datetime, dict[str, float], float, dict[int, float]]]] = {1: [], 2: [], 3: []}
    dropped = Counter()
    for row in rows:
        preds = {name: row.get(field) for name, field in MODELS.items()}
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in preds.values()):
            continue
        target = datetime.fromisoformat(row["target_timestamp"]).astimezone(timezone.utc)
        g, h = g_index.get(row["grid_point_code"]), h_index.get(target)
        if g is None or h is None or np.isnan(fr_m[g, h]):
            continue  # not a v2 valid key (no first-release outcome)
        revised = {a: values[a][g, h] for a in Q5_AGES}
        if any(np.isnan(v) for v in revised.values()):
            dropped[int(row["horizon_hours"])] += 1
            continue
        by_horizon[int(row["horizon_hours"])].append((target, preds, float(fr_m[g, h]), revised))
    result: dict[str, Any] = {"v2_valid_keys_dropped_for_missing_revised_values": {str(h): dropped[h] for h in (1, 2, 3)}}
    for horizon, items in by_horizon.items():
        entry: dict[str, Any] = {"keys": len(items)}
        for model in MODELS:
            scores: dict[str, Any] = {"mae_vs_first_release": None if not items else
                                      float(np.mean([abs(p[model] - y) for _, p, y, _ in items]))}
            for a in Q5_AGES:
                per_ts: dict[datetime, list[float]] = {}
                for target, p, y, rv in items:
                    per_ts.setdefault(target, []).append(abs(p[model] - rv[a]) - abs(p[model] - y))
                series = np.array([np.mean(v) for _, v in sorted(per_ts.items())])
                ci = moving_block_bootstrap_ci(series, BLOCK_HOURS, seed=SEED_BASE + horizon, samples=SAMPLES)
                scores[f"age_{a}"] = {
                    "mae_vs_revised": None if not items else float(np.mean([abs(p[model] - rv[a]) for _, p, _, rv in items])),
                    "mean_difference_vs_first_release": None if series.size == 0 else float(series.mean()),
                    "difference_ci95_block24h": None if ci is None else list(ci),
                }
            entry[model] = scores
        result[str(horizon)] = entry
    return result


# ---------------------------------------------------------------- CLI with blinding guards

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_registration(plan: Path, amendment: Path) -> None:
    if sha256(plan) != PLAN_SHA256:
        raise RuntimeError("revision-study plan differs from the registered version")
    if sha256(amendment) != AMENDMENT_SHA256:
        raise RuntimeError("plan amendment differs from the registered version")
    if json.loads(amendment.read_text(encoding="utf-8"))["plan_sha256"] != PLAN_SHA256:
        raise RuntimeError("amendment is for a different plan")


def check_unblinding(now: datetime, evaluation_dir: Path, fr_metadata: dict[str, Any]) -> str:
    """Raise unless the v2 evaluation is complete and used this first-release snapshot."""
    if now < EARLIEST_RUN:
        raise RuntimeError(f"revision study is blinded until {EARLIEST_RUN.isoformat()}")
    evaluation = evaluation_dir / "evaluation.json"
    if not evaluation.is_file():
        raise RuntimeError("v2 evaluation.json not found: run the v2 evaluation first")
    checksums = json.loads((evaluation_dir / "checksums.json").read_text(encoding="utf-8"))
    if checksums.get("evaluation.json") != sha256(evaluation):
        raise RuntimeError("v2 evaluation.json checksum mismatch")
    used = json.loads(evaluation.read_text(encoding="utf-8"))["primary_outcome"]["dataset_checksums_sha256"]
    if used != fr_metadata["checksums_sha256"]:
        raise RuntimeError("first-release snapshot differs from the one the v2 evaluation used")
    return sha256(evaluation)


def load_first_release(directory: Path) -> tuple[dict[tuple[str, datetime], float], dict[str, Any]]:
    import pyarrow.parquet as pq

    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    if metadata["dataset_id"] != FR_DATASET_ID:
        raise RuntimeError(f"expected {FR_DATASET_ID}, found {metadata['dataset_id']}")
    for name, digest in metadata["checksums_sha256"].items():
        if sha256(directory / name) != digest:
            raise RuntimeError(f"first-release checksum mismatch: {name}")
    values = {}
    for row in pq.read_table(directory / "air_quality.parquet", columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"]).to_pylist():
        if not row["is_missing"] and row["pm2_5"] is not None and math.isfinite(row["pm2_5"]):
            values[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = float(row["pm2_5"])
    return values, metadata


def load_forecast_rows(forecasts_dir: Path, hours: list[datetime]) -> list[dict[str, Any]]:
    start, end = hours[0] - timedelta(hours=3), hours[-1]
    rows = []
    for path in sorted(forecasts_dir.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        origin = datetime.fromisoformat(record["forecast_origin"]).astimezone(timezone.utc)
        if start <= origin < end:
            rows.extend(record["predictions"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent
    parser.add_argument("--plan", type=Path, default=here / "protocols/owm-revision-study-plan.json")
    parser.add_argument("--amendment", type=Path, default=here / "protocols/owm-revision-study-plan-amendment-1.json")
    parser.add_argument("--grid-path", type=Path, default=here.parents[1] / "config/research-grid.json")
    parser.add_argument("--snapshots-dir", type=Path, default=Path("/revisions"))
    parser.add_argument("--first-release-dir", type=Path, required=True)
    parser.add_argument("--v2-evaluation-dir", type=Path, required=True)
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins-v2"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"result already exists and is one-shot: {args.output_dir}")
    check_registration(args.plan, args.amendment)
    fr, fr_metadata = load_first_release(args.first_release_dir)
    evaluation_sha = check_unblinding(datetime.now(timezone.utc), args.v2_evaluation_dir, fr_metadata)

    grids = sorted(point["id"] for point in json.loads(args.grid_path.read_text(encoding="utf-8"))["points"])
    hours = whole_hours(STUDY_START, STUDY_END)
    snap = load_snapshots(args.snapshots_dir, hours, grids)
    result = analyze(snap, fr, hours, grids, load_forecast_rows(args.forecasts_dir, hours))
    result["provenance"] = {
        "plan_sha256": PLAN_SHA256, "amendment_sha256": AMENDMENT_SHA256,
        "script_sha256": sha256(Path(__file__)), "block_bootstrap_sha256": sha256(here / "block_bootstrap.py"),
        "snapshot_files": snap["files"], "snapshot_inventory_sha256": snap["inventory_sha256"],
        "first_release_checksums_sha256": fr_metadata["checksums_sha256"],
        "v2_evaluation_json_sha256": evaluation_sha, "git_commit": args.git_commit,
        "study_target_hours": [STUDY_START.isoformat(), STUDY_END.isoformat()],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    args.output_dir.mkdir(parents=True)
    output = args.output_dir / "revision-study.json"
    output.write_text(json.dumps(result, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    (args.output_dir / "checksums.json").write_text(json.dumps({output.name: sha256(output)}) + "\n", encoding="utf-8")
    print(json.dumps({"event": "owm_revision_study_completed", "output": str(output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
