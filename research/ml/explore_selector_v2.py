#!/usr/bin/env python3
"""EXPLORATORY (post-hoc) comparison of candidate selectors on the already-scored
safe-selector v1 future window. Not a validation: results here only choose which
candidate to preregister for an untouched hold-out. The candidate family is fixed
in this file before it is run.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

WEEKS = [datetime(2026, 10, 17, tzinfo=timezone.utc) + timedelta(days=7 * i) for i in range(5)]


def candidates() -> dict:
    def inverted(t):
        return lambda p, d, h: d if (h > 1 and p >= t) else p

    def blend(a):
        return lambda p, d, h: p + a * (d - p)

    family = {
        "persistence": lambda p, d, h: p,
        "dynamic": lambda p, d, h: d,
        "v1_hybrid": None,  # taken from the artifact
    }
    family.update({f"inverted_ge{t}": inverted(t) for t in (25, 35, 50)})
    family.update({f"blend_{a}": blend(a) for a in (0.25, 0.5, 0.75)})
    family.update({f"inverted_ge35_blend_{a}_below": (lambda a: lambda p, d, h: d if (h > 1 and p >= 35) else p + a * (d - p))(a) for a in (0.25, 0.5)})
    return family


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins"))
    parser.add_argument("--dataset-dir", type=Path, required=True)
    args = parser.parse_args()

    truth = {}
    for row in pq.read_table(args.dataset_dir / "air_quality.parquet", columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"]).to_pylist():
        if not row["is_missing"]:
            truth[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = row["pm2_5"]

    rows = []
    for path in sorted(args.forecasts_dir.glob("*.json")):
        record = json.loads(path.read_text())
        origin = datetime.fromisoformat(record["forecast_origin"])
        for item in record["predictions"]:
            target = datetime.fromisoformat(item["target_timestamp"])
            y = truth.get((item["grid_point_code"], target))
            if y is None or item["dynamic_prediction"] is None or item["hybrid_prediction"] is None:
                continue
            rows.append((item["horizon_hours"], origin, item["grid_point_code"], item["persistence_prediction"],
                         item["dynamic_prediction"], item["hybrid_prediction"], y,
                         truth.get((item["grid_point_code"], origin))))

    family = candidates()
    report = {}
    for horizon in (1, 2, 3):
        subset = [r for r in rows if r[0] == horizon]
        y = np.array([r[6] for r in subset])
        preds = {}
        for name, rule in family.items():
            preds[name] = np.array([r[5] if rule is None else rule(r[3], r[4], horizon) for r in subset])
        base = np.abs(preds["persistence"] - y)
        week = np.array([sum(r[1] >= w for w in WEEKS[1:4]) for r in subset])  # 0..3, tail folded into week 3
        grid = np.array([r[2] for r in subset])
        high = np.array([r[3] >= 35 for r in subset])
        out = {}
        for name, p in preds.items():
            err = np.abs(p - y)
            out[name] = {
                "mae": round(float(err.mean()), 3),
                "rmse": round(float(np.sqrt(((p - y) ** 2).mean())), 3),
                "r2": round(float(1 - ((p - y) ** 2).sum() / ((y - y.mean()) ** 2).sum()), 4),
                "weeks_beating_persistence": int(sum(err[week == k].mean() < base[week == k].mean() for k in range(4))),
                "grids_beating_persistence": int(sum(err[grid == g].mean() < base[grid == g].mean() for g in sorted(set(grid)))),
                "high_pm_mae": round(float(err[high].mean()), 3),
                "normal_pm_mae": round(float(err[~high].mean()), 3),
            }
        # Diagnostic: live origin input vs history whole-hour value at the same origin.
        pairs = [(r[3], r[7]) for r in subset if r[7] is not None]
        oracle = np.array([r[7] for r in subset if r[7] is not None])
        y_or = np.array([r[6] for r in subset if r[7] is not None])
        out["_diagnostic"] = {
            "n": len(subset),
            "live_vs_history_origin_mae": round(float(np.mean([abs(a - b) for a, b in pairs])), 3),
            "history_origin_persistence_mae": round(float(np.abs(oracle - y_or).mean()), 3),
        }
        report[f"h{horizon}"] = out
    print(json.dumps({"label": "EXPLORATORY post-hoc, not validation", **report}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
