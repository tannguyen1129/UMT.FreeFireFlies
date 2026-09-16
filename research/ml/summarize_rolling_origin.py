#!/usr/bin/env python3
"""Summarize rolling-origin experiments on their common test prediction keys."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


MODELS = ("persistence", "xgboost", "lstm", "static-stgnn", "residual-dynamic-stgnn")
FOLDS = ("f1", "f2", "f3", "f4")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    actual = [row["y_true"] for row in rows]
    predicted = [row["y_pred"] for row in rows]
    errors = [truth - estimate for truth, estimate in zip(actual, predicted, strict=True)]
    mean = sum(actual) / len(actual)
    denominator = sum((value - mean) ** 2 for value in actual)
    return {
        "sample_count": len(rows),
        "mae": sum(abs(error) for error in errors) / len(errors),
        "rmse": math.sqrt(sum(error * error for error in errors) / len(errors)),
        "r2": 1 - sum(error * error for error in errors) / denominator if denominator else 0.0,
    }


def load_experiment(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    checksums = json.loads((path / "checksums.json").read_text())
    for name, expected in checksums.items():
        if sha256(path / name) != expected:
            raise RuntimeError(f"checksum mismatch: {path.name}/{name}")
    rows = pq.read_table(path / "predictions.parquet").to_pylist()
    return {
        (row["grid_point_code"], row["target_timestamp"].isoformat()): row
        for row in rows
        if row["split"] == "test"
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    loaded: dict[str, dict[str, dict[tuple[str, str], dict[str, Any]]]] = {}
    fold_metrics: dict[str, Any] = {}
    pooled: dict[str, list[dict[str, Any]]] = {model: [] for model in MODELS}
    for fold in FOLDS:
        loaded[fold] = {
            model: load_experiment(args.experiments_root / f"m5.2-rolling-{fold}-{model}")
            for model in MODELS
        }
        common = set.intersection(*(set(rows) for rows in loaded[fold].values()))
        if not common:
            raise RuntimeError(f"no common test predictions in {fold}")
        fold_metrics[fold] = {"common_sample_count": len(common), "models": {}}
        for model in MODELS:
            rows = [loaded[fold][model][key] for key in sorted(common)]
            fold_metrics[fold]["models"][model] = metrics(rows)
            pooled[model].extend({**row, "fold": fold} for row in rows)
        for key in common:
            truths = {round(loaded[fold][model][key]["y_true"], 10) for model in MODELS}
            if len(truths) != 1:
                raise RuntimeError(f"target mismatch in {fold}: {key}")

    pooled_metrics = {model: metrics(rows) for model, rows in pooled.items()}
    candidates = [model for model in MODELS if model != "persistence"]
    best = min(candidates, key=lambda model: pooled_metrics[model]["mae"])
    persistence = pooled_metrics["persistence"]
    best_metrics = pooled_metrics[best]
    fold_wins = sum(
        fold_metrics[fold]["models"][best]["mae"]
        < fold_metrics[fold]["models"]["persistence"]["mae"]
        for fold in FOLDS
    )
    grids = sorted({row["grid_point_code"] for row in pooled["persistence"]})
    grid_details: dict[str, Any] = {}
    grid_wins = 0
    for grid in grids:
        base = metrics([row for row in pooled["persistence"] if row["grid_point_code"] == grid])
        candidate = metrics([row for row in pooled[best] if row["grid_point_code"] == grid])
        won = candidate["mae"] < base["mae"]
        grid_wins += int(won)
        grid_details[grid] = {"persistence": base, best: candidate, "mae_win": won}
    gates = {
        "pooled_mae_better": best_metrics["mae"] < persistence["mae"],
        "pooled_rmse_better": best_metrics["rmse"] < persistence["rmse"],
        "pooled_r2_better": best_metrics["r2"] > persistence["r2"],
        "mae_fold_wins_at_least_3_of_4": fold_wins >= 3,
        "mae_grid_wins_majority": grid_wins > len(grids) / 2,
    }
    report = {
        "evaluation_id": "m5.2-rolling-origin-green-aqi-v2-h1",
        "dataset_id": "green-aqi-v2",
        "forecast_horizon_hours": 1,
        "comparison_policy": "intersection of test prediction keys across all models within each fold",
        "folds": fold_metrics,
        "pooled_common_test": pooled_metrics,
        "ranking_by_pooled_mae": sorted(MODELS, key=lambda model: pooled_metrics[model]["mae"]),
        "promotion_candidate": best,
        "promotion_gate": {
            "criteria": gates,
            "passed": all(gates.values()),
            "fold_mae_wins_vs_persistence": fold_wins,
            "grid_mae_wins_vs_persistence": grid_wins,
            "grid_count": len(grids),
        },
        "grid_comparison": grid_details,
    }
    args.output_dir.mkdir(parents=True, exist_ok=False)
    summary = args.output_dir / "rolling-origin-summary.json"
    summary.write_text(json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n")
    (args.output_dir / "checksums.json").write_text(
        json.dumps({summary.name: sha256(summary)}, sort_keys=True, separators=(",", ":")) + "\n"
    )
    print(json.dumps({
        "event": "rolling_origin_summary_completed",
        "ranking": report["ranking_by_pooled_mae"],
        "pooled": pooled_metrics,
        "promotion_candidate": best,
        "promotion_gate": report["promotion_gate"],
    }, indent=2))


if __name__ == "__main__":
    main()
