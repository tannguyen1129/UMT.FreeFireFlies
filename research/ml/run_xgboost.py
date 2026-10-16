#!/usr/bin/env python3
"""Train and evaluate the B1 XGBoost PM2.5 baseline."""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import xgboost as xgb

from run_persistence import (
    HORIZON_HOURS,
    SEED,
    SPLIT_RATIOS,
    calculate_metrics,
    canonical_json,
    sha256,
    target_split_map,
    verify_dataset,
)


MODEL_NAME = "B1 XGBoost"
MODEL_VERSION = "xgboost-v1"
AQ_LAGS = (0, 1, 2, 3, 6, 12, 24)
WEATHER_FEATURES = (
    "temperature",
    "humidity",
    "pressure",
    "wind_speed",
    "wind_direction",
    "clouds",
    "rain",
)
TRAFFIC_FEATURES = (
    "current_speed_kph",
    "free_flow_speed_kph",
    "congestion_ratio",
    "confidence",
    "road_closure",
)
TEMPORAL_FEATURES = (
    "hour_sin",
    "hour_cos",
    "day_sin",
    "day_cos",
    "hour",
    "day_of_week",
    "is_weekend",
)
NUM_BOOST_ROUND = 500
EARLY_STOPPING_ROUNDS = 40
PARAMETERS: dict[str, Any] = {
    "objective": "reg:squarederror",
    "eval_metric": ["mae", "rmse"],
    "eta": 0.05,
    "max_depth": 6,
    "min_child_weight": 1.0,
    "subsample": 1.0,
    "colsample_bytree": 1.0,
    "reg_alpha": 0.0,
    "reg_lambda": 1.0,
    "tree_method": "hist",
    "max_bin": 256,
    "seed": SEED,
    "nthread": 1,
}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-root", default="/experiments", type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--git-commit", required=True)
    parser.add_argument(
        "--traffic-mode",
        choices=("none", "matched-control", "treatment"),
        default="none",
    )
    args = parser.parse_args(argv)
    if not args.git_commit or args.git_commit == "unknown":
        parser.error("--git-commit must identify the source revision")
    return args


def load_tables(dataset_dir: Path) -> tuple[list[dict[str, Any]], dict[tuple[str, datetime], dict[str, Any]]]:
    aq = pq.read_table(dataset_dir / "air_quality.parquet").to_pylist()
    weather_rows = pq.read_table(dataset_dir / "weather.parquet").to_pylist()
    weather: dict[tuple[str, datetime], dict[str, Any]] = {}
    for row in weather_rows:
        timestamp = row["timestamp"].astimezone(timezone.utc)
        key = (row["grid_point_code"], timestamp)
        if key in weather:
            raise RuntimeError(f"duplicate weather key: {key}")
        weather[key] = row
    return aq, weather


def load_traffic(dataset_dir: Path) -> dict[tuple[str, datetime], dict[str, Any]]:
    rows = pq.read_table(dataset_dir / "traffic.parquet").to_pylist()
    traffic: dict[tuple[str, datetime], dict[str, Any]] = {}
    for row in rows:
        key = (row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))
        if key in traffic:
            raise RuntimeError(f"duplicate traffic key: {key}")
        traffic[key] = row
    return traffic


def feature_names(grids: list[str], traffic_mode: str = "none") -> list[str]:
    names = (
        [f"pm2_5_lag_{lag}h" for lag in AQ_LAGS]
        + list(WEATHER_FEATURES)
        + list(TEMPORAL_FEATURES)
        + ["latitude", "longitude"]
        + [f"grid_{grid}" for grid in grids]
    )
    return names + (list(TRAFFIC_FEATURES) if traffic_mode == "treatment" else [])


