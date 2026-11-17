#!/usr/bin/env python3
"""Summarize rolling-origin experiments on their common test prediction keys.

The promotion candidate is the model with the lowest pooled MAE on the same test
predictions its gates are scored on, so its gate results are optimistic for it
(selection on test). gates_by_model therefore reports the same gates for every
non-persistence model; cite those when comparing models.
"""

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


def parse_names(value: str, label: str) -> tuple[str, ...]:
    names = tuple(item.strip() for item in value.split(",") if item.strip())
    if not names:
        raise ValueError(f"{label} must contain at least one name")
    return names


def fold_gate_name(folds: tuple[str, ...], required_wins: int) -> str:
    if folds == FOLDS and required_wins == 3:
        return "mae_fold_wins_at_least_3_of_4"
    return "mae_fold_wins_required"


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


def load_experiment(path: Path, horizon_hours: int) -> dict[tuple[str, str], dict[str, Any]]:
    """Test predictions keyed by (grid, target time); every row must be for horizon_hours.

    The key has no horizon, so mixing experiments of different horizons would join
    different forecasts on the same target time; refuse instead.
    """
    checksums = json.loads((path / "checksums.json").read_text())
    for name, expected in checksums.items():
        if sha256(path / name) != expected:
            raise RuntimeError(f"checksum mismatch: {path.name}/{name}")
    rows = [row for row in pq.read_table(path / "predictions.parquet").to_pylist() if row["split"] == "test"]
    horizons = {row.get("horizon_hours") for row in rows}
    if horizons != {horizon_hours}:
        raise RuntimeError(f"{path.name}: test horizons {sorted(map(str, horizons))}, expected {horizon_hours}")
    return {(row["grid_point_code"], row["target_timestamp"].isoformat()): row for row in rows}


def promotion_gates(
    candidate: str,
    pooled_metrics: dict[str, Any],
    fold_metrics: dict[str, Any],
    pooled: dict[str, list[dict[str, Any]]],
    folds: tuple[str, ...],
    required_fold_wins: int,
) -> dict[str, Any]:
    persistence = pooled_metrics["persistence"]
    candidate_metrics = pooled_metrics[candidate]
    fold_wins = sum(
        fold_metrics[fold]["models"][candidate]["mae"] < fold_metrics[fold]["models"]["persistence"]["mae"]
        for fold in folds
    )
    grids = sorted({row["grid_point_code"] for row in pooled["persistence"]})
    grid_details: dict[str, Any] = {}
    grid_wins = 0
    for grid in grids:
        base = metrics([row for row in pooled["persistence"] if row["grid_point_code"] == grid])
        other = metrics([row for row in pooled[candidate] if row["grid_point_code"] == grid])
        won = other["mae"] < base["mae"]
        grid_wins += int(won)
        grid_details[grid] = {"persistence": base, candidate: other, "mae_win": won}
    criteria = {
        "pooled_mae_better": candidate_metrics["mae"] < persistence["mae"],
        "pooled_rmse_better": candidate_metrics["rmse"] < persistence["rmse"],
        "pooled_r2_better": candidate_metrics["r2"] > persistence["r2"],
        fold_gate_name(folds, required_fold_wins): fold_wins >= required_fold_wins,
        "mae_grid_wins_majority": grid_wins > len(grids) / 2,
    }
    return {
        "criteria": criteria,
        "passed": all(criteria.values()),
        "fold_mae_wins_vs_persistence": fold_wins,
        "grid_mae_wins_vs_persistence": grid_wins,
        "grid_count": len(grids),
        "grid_details": grid_details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--experiment-prefix", default="m5.2-rolling")
    parser.add_argument("--folds", default=",".join(FOLDS))
    parser.add_argument("--models", default=",".join(MODELS))
    parser.add_argument("--evaluation-id", default="m5.2-rolling-origin-green-aqi-v2-h1")
    parser.add_argument("--dataset-id", default="green-aqi-v2")
    parser.add_argument("--forecast-horizon-hours", type=int, default=1)
    parser.add_argument("--required-fold-wins", type=int, default=3)
    args = parser.parse_args()
    folds = parse_names(args.folds, "folds")
    models = parse_names(args.models, "models")
    if "persistence" not in models:
        parser.error("--models must include persistence")
    if not 1 <= args.required_fold_wins <= len(folds):
        parser.error("--required-fold-wins must be between 1 and the fold count")
    loaded: dict[str, dict[str, dict[tuple[str, str], dict[str, Any]]]] = {}
    fold_metrics: dict[str, Any] = {}
    pooled: dict[str, list[dict[str, Any]]] = {model: [] for model in models}
    for fold in folds:
        loaded[fold] = {
            model: load_experiment(args.experiments_root / f"{args.experiment_prefix}-{fold}-{model}", args.forecast_horizon_hours)
            for model in models
        }
        common = set.intersection(*(set(rows) for rows in loaded[fold].values()))
        if not common:
            raise RuntimeError(f"no common test predictions in {fold}")
        fold_metrics[fold] = {"common_sample_count": len(common), "models": {}}
        for model in models:
            rows = [loaded[fold][model][key] for key in sorted(common)]
            fold_metrics[fold]["models"][model] = metrics(rows)
            pooled[model].extend({**row, "fold": fold} for row in rows)
        for key in common:
            truths = {round(loaded[fold][model][key]["y_true"], 10) for model in models}
            if len(truths) != 1:
                raise RuntimeError(f"target mismatch in {fold}: {key}")

    pooled_metrics = {model: metrics(rows) for model, rows in pooled.items()}
    candidates = [model for model in models if model != "persistence"]
    best = min(candidates, key=lambda model: pooled_metrics[model]["mae"])
    by_model = {
        model: promotion_gates(model, pooled_metrics, fold_metrics, pooled, folds, args.required_fold_wins)
        for model in candidates
    }
    best_gates = by_model[best]
    report = {
        "evaluation_id": args.evaluation_id,
        "dataset_id": args.dataset_id,
        "forecast_horizon_hours": args.forecast_horizon_hours,
        "comparison_policy": "intersection of test prediction keys across all models within each fold",
        "folds": fold_metrics,
        "pooled_common_test": pooled_metrics,
        "ranking_by_pooled_mae": sorted(models, key=lambda model: pooled_metrics[model]["mae"]),
        "promotion_candidate": best,
        "promotion_gate": {key: value for key, value in best_gates.items() if key != "grid_details"},
        "promotion_selection_note": (
            "promotion_candidate is chosen by pooled MAE on the same test keys its gates use "
            "(selection on test); compare models with gates_by_model"
        ),
        "gates_by_model": {
            model: {key: value for key, value in result.items() if key != "grid_details"}
            for model, result in by_model.items()
        },
        "grid_comparison": best_gates["grid_details"],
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
