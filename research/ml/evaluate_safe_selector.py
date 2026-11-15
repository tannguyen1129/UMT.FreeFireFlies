#!/usr/bin/env python3
"""One-shot prospective evaluation of safe-selector v1 (docs/SPEC_SAFE_HYBRID_FORECAST.md).

Joins the immutable blinded forecast artifacts with outcomes from the post-cutoff
`green-aqi-v4-future` snapshot and scores the seven pre-registered success gates.
Refuses to run before `evaluation_opens` and refuses to overwrite an existing result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from prospective_forecast import validate_blinded_record, verify_model_artifacts
from safe_selector import select_forecast
from summarize_traffic_ablation import bootstrap_mean_ci


# Recorded in docs/SAFE_SELECTOR_FREEZE.md before the future window opened.
FROZEN_PROTOCOL_SHA256 = "79f89529c724d5e11a9724417f6cb7317f3067f2f3e63b6c4a1fb8f80689b7a7"
COMPARATORS = ("persistence", "dynamic", "hybrid")
PREDICTION_FIELD = {
    "persistence": "persistence_prediction",
    "dynamic": "dynamic_prediction",
    "hybrid": "hybrid_prediction",
}
HIGH_ORIGIN_PM25 = 35.0
BOOTSTRAP_SEED = 42  # seed = 42 + horizon, same convention as summarize_traffic_ablation
MIN_WEEKLY_WINS = 3
MIN_GRID_WINS = 13
HIGH_SLICE_MARGIN = 1.05
DYNAMIC_RETENTION_MARGIN = 1.01


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=Path("/app/protocols/safe-selector-v1.json"))
    parser.add_argument("--selector-dir", type=Path, required=True)
    parser.add_argument("--selector-source", type=Path, default=Path("/app/safe_selector.py"))
    parser.add_argument("--model-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins"))
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n",
        encoding="utf-8",
    )


def utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


# ---------------------------------------------------------------- integrity

def verify_frozen_inputs(
    protocol_path: Path, selector_dir: Path, selector_source: Path, model_root: Path, protocol_sha256: str
) -> dict[str, Any]:
    """Every check raises; reaching the end means gate 7's checksum half passed."""
    if sha256(protocol_path) != protocol_sha256:
        raise RuntimeError("protocol checksum differs from the freeze record")
    protocol = load_json(protocol_path)
    expected = protocol["selector_manifest"]
    selector_manifest_path = selector_dir / "selector-manifest.json"
    model_manifest_path = selector_dir / "model-manifest.json"
    if sha256(selector_manifest_path) != expected["sha256"]:
        raise RuntimeError("selector manifest checksum mismatch")
    for filename, digest in load_json(selector_dir / "checksums.json").items():
        if sha256(selector_dir / filename) != digest:
            raise RuntimeError(f"selector checksum mismatch: {filename}")
    if sha256(selector_source) != expected["selector_source_sha256"]:
        raise RuntimeError("selector source checksum mismatch")
    model_manifest_sha = sha256(model_manifest_path)
    if model_manifest_sha != protocol["prospective_inference"]["model_manifest_sha256"]:
        raise RuntimeError("model manifest checksum mismatch")
    model_manifest = load_json(model_manifest_path)
    if model_manifest["selector_manifest_sha256"] != expected["sha256"]:
        raise RuntimeError("model manifest names a different selector manifest")
    verify_model_artifacts(model_root, model_manifest)
    selector_manifest = load_json(selector_manifest_path)
    thresholds = {int(h): v["correction_q95"] for h, v in selector_manifest["thresholds"].items()}
    if thresholds != {int(h): v for h, v in expected["thresholds"].items()}:
        raise RuntimeError("selector thresholds differ from the protocol")
    return {
        "protocol": protocol,
        "thresholds": thresholds,
        "checksums_sha256": {
            "protocol": protocol_sha256,
            "selector_manifest": expected["sha256"],
            "model_manifest": model_manifest_sha,
            "selector_source": expected["selector_source_sha256"],
        },
    }


