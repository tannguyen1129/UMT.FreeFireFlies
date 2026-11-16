#!/usr/bin/env python3
"""One-shot temporal hold-out evaluation of safe-selector v2 (protocols/safe-selector-v2-holdout.json).

Runs the frozen residual dynamic ST-GNN models through the live runner's own input and
inference code on history snapshots, applies v2, and scores the pre-registered gates.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from evaluate_safe_selector import evaluate_horizon, gates, load_json, metrics, sha256, canonical_json, utc
from prospective_forecast import build_inputs, infer_dynamic, verify_model_artifacts, WEATHER_FIELDS
from safe_selector import select_forecast

import numpy as np

PROTOCOL_SHA256 = "3d5b0483db7ef5d62b3a245c69861a5f36608e6ca35a9063c29cc3c13afa592d"
HIGH_ORIGIN_PM25 = 35.0
MIN_MONTH_WINS = 7
MIN_GRID_WINS = 13


def v2_select(horizon: int, persistence: float, dynamic: float) -> tuple[float, str]:
    if horizon == 1:
        return persistence, "persistence_h1"
    if persistence >= HIGH_ORIGIN_PM25:
        return dynamic, "dynamic_high_origin_pm25"
    return persistence, "persistence_below_threshold"


def load_snapshot(dataset_dir: Path, dataset_id: str) -> tuple[dict, dict, dict, dict]:
    metadata = load_json(dataset_dir / "metadata.json")
    if metadata["dataset_id"] != dataset_id:
        raise RuntimeError(f"expected {dataset_id}, found {metadata['dataset_id']}")
    for filename, digest in metadata["checksums_sha256"].items():
        if sha256(dataset_dir / filename) != digest:
            raise RuntimeError(f"dataset checksum mismatch: {dataset_id}/{filename}")
    aq: dict[tuple[str, datetime], float] = {}
    for row in pq.read_table(dataset_dir / "air_quality.parquet", columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"]).to_pylist():
        if not row["is_missing"] and row["pm2_5"] is not None:
            aq[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = float(row["pm2_5"])
    weather: dict[tuple[str, datetime], dict[str, float]] = {}
    for row in pq.read_table(dataset_dir / "weather.parquet").to_pylist():
        if not row["is_missing"] and all(row[name] is not None for name in WEATHER_FIELDS):
            weather[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = {name: float(row[name]) for name in WEATHER_FIELDS}
    return aq, weather, load_json(dataset_dir / "grid.json"), metadata


def predict_origin(origin: datetime, aq: dict, weather: dict, grid: dict, model_root: Path, model_manifest: dict) -> dict | None:
    """Same code path as the live runner; returns None when any input slot is missing."""
    nodes = sorted(point["id"] for point in grid["points"])
    slots = [origin - timedelta(hours=offset) for offset in reversed(range(24))]
    aq_rows = {n: [{"observed_at": s, "pm2_5": aq[(n, s)]} for s in slots if (n, s) in aq] for n in nodes}
    weather_rows = {n: {s: weather[(n, s)] for s in slots if (n, s) in weather} for n in nodes}
    try:
        ordered, features, provenance = build_inputs(origin, grid, aq_rows, weather_rows)
    except RuntimeError:
        return None
    leak = sum(
        utc(item["slot"]) > origin or utc(item["aq_source_observed_at"]) > origin for item in provenance
    )
    dynamic = {
        h: infer_dynamic(model_root / model_manifest["models"][str(h)]["experiment_id"], ordered, grid, features)
        for h in (1, 2, 3)
    }
    return {"nodes": ordered, "persistence": [float(row[0]) for row in features[-1]], "dynamic": dynamic, "leaks": leak}


def month_blocks(periods: list[dict]) -> list[list[str]]:
    blocks = []
    for period in periods:
        start, end = utc(period["origin_start_inclusive"]), utc(period["origin_end_exclusive"])
        cursor = start
        while cursor < end:
            following = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            blocks.append([cursor.isoformat(), min(following, end).isoformat()])
            cursor = following
    return blocks


def evaluate(protocol_path: Path, datasets_root: Path, model_root: Path, selector_dir: Path, protocol_sha256: str = PROTOCOL_SHA256) -> dict[str, Any]:
    if sha256(protocol_path) != protocol_sha256:
        raise RuntimeError("v2 protocol checksum differs from the registered value")
    protocol = load_json(protocol_path)
    manifest_path = selector_dir / "model-manifest.json"
    if sha256(manifest_path) != protocol["models"]["model_manifest_sha256"]:
        raise RuntimeError("model manifest checksum mismatch")
    model_manifest = load_json(manifest_path)
    verify_model_artifacts(model_root, model_manifest)
    v1_thresholds = {int(h): v["correction_q95"] for h, v in load_json(selector_dir / "selector-manifest.json")["thresholds"].items()}

    rows: list[dict[str, Any]] = []
    v1_rows: list[dict[str, Any]] = []
    coverage: dict[str, Any] = {}
    leaks = 0
    for period in protocol["holdout"]["periods"]:
        aq, weather, grid, metadata = load_snapshot(datasets_root / period["dataset_id"], period["dataset_id"])
        start, end = utc(period["origin_start_inclusive"]), utc(period["origin_end_exclusive"])
        if utc(metadata["start_time"]) > start - timedelta(hours=23) or utc(metadata["end_time"]) < end + timedelta(hours=2):
            raise RuntimeError(f"{period['dataset_id']} does not cover inputs and targets")
        expected = skipped = 0
        origin = start
        while origin < end:
            expected += 1
            result = predict_origin(origin, aq, weather, grid, model_root, model_manifest)
            if result is None:
                skipped += 1
            else:
                leaks += result["leaks"]
                for h in (1, 2, 3):
                    target = origin + timedelta(hours=h)
                    for index, node in enumerate(result["nodes"]):
                        y = aq.get((node, target))
                        if y is None:
                            continue
                        p, d = result["persistence"][index], result["dynamic"][h][index]
                        hybrid, reason = v2_select(h, p, d)
                        base = {"_origin": origin, "grid_point_code": node, "horizon_hours": h,
                                "target_timestamp": target.isoformat(), "persistence_prediction": p,
                                "dynamic_prediction": d, "y_true": y}
                        rows.append({**base, "hybrid_prediction": hybrid, "primary_reason": reason})
                        v1 = select_forecast(horizon_hours=h, origin_timestamp=origin, origin_observed_at=origin,
                                             origin_pm25=p, persistence_prediction=p, dynamic_prediction=d,
                                             dynamic_available=True, selector_manifest_valid=True,
                                             correction_q95=v1_thresholds.get(h), provenance={})
                        v1_rows.append({**base, "v1": v1["prediction"]})
            origin += timedelta(hours=1)
        coverage[period["dataset_id"]] = {
            "expected_origins": expected, "skipped_origins_missing_input": skipped,
            "dataset_checksums_sha256": metadata["checksums_sha256"],
            "missing_data_statistics": metadata["missing_data_statistics"],
        }

    blocks = month_blocks(protocol["holdout"]["periods"])
    grids = sorted({row["grid_point_code"] for row in rows})
    horizons = {h: evaluate_horizon(h, [r for r in rows if r["horizon_hours"] == h], {"weekly_blocks": blocks}, grids) for h in (1, 2, 3)}
    for h, value in horizons.items():
        subset = [r for r in v1_rows if r["horizon_hours"] == h and r["v1"] is not None]
        value["secondary_v1_replay"] = metrics(np.array([r["y_true"] for r in subset]), np.array([r["v1"] for r in subset]))
    h1 = [r for r in rows if r["horizon_hours"] == 1]
    result_gates = gates(horizons, bool(h1) and all(r["hybrid_prediction"] == r["persistence_prediction"] for r in h1),
                         {"integrity_problems": {"feature_after_origin": leaks} if leaks else {}, "selector_replay_mismatches": 0})
    # Gates adapted in the v2 protocol (months instead of weeks; high-PM clause redefined).
    del result_gates["h2_h3_weekly_and_grid_majority"]
    result_gates["h2_h3_block_and_grid_majority"] = {"passed": all(
        horizons[h]["weekly_hybrid_mae_wins_vs_persistence"] >= MIN_MONTH_WINS
        and horizons[h]["grid_hybrid_mae_wins_vs_persistence"] >= MIN_GRID_WINS for h in (2, 3))}
    result_gates["high_origin_pm25_safety"] = {"passed": all(
        horizons[h]["high_origin_pm25_slice"]["hybrid"]["n"] > 0
        and horizons[h]["high_origin_pm25_slice"]["hybrid"]["mae"] <= horizons[h]["high_origin_pm25_slice"]["persistence"]["mae"]
        for h in (2, 3))}
    return {
        "evaluation_id": "safe-selector-v2-temporal-holdout",
        "protocol_sha256": protocol_sha256,
        "coverage": coverage,
        "month_blocks": blocks,
        "prediction_rows": len(rows),
        "reason_counts": {f"h{h}:{reason}": n for (h, reason), n in sorted(Counter((r["horizon_hours"], r["primary_reason"]) for r in rows).items())},
        "horizons": {str(h): v for h, v in horizons.items()},
        "gates": result_gates,
        "supported": all(g["passed"] for g in result_gates.values()),
        "failure_policy": protocol["failure_policy"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=Path("/app/protocols/safe-selector-v2-holdout.json"))
    parser.add_argument("--datasets-root", type=Path, default=Path("/datasets"))
    parser.add_argument("--model-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--selector-dir", type=Path, default=Path("/experiments/safe-selector-v1"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"result already exists and is one-shot: {args.output_dir}")
    result = evaluate(args.protocol, args.datasets_root, args.model_root, args.selector_dir)
    result["git_commit"] = args.git_commit
    result["evaluator_sha256"] = sha256(Path(__file__))
    result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    args.output_dir.mkdir(parents=True)
    canonical_json(args.output_dir / "evaluation.json", result)
    canonical_json(args.output_dir / "checksums.json", {"evaluation.json": sha256(args.output_dir / "evaluation.json")})
    print(json.dumps({"supported": result["supported"], "gates": result["gates"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
