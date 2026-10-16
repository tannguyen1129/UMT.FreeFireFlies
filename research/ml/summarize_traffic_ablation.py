#!/usr/bin/env python3
"""Summarize the paired seven-day traffic pilot."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq


TRAFFIC_FEATURES = {
    "current_speed_kph",
    "free_flow_speed_kph",
    "congestion_ratio",
    "confidence",
    "road_closure",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser.parse_args()


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_artifact(directory: Path) -> None:
    checksums = json.loads((directory / "checksums.json").read_text(encoding="utf-8"))
    for filename, expected in checksums.items():
        if sha256(directory / filename) != expected:
            raise RuntimeError(f"checksum mismatch: {directory.name}/{filename}")


def bootstrap_mean_ci(
    values: np.ndarray, seed: int, samples: int = 10_000
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    draws = rng.choice(values, size=(samples, len(values)), replace=True).mean(axis=1)
    low, high = np.percentile(draws, [2.5, 97.5])
    return float(low), float(high)


def prediction_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["split"],
        row["grid_point_code"],
        row["input_timestamp"],
        row["target_timestamp"],
        row["horizon_hours"],
    )


def summarize_horizon(root: Path, horizon: int) -> dict[str, Any]:
    directories = {
        mode: root / f"traffic-pilot-h{horizon}-{mode}"
        for mode in ("matched-control", "treatment")
    }
    for directory in directories.values():
        verify_artifact(directory)

    rows = {
        mode: [
            row
            for row in pq.read_table(directory / "predictions.parquet").to_pylist()
            if row["split"] == "test"
        ]
        for mode, directory in directories.items()
    }
    paired = {
        mode: {prediction_key(row): row for row in values}
        for mode, values in rows.items()
    }
    if paired["matched-control"].keys() != paired["treatment"].keys():
        raise RuntimeError(f"prediction keys differ at horizon {horizon}")

    metrics = {
        mode: json.loads((directory / "metrics.json").read_text(encoding="utf-8"))[
            "by_split"
        ]["test"]["overall"]
        for mode, directory in directories.items()
    }
    by_timestamp: dict[Any, list[float]] = defaultdict(list)
    by_grid: dict[str, list[float]] = defaultdict(list)
    for key, treatment in paired["treatment"].items():
        control = paired["matched-control"][key]
        delta = treatment["absolute_error"] - control["absolute_error"]
        by_timestamp[treatment["target_timestamp"]].append(delta)
        by_grid[treatment["grid_point_code"]].append(delta)
    timestamp_deltas = np.asarray(
        [np.mean(values) for _, values in sorted(by_timestamp.items())]
    )
    ci = bootstrap_mean_ci(timestamp_deltas, seed=42 + horizon)
    grid_deltas = {grid: float(np.mean(values)) for grid, values in sorted(by_grid.items())}
    treatment_manifest = json.loads(
        (directories["treatment"] / "model-manifest.json").read_text(encoding="utf-8")
    )
    importance = treatment_manifest["feature_importance_gain"]
    traffic_importance = {
        feature: float(importance.get(feature, 0.0)) for feature in sorted(TRAFFIC_FEATURES)
    }
    deltas = {
        metric: metrics["treatment"][metric] - metrics["matched-control"][metric]
        for metric in ("mae", "rmse", "r2")
    }
    criteria = {
        "mae_better": deltas["mae"] < 0,
        "rmse_better": deltas["rmse"] < 0,
        "r2_better": deltas["r2"] > 0,
        "mae_block_bootstrap_ci_below_zero": ci[1] < 0,
        "grid_majority_better": sum(value < 0 for value in grid_deltas.values())
        > len(grid_deltas) / 2,
    }
    return {
        "horizon_hours": horizon,
        "paired_test_keys": len(paired["treatment"]),
        "control": metrics["matched-control"],
        "treatment": metrics["treatment"],
        "treatment_minus_control": deltas,
        "mae_delta_hour_block_bootstrap_95_ci": list(ci),
        "grid_mae_wins": sum(value < 0 for value in grid_deltas.values()),
        "grid_count": len(grid_deltas),
        "grid_mae_deltas": grid_deltas,
        "traffic_feature_importance_gain": traffic_importance,
        "positive_evidence_criteria": criteria,
        "positive_evidence": all(criteria.values()),
    }


def main() -> int:
    args = parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"summary already exists and is immutable: {args.output_dir}")
    horizons = [summarize_horizon(args.experiments_root, horizon) for horizon in (1, 2, 3)]
    summary = {
        "evaluation_id": "traffic-preflight-matched-ablation-v1",
        "dataset_id": "green-aqi-v3-traffic-v1",
        "status": "pilot",
        "comparison": "XGBoost AQ+weather control versus matched control plus traffic",
        "bootstrap": "95% percentile CI over hourly target-time blocks, 10000 draws",
        "horizons": horizons,
        "overall_positive_evidence": all(item["positive_evidence"] for item in horizons),
    }
    args.output_dir.mkdir(parents=True)
    canonical_json(args.output_dir / "traffic-ablation-summary.json", summary)
    canonical_json(
        args.output_dir / "checksums.json",
        {"traffic-ablation-summary.json": sha256(args.output_dir / "traffic-ablation-summary.json")},
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