def load_outcomes(dataset_dir: Path, first_target: datetime, last_target: datetime) -> tuple[dict[tuple[str, datetime], float], dict[str, Any]]:
    metadata = load_json(dataset_dir / "metadata.json")
    if metadata["dataset_id"] != "green-aqi-v4-future":
        raise RuntimeError(f"unexpected outcome dataset: {metadata['dataset_id']}")
    for filename, digest in metadata["checksums_sha256"].items():
        if sha256(dataset_dir / filename) != digest:
            raise RuntimeError(f"dataset checksum mismatch: {filename}")
    if utc(metadata["start_time"]) > first_target or utc(metadata["end_time"]) <= last_target:
        raise RuntimeError("outcome dataset does not cover every target timestamp")
    outcomes: dict[tuple[str, datetime], float] = {}
    for row in pq.read_table(
        dataset_dir / "air_quality.parquet",
        columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"],
    ).to_pylist():
        if not row["is_missing"] and finite(row["pm2_5"]):
            outcomes[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = float(row["pm2_5"])
    return outcomes, metadata


def load_forecasts(forecasts_dir: Path, window: dict[str, Any], frozen: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    start, end = utc(window["origin_start_inclusive"]), utc(window["origin_end_exclusive"])
    expected_origins = []
    origin = start
    while origin < end:
        expected_origins.append(origin)
        origin += timedelta(hours=1)
    sums = frozen["checksums_sha256"]
    inventory: list[str] = []
    rows: list[dict[str, Any]] = []
    problems: Counter[str] = Counter()
    run_status: Counter[str] = Counter()
    missing_origins: list[str] = []
    for origin in expected_origins:
        path = forecasts_dir / f"{origin.strftime('%Y%m%dT%H0000Z')}.json"
        if not path.exists():
            missing_origins.append(origin.isoformat())
            continue
        inventory.append(f"{path.name} {sha256(path)}")
        record = load_json(path)
        status = record.get("run_status", "ok")
        run_status[status] += 1
        try:
            validate_blinded_record(record)
        except ValueError:
            problems["outcome_field_in_artifact"] += 1
        if utc(record["forecast_origin"]) != origin or record.get("blinded") is not True:
            problems["origin_or_blinding_mismatch"] += 1
        if record.get("selector_manifest_sha256", sums["selector_manifest"]) != sums["selector_manifest"]:
            problems["selector_manifest_mismatch"] += 1
        if status == "ok" and record.get("model_manifest_sha256") != sums["model_manifest"]:
            problems["model_manifest_mismatch"] += 1
        for item in record["input_provenance"]:
            for field in ("slot", "aq_source_observed_at", "weather_source_observed_at"):
                if field in item and utc(item[field]) > origin:
                    problems["feature_after_origin"] += 1
        for prediction in record["predictions"]:
            rows.append({**prediction, "_origin": origin, "_status": status})
    unexpected = sorted(
        p.name for p in forecasts_dir.glob("*.json")
        if p.name not in {line.split(" ")[0] for line in inventory}
    )
    if unexpected:
        problems["artifact_outside_window"] += len(unexpected)
    inventory_digest = hashlib.sha256("\n".join(inventory).encode()).hexdigest()
    return rows, {
        "expected_origins": len(expected_origins),
        "present_origins": len(inventory),
        "missing_origins": missing_origins,
        "run_status_counts": dict(run_status),
        "unexpected_artifacts": unexpected,
        "integrity_problems": dict(problems),
        "forecast_inventory_sha256": inventory_digest,
    }


def replay_selector(row: dict[str, Any], thresholds: dict[int, float]) -> bool:
    """Recompute the frozen decision from the artifact's own inputs."""
    horizon = row["horizon_hours"]
    origin = row["_origin"]
    persistence = row["persistence_prediction"]
    degraded = row["_status"] == "degraded"
    decision = select_forecast(
        horizon_hours=horizon,
        origin_timestamp=origin,
        origin_observed_at=origin if persistence is not None else None,
        origin_pm25=persistence,
        persistence_prediction=persistence,
        dynamic_prediction=row["dynamic_prediction"],
        dynamic_available=not degraded,
        selector_manifest_valid=True,
        correction_q95=0.0 if degraded else thresholds.get(horizon),
        provenance={},
    )
    return (
        decision["prediction"] == row["hybrid_prediction"]
        and decision["primary_reason"] == row["primary_reason"]
        and decision["selected_model"] == row["selected_model"]
    )


# ---------------------------------------------------------------- metrics

def metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float | int | None]:
    if len(y_true) == 0:
        return {"n": 0, "mae": None, "rmse": None, "r2": None}
    error = y_pred - y_true
    total = float(np.sum((y_true - y_true.mean()) ** 2))
    return {
        "n": int(len(y_true)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(math.sqrt(np.mean(error ** 2))),
        "r2": None if total == 0 else float(1 - np.sum(error ** 2) / total),
    }


def scored(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    y = np.asarray([row["y_true"] for row in rows], dtype=np.float64)
    return {
        name: metrics(y, np.asarray([row[PREDICTION_FIELD[name]] for row in rows], dtype=np.float64))
        for name in COMPARATORS
    }


def mae_win(result: dict[str, dict[str, Any]], better: str, worse: str) -> bool:
    a, b = result[better]["mae"], result[worse]["mae"]
    return a is not None and b is not None and a < b


def evaluate_horizon(horizon: int, rows: list[dict[str, Any]], protocol: dict[str, Any], grids: list[str]) -> dict[str, Any]:
    pooled = scored(rows)
    weekly = []
    for start, end in protocol["weekly_blocks"]:
        block = [row for row in rows if utc(start) <= row["_origin"] < utc(end)]
        weekly.append({"start": start, "end_exclusive": end, "metrics": scored(block)})
    by_grid = {grid: scored([row for row in rows if row["grid_point_code"] == grid]) for grid in grids}
    high = scored([row for row in rows if row["persistence_prediction"] >= HIGH_ORIGIN_PM25])
    by_reason = {
        reason: scored([row for row in rows if row["primary_reason"] == reason])
        for reason in sorted({row["primary_reason"] for row in rows})
    }
    deltas: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        deltas[row["target_timestamp"]].append(
            abs(row["hybrid_prediction"] - row["y_true"]) - abs(row["persistence_prediction"] - row["y_true"])
        )
    timestamp_deltas = np.asarray([np.mean(values) for _, values in sorted(deltas.items())])
    ci = bootstrap_mean_ci(timestamp_deltas, seed=BOOTSTRAP_SEED + horizon) if len(timestamp_deltas) else None
    return {
        "horizon_hours": horizon,
        "valid_keys": len(rows),
        "pooled": pooled,
        "hybrid_minus_persistence_mae_timestamp_bootstrap_95_ci": None if ci is None else list(ci),
        "bootstrap_target_timestamps": int(len(timestamp_deltas)),
        "weekly_blocks": weekly,
        "weekly_hybrid_mae_wins_vs_persistence": sum(mae_win(b["metrics"], "hybrid", "persistence") for b in weekly),
        "by_grid": by_grid,
        "grid_hybrid_mae_wins_vs_persistence": sum(mae_win(m, "hybrid", "persistence") for m in by_grid.values()),
        "high_origin_pm25_slice": high,
        "by_primary_reason": by_reason,
    }


def gates(h: dict[int, dict[str, Any]], h1_byte_equal: bool, integrity: dict[str, Any]) -> dict[str, dict[str, Any]]:
    def pooled(horizon: int, name: str, metric: str) -> float | None:
        return h[horizon]["pooled"][name][metric]

    def lt(a: float | None, b: float | None) -> bool:
        return a is not None and b is not None and a < b

    def le(a: float | None, b: float | None) -> bool:
        return a is not None and b is not None and a <= b

    late = (2, 3)
    result = {
        "h2_h3_pooled_better_than_persistence": all(
            lt(pooled(x, "hybrid", "mae"), pooled(x, "persistence", "mae"))
            and lt(pooled(x, "hybrid", "rmse"), pooled(x, "persistence", "rmse"))
            and lt(pooled(x, "persistence", "r2"), pooled(x, "hybrid", "r2"))
            for x in late
        ),
        "h2_h3_mae_bootstrap_ci_below_zero": all(
            h[x]["hybrid_minus_persistence_mae_timestamp_bootstrap_95_ci"] is not None
            and h[x]["hybrid_minus_persistence_mae_timestamp_bootstrap_95_ci"][1] < 0
            for x in late
        ),
        "h2_h3_weekly_and_grid_majority": all(
            h[x]["weekly_hybrid_mae_wins_vs_persistence"] >= MIN_WEEKLY_WINS
            and h[x]["grid_hybrid_mae_wins_vs_persistence"] >= MIN_GRID_WINS
            for x in late
        ),
        # An empty high-PM2.5 slice cannot demonstrate safety, so it fails (strict all-gates rule).
        "high_origin_pm25_safety": all(
            le(
                h[x]["high_origin_pm25_slice"]["hybrid"]["mae"],
                None if h[x]["high_origin_pm25_slice"]["persistence"]["mae"] is None
                else h[x]["high_origin_pm25_slice"]["persistence"]["mae"] * HIGH_SLICE_MARGIN,
            )
            and lt(h[x]["high_origin_pm25_slice"]["hybrid"]["mae"], h[x]["high_origin_pm25_slice"]["dynamic"]["mae"])
            for x in late
        ),
        "raw_dynamic_benefit_retention": all(
            le(
                pooled(x, "hybrid", "mae"),
                None if pooled(x, "dynamic", "mae") is None else pooled(x, "dynamic", "mae") * DYNAMIC_RETENTION_MARGIN,
            )
            for x in late
        ),
        "h1_byte_equal_persistence": h1_byte_equal,
        "artifact_integrity_and_no_leakage": not integrity["integrity_problems"]
        and integrity["selector_replay_mismatches"] == 0,
    }
    return {name: {"passed": bool(passed)} for name, passed in result.items()}


def evaluate(
    *,
    protocol_path: Path,
    selector_dir: Path,
    selector_source: Path,
    model_root: Path,
    forecasts_dir: Path,
    dataset_dir: Path,
    now: datetime,
    protocol_sha256: str = FROZEN_PROTOCOL_SHA256,
) -> dict[str, Any]:
    frozen = verify_frozen_inputs(protocol_path, selector_dir, selector_source, model_root, protocol_sha256)
    protocol = frozen["protocol"]
    window = protocol["future_window"]
    if now < utc(window["evaluation_opens"]):
        raise RuntimeError(f"evaluation is embargoed until {window['evaluation_opens']}")
    rows, integrity = load_forecasts(forecasts_dir, window, frozen)
    first_target = utc(window["origin_start_inclusive"]) + timedelta(hours=1)
    last_target = utc(window["origin_end_exclusive"]) - timedelta(hours=1) + timedelta(hours=3)
    outcomes, dataset_metadata = load_outcomes(dataset_dir, first_target, last_target)

    integrity["selector_replay_mismatches"] = sum(
        not replay_selector(row, frozen["thresholds"]) for row in rows
    )
    h1_rows = [row for row in rows if row["horizon_hours"] == 1]
    h1_byte_equal = bool(h1_rows) and all(
        json.dumps(row["hybrid_prediction"]) == json.dumps(row["persistence_prediction"]) for row in h1_rows
    )
    reason_counts = {
        str(h): dict(Counter(row["primary_reason"] for row in rows if row["horizon_hours"] == h))
        for h in protocol["scope"]["horizons_hours"]
    }

    # Exact intersection: every comparator has a finite prediction and the outcome is observed.
    for row in rows:
        row["y_true"] = outcomes.get((row["grid_point_code"], utc(row["target_timestamp"])))
    valid = [
        row for row in rows
        if row["y_true"] is not None and all(finite(row[PREDICTION_FIELD[name]]) for name in COMPARATORS)
    ]
    grids = sorted({row["grid_point_code"] for row in rows})
    horizons = {
        h: evaluate_horizon(h, [row for row in valid if row["horizon_hours"] == h], protocol, grids)
        for h in protocol["scope"]["horizons_hours"]
    }
    gate_results = gates(horizons, h1_byte_equal, integrity)
    return {
        "evaluation_id": "safe-selector-v1-future-evaluation",
        "protocol_id": protocol["protocol_id"],
        "evaluated_at": now.isoformat(),
        "future_window": window,
        "inputs": {
            **frozen["checksums_sha256"],
            "dataset_id": dataset_metadata["dataset_id"],
            "dataset_checksums_sha256": dataset_metadata["checksums_sha256"],
            "dataset_missing_data_statistics": dataset_metadata["missing_data_statistics"],
        },
        "integrity": integrity,
        "prediction_rows": len(rows),
        "outcome_rows_observed": len(outcomes),
        "valid_key_policy": "exact intersection: persistence, dynamic and hybrid finite and outcome observed",
        "bootstrap": "95% percentile CI of mean per-target-timestamp MAE delta, 10000 draws, seed 42+horizon",
        "primary_reason_counts_all_predictions": reason_counts,
        "horizons": {str(h): value for h, value in horizons.items()},
        "gates": gate_results,
        "supported": all(gate["passed"] for gate in gate_results.values()),
        "failure_policy": protocol["failure_policy"],
    }


def main() -> int:
    args = parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"evaluation result already exists and is one-shot: {args.output_dir}")
    if not args.git_commit or args.git_commit == "unknown":
        raise RuntimeError("--git-commit must identify the evaluator revision")
    result = evaluate(
        protocol_path=args.protocol,
        selector_dir=args.selector_dir,
        selector_source=args.selector_source,
        model_root=args.model_root,
        forecasts_dir=args.forecasts_dir,
        dataset_dir=args.dataset_dir,
        now=datetime.now(timezone.utc),
    )
    result["git_commit"] = args.git_commit
    result["evaluator_sha256"] = sha256(Path(__file__))
    args.output_dir.mkdir(parents=True)
    canonical_json(args.output_dir / "evaluation.json", result)
    canonical_json(
        args.output_dir / "checksums.json",
        {"evaluation.json": sha256(args.output_dir / "evaluation.json")},
    )
    print(json.dumps({"supported": result["supported"], "gates": result["gates"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