def build_examples(
    aq_rows: list[dict[str, Any]],
    weather: dict[tuple[str, datetime], dict[str, Any]],
    traffic: dict[tuple[str, datetime], dict[str, Any]] | None = None,
    traffic_mode: str = "none",
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in aq_rows:
        row["timestamp"] = row["timestamp"].astimezone(timezone.utc)
        grouped[row["grid_point_code"]].append(row)
    grouped = dict(sorted(grouped.items()))
    for rows in grouped.values():
        rows.sort(key=lambda row: row["timestamp"])
    split_input = {
        grid: [(row["timestamp"], None if row["is_missing"] else row["pm2_5"]) for row in rows]
        for grid, rows in grouped.items()
    }
    split_map, boundaries = target_split_map(split_input)
    grids = sorted(grouped)
    names = feature_names(grids, traffic_mode)
    examples: list[dict[str, Any]] = []
    expected_step = timedelta(hours=1)

    for grid, rows in grouped.items():
        for target_index in range(HORIZON_HOURS, len(rows)):
            target = rows[target_index]
            current_index = target_index - HORIZON_HOURS
            current = rows[current_index]
            if target["timestamp"] - current["timestamp"] != expected_step * HORIZON_HOURS:
                raise RuntimeError(f"non-hourly sequence for {grid}")
            if target["is_missing"] or current["is_missing"]:
                continue
            current_weather = weather.get((grid, current["timestamp"]))
            if current_weather is None or current_weather["is_missing"]:
                continue
            current_traffic = None if traffic is None else traffic.get((grid, current["timestamp"]))
            if traffic_mode != "none" and current_traffic is None:
                continue

            values: list[float] = []
            for lag in AQ_LAGS:
                lag_index = current_index - lag
                if lag_index < 0 or rows[lag_index]["is_missing"]:
                    values.append(math.nan)
                else:
                    values.append(float(rows[lag_index]["pm2_5"]))
            values.extend(
                math.nan if current_weather[name] is None else float(current_weather[name])
                for name in WEATHER_FEATURES
            )
            values.extend(float(current[name]) for name in TEMPORAL_FEATURES)
            values.extend((float(current["latitude"]), float(current["longitude"])))
            values.extend(1.0 if candidate == grid else 0.0 for candidate in grids)
            if traffic_mode == "treatment":
                values.extend(float(current_traffic[name]) for name in TRAFFIC_FEATURES)
            if len(values) != len(names):
                raise AssertionError("feature vector length mismatch")
            split = split_map.get(target["timestamp"], "excluded")
            if split == "excluded":
                continue
            examples.append(
                {
                    "split": split,
                    "grid_point_code": grid,
                    "input_timestamp": current["timestamp"],
                    "target_timestamp": target["timestamp"],
                    "features": values,
                    "target": float(target["pm2_5"]),
                }
            )
    return examples, names, boundaries


def matrix(examples: list[dict[str, Any]], split: str, names: list[str]) -> tuple[xgb.DMatrix, list[dict[str, Any]]]:
    selected = [row for row in examples if row["split"] == split]
    features = np.asarray([row["features"] for row in selected], dtype=np.float32)
    targets = np.asarray([row["target"] for row in selected], dtype=np.float32)
    return xgb.DMatrix(features, label=targets, feature_names=names, missing=np.nan), selected


def metrics_report(predictions: list[dict[str, Any]], grids: list[str]) -> dict[str, Any]:
    report: dict[str, Any] = {"horizon_hours": HORIZON_HOURS, "by_split": {}}
    for split in ("train", "validation", "test"):
        split_rows = [row for row in predictions if row["split"] == split]
        report["by_split"][split] = {
            "overall": calculate_metrics(split_rows),
            "by_grid_point": {
                grid: calculate_metrics(
                    row for row in split_rows if row["grid_point_code"] == grid
                )
                for grid in grids
            },
        }
    return report


def write_predictions(path: Path, rows: list[dict[str, Any]]) -> None:
    schema = pa.schema(
        [
            pa.field("split", pa.string(), nullable=False),
            pa.field("grid_point_code", pa.string(), nullable=False),
            pa.field("input_timestamp", pa.timestamp("ms", tz="UTC"), nullable=False),
            pa.field("target_timestamp", pa.timestamp("ms", tz="UTC"), nullable=False),
            pa.field("horizon_hours", pa.int8(), nullable=False),
            pa.field("y_true", pa.float64(), nullable=False),
            pa.field("y_pred", pa.float64(), nullable=False),
            pa.field("absolute_error", pa.float64(), nullable=False),
            pa.field("squared_error", pa.float64(), nullable=False),
        ]
    )
    pq.write_table(
        pa.Table.from_pylist(rows, schema=schema),
        path,
        compression="zstd",
        compression_level=9,
        use_dictionary=False,
        version="2.6",
        data_page_version="2.0",
        row_group_size=4096,
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    dataset_metadata = verify_dataset(args.dataset_dir)
    aq_rows, weather = load_tables(args.dataset_dir)
    traffic = load_traffic(args.dataset_dir) if args.traffic_mode != "none" else None
    examples, names, boundaries = build_examples(
        aq_rows, weather, traffic, args.traffic_mode
    )
    matrices: dict[str, xgb.DMatrix] = {}
    selected: dict[str, list[dict[str, Any]]] = {}
    for split in ("train", "validation", "test"):
        matrices[split], selected[split] = matrix(examples, split, names)

    evaluations: dict[str, Any] = {}
    training_started = time.perf_counter()
    booster = xgb.train(
        PARAMETERS,
        matrices["train"],
        num_boost_round=NUM_BOOST_ROUND,
        evals=[(matrices["train"], "train"), (matrices["validation"], "validation")],
        early_stopping_rounds=EARLY_STOPPING_ROUNDS,
        evals_result=evaluations,
        verbose_eval=False,
    )
    training_seconds = time.perf_counter() - training_started
    best_iteration = int(booster.best_iteration)

    inference_seconds: dict[str, float] = {}
    predictions: list[dict[str, Any]] = []
    for split in ("train", "validation", "test"):
        started = time.perf_counter()
        predicted = booster.predict(
            matrices[split], iteration_range=(0, best_iteration + 1)
        )
        inference_seconds[split] = time.perf_counter() - started
        for example, y_pred in zip(selected[split], predicted, strict=True):
            y_true = example["target"]
            predictions.append(
                {
                    "split": split,
                    "grid_point_code": example["grid_point_code"],
                    "input_timestamp": example["input_timestamp"],
                    "target_timestamp": example["target_timestamp"],
                    "horizon_hours": HORIZON_HOURS,
                    "y_true": y_true,
                    "y_pred": float(y_pred),
                    "absolute_error": abs(y_true - float(y_pred)),
                    "squared_error": (y_true - float(y_pred)) ** 2,
                }
            )

    grids = sorted({row["grid_point_code"] for row in examples})
    metrics = metrics_report(predictions, grids)
    total_inference = sum(inference_seconds.values())
    metrics["timing_seconds"] = {
        "training": training_seconds,
        "inference_total": total_inference,
        "inference_per_prediction": total_inference / len(predictions),
        "inference_by_split": inference_seconds,
    }
    metrics["best_iteration"] = best_iteration
    metrics["best_validation_score"] = float(booster.best_score)

    importance = booster.get_score(importance_type="gain")
    model_manifest = {
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "xgboost_version": xgb.__version__,
        "best_iteration": best_iteration,
        "best_validation_score": float(booster.best_score),
        "feature_count": len(names),
        "feature_names": names,
        "feature_importance_gain": dict(
            sorted(importance.items(), key=lambda item: (-item[1], item[0]))
        ),
    }
    config = {
        "experiment_id": args.experiment_id,
        "model": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "dataset_id": dataset_metadata["dataset_id"],
        "dataset_checksums_sha256": dataset_metadata["checksums_sha256"],
        "git_commit": args.git_commit,
        "random_seed": SEED,
        "target": "pm2_5",
        "horizon_hours": HORIZON_HOURS,
        "feature_time_semantics": "all features are observed at input time or earlier",
        "features": names,
        "traffic_mode": args.traffic_mode,
        "split_strategy": "rolling_origin_expanding_window" if boundaries.get("rolling_origin") else "chronological_global_target_timestamps",
        "split_ratios": SPLIT_RATIOS,
        "split_boundaries": boundaries,
        "shuffle": False,
        "scaler": None,
        "missing_value_policy": "require current and target PM2.5; matched traffic modes also require traffic at forecast origin; retain older missing AQ lags as NaN",
        "parameters": PARAMETERS,
        "num_boost_round": NUM_BOOST_ROUND,
        "early_stopping_rounds": EARLY_STOPPING_ROUNDS,
    }

    args.output_root.mkdir(parents=True, exist_ok=True)
    destination = args.output_root / args.experiment_id
    if destination.exists():
        raise RuntimeError(f"experiment already exists and is immutable: {destination}")
    with tempfile.TemporaryDirectory(prefix=f".{args.experiment_id}-", dir=args.output_root) as temp:
        staged = Path(temp) / args.experiment_id
        staged.mkdir()
        canonical_json(staged / "config.json", config)
        canonical_json(staged / "metrics.json", metrics)
        canonical_json(staged / "model-manifest.json", model_manifest)
        canonical_json(staged / "training-history.json", evaluations)
        booster.save_model(staged / "model.ubj")
        write_predictions(staged / "predictions.parquet", predictions)
        (staged / "training.log").write_text(
            "\n".join(
                [
                    f"model={MODEL_NAME}",
                    f"dataset_id={dataset_metadata['dataset_id']}",
                    f"training_samples={len(selected['train'])}",
                    f"validation_samples={len(selected['validation'])}",
                    f"test_samples={len(selected['test'])}",
                    f"best_iteration={best_iteration}",
                    f"best_validation_score={booster.best_score}",
                    f"training_time_seconds={training_seconds:.9f}",
                    f"inference_time_seconds={total_inference:.9f}",
                    "shuffle=false",
                    "scaler=none",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        checksums = {
            path.name: sha256(path)
            for path in sorted(staged.iterdir())
            if path.name != "checksums.json"
        }
        canonical_json(staged / "checksums.json", checksums)
        staged.rename(destination)

    return {
        "event": "experiment_completed",
        "experiment_id": args.experiment_id,
        "best_iteration": best_iteration,
        "prediction_count": len(predictions),
        "test_metrics": metrics["by_split"]["test"]["overall"],
        "timing_seconds": metrics["timing_seconds"],
    }


def main(argv: list[str]) -> int:
    print(json.dumps(run(parse_args(argv)), sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        print(
            json.dumps({"event": "experiment_failed", "message": str(error)}),
            file=sys.stderr,
        )
        raise SystemExit(1)
