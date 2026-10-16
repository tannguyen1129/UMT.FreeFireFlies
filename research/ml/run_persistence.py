#!/usr/bin/env python3
"""Run the deterministic B0 persistence baseline for Green-AQI."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq


MODEL_NAME = "B0 Persistence"
MODEL_VERSION = "persistence-v1"


def configured_horizon_hours(value: str) -> int:
    horizon = int(value)
    if not 1 <= horizon <= 24:
        raise ValueError("forecast horizon must be between 1 and 24 hours")
    return horizon


HORIZON_HOURS = configured_horizon_hours(
    os.environ.get("GREEN_AQI_HORIZON_HOURS", "1")
)
SEED = 42
SPLIT_RATIOS = {"train": 0.70, "validation": 0.15, "test": 0.15}


def sequence_bounds(
    target_index: int, sequence_length: int, horizon_hours: int = HORIZON_HOURS
) -> tuple[int, int]:
    """Return the half-open input window ending at the forecast origin."""
    end = target_index - horizon_hours + 1
    return end - sequence_length, end


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-root", default="/experiments", type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args(argv)
    if not args.git_commit or args.git_commit == "unknown":
        parser.error("--git-commit must identify the source revision")
    return args


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_dataset(dataset_dir: Path) -> dict[str, Any]:
    metadata_path = dataset_dir / "metadata.json"
    if not metadata_path.exists():
        raise RuntimeError(f"dataset metadata not found: {metadata_path}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    for filename, expected in metadata.get("checksums_sha256", {}).items():
        actual = sha256(dataset_dir / filename)
        if actual != expected:
            raise RuntimeError(f"dataset checksum mismatch for {filename}")
    if metadata.get("cadence") != "1 hour":
        raise RuntimeError("B0 currently requires a 1-hour dataset cadence")
    return metadata


def load_pm25(dataset_dir: Path) -> dict[str, list[tuple[datetime, float | None]]]:
    table = pq.read_table(
        dataset_dir / "air_quality.parquet",
        columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"],
    )
    grouped: dict[str, list[tuple[datetime, float | None]]] = defaultdict(list)
    for row in table.to_pylist():
        timestamp = row["timestamp"].astimezone(timezone.utc)
        value = None if row["is_missing"] else row["pm2_5"]
        grouped[row["grid_point_code"]].append((timestamp, value))
    for grid, rows in grouped.items():
        rows.sort(key=lambda item: item[0])
        timestamps = [item[0] for item in rows]
        if len(timestamps) != len(set(timestamps)):
            raise RuntimeError(f"duplicate timestamp in {grid}")
    return dict(sorted(grouped.items()))


def target_split_map(grouped: dict[str, list[tuple[datetime, float | None]]]) -> tuple[dict[datetime, str], dict[str, Any]]:
    all_timestamps = sorted({timestamp for rows in grouped.values() for timestamp, _ in rows})
    if len(all_timestamps) < 4:
        raise RuntimeError("not enough timestamps for chronological split")
    target_timestamps = all_timestamps[HORIZON_HOURS:]
    rolling_split = os.environ.get("GREEN_AQI_ROLLING_SPLIT")
    if rolling_split:
        configured = json.loads(rolling_split)
        ranges = {
            split: (
                datetime.fromisoformat(configured[split]["start"].replace("Z", "+00:00")),
                datetime.fromisoformat(configured[split]["end_exclusive"].replace("Z", "+00:00")),
            )
            for split in ("train", "validation", "test")
        }
        if not (ranges["train"][1] <= ranges["validation"][0] and ranges["validation"][1] <= ranges["test"][0]):
            raise RuntimeError("rolling-origin ranges must be chronological and non-overlapping")
        split_map = {
            timestamp: next(
                (split for split, (start, end) in ranges.items() if start <= timestamp < end),
                "excluded",
            )
            for timestamp in target_timestamps
        }
        boundaries: dict[str, Any] = {"rolling_origin": True}
        for split in ("train", "validation", "test"):
            values = [timestamp for timestamp, assigned in split_map.items() if assigned == split]
            if not values:
                raise RuntimeError(f"rolling-origin split produced empty {split} partition")
            boundaries[split] = {
                "target_timestamp_count": len(values),
                "start": values[0].isoformat(),
                "end": values[-1].isoformat(),
                "end_semantics": "inclusive",
                "configured_end_exclusive": ranges[split][1].isoformat(),
            }
        return split_map, boundaries
    train_end = math.floor(len(target_timestamps) * SPLIT_RATIOS["train"])
    validation_end = math.floor(
        len(target_timestamps)
        * (SPLIT_RATIOS["train"] + SPLIT_RATIOS["validation"])
    )
    if train_end == 0 or validation_end == train_end or validation_end == len(target_timestamps):
        raise RuntimeError("chronological split produced an empty partition")
    split_map: dict[datetime, str] = {}
    for index, timestamp in enumerate(target_timestamps):
        split_map[timestamp] = (
            "train"
            if index < train_end
            else "validation"
            if index < validation_end
            else "test"
        )
    boundaries: dict[str, Any] = {}
    for split in ("train", "validation", "test"):
        values = [timestamp for timestamp, assigned in split_map.items() if assigned == split]
        boundaries[split] = {
            "target_timestamp_count": len(values),
            "start": values[0].isoformat(),
            "end": values[-1].isoformat(),
            "end_semantics": "inclusive",
        }
    assert boundaries["train"]["end"] < boundaries["validation"]["start"]
    assert boundaries["validation"]["end"] < boundaries["test"]["start"]
    return split_map, boundaries


def create_predictions(
    grouped: dict[str, list[tuple[datetime, float | None]]],
    split_map: dict[datetime, str],
) -> list[dict[str, Any]]:
    predictions: list[dict[str, Any]] = []
    horizon = timedelta(hours=HORIZON_HOURS)
    for grid, rows in grouped.items():
        for index in range(len(rows) - HORIZON_HOURS):
            input_timestamp, current_value = rows[index]
            target_timestamp, target_value = rows[index + HORIZON_HOURS]
            if target_timestamp - input_timestamp != horizon:
                raise RuntimeError(f"non-hourly sequence for {grid} at {input_timestamp}")
            if current_value is None or target_value is None:
                continue
            split = split_map.get(target_timestamp, "excluded")
            if split == "excluded":
                continue
            predictions.append(
                {
                    "split": split,
                    "grid_point_code": grid,
                    "input_timestamp": input_timestamp,
                    "target_timestamp": target_timestamp,
                    "horizon_hours": HORIZON_HOURS,
                    "y_true": float(target_value),
                    "y_pred": float(current_value),
                    "absolute_error": abs(float(target_value) - float(current_value)),
                    "squared_error": (float(target_value) - float(current_value)) ** 2,
                }
            )
    return predictions


def calculate_metrics(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    values = list(rows)
    if not values:
        return {"sample_count": 0, "mae": None, "rmse": None, "r2": None}
    y_true = np.asarray([row["y_true"] for row in values], dtype=np.float64)
    y_pred = np.asarray([row["y_pred"] for row in values], dtype=np.float64)
    residual = y_true - y_pred
    denominator = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = None if denominator == 0 else 1.0 - float(np.sum(residual**2)) / denominator
    return {
        "sample_count": len(values),
        "mae": float(np.mean(np.abs(residual))),
        "rmse": float(np.sqrt(np.mean(residual**2))),
        "r2": r2,
    }


def metrics_report(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    report: dict[str, Any] = {
        "horizon_hours": HORIZON_HOURS,
        "by_split": {},
    }
    grids = sorted({row["grid_point_code"] for row in predictions})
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
    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(
        table,
        path,
        compression="zstd",
        compression_level=9,
        use_dictionary=False,
        version="2.6",
        data_page_version="2.0",
        row_group_size=4096,
    )


def publish(staged: Path, destination: Path) -> None:
    if destination.exists():
        raise RuntimeError(f"experiment already exists and is immutable: {destination}")
    staged.rename(destination)


def run(args: argparse.Namespace) -> dict[str, Any]:
    metadata = verify_dataset(args.dataset_dir)
    grouped = load_pm25(args.dataset_dir)
    split_map, boundaries = target_split_map(grouped)

    training_started = time.perf_counter()
    model_artifact = {
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "rule": "y_pred(grid,t+1h) = observed_pm2_5(grid,t)",
        "fitted_parameters": {},
    }
    training_seconds = time.perf_counter() - training_started
    inference_started = time.perf_counter()
    predictions = create_predictions(grouped, split_map)
    inference_seconds = time.perf_counter() - inference_started
    metrics = metrics_report(predictions)
    metrics["timing_seconds"] = {
        "training": training_seconds,
        "inference_total": inference_seconds,
        "inference_per_prediction": inference_seconds / len(predictions),
    }

    config = {
        "experiment_id": args.experiment_id,
        "model": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "dataset_id": metadata["dataset_id"],
        "dataset_checksums_sha256": metadata["checksums_sha256"],
        "git_commit": args.git_commit,
        "random_seed": SEED,
        "target": "pm2_5",
        "horizon_hours": HORIZON_HOURS,
        "cadence": metadata["cadence"],
        "split_strategy": "rolling_origin_expanding_window" if boundaries.get("rolling_origin") else "chronological_global_target_timestamps",
        "split_ratios": SPLIT_RATIOS,
        "split_boundaries": boundaries,
        "shuffle": False,
        "scaler": None,
        "missing_value_policy": "score only pairs where t and t+1h are both observed",
    }

    args.output_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{args.experiment_id}-", dir=args.output_root) as temp:
        staged = Path(temp) / args.experiment_id
        staged.mkdir()
        canonical_json(staged / "config.json", config)
        canonical_json(staged / "model.json", model_artifact)
        canonical_json(staged / "metrics.json", metrics)
        write_predictions(staged / "predictions.parquet", predictions)
        log_lines = [
            f"model={MODEL_NAME}",
            f"dataset_id={metadata['dataset_id']}",
            f"prediction_count={len(predictions)}",
            f"training_time_seconds={training_seconds:.9f}",
            f"inference_time_seconds={inference_seconds:.9f}",
            "shuffle=false",
            "scaler=none",
        ]
        (staged / "training.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        checksums = {
            path.name: sha256(path)
            for path in sorted(staged.iterdir())
            if path.name != "checksums.json"
        }
        canonical_json(staged / "checksums.json", checksums)
        publish(staged, args.output_root / args.experiment_id)

    return {
        "event": "experiment_completed",
        "experiment_id": args.experiment_id,
        "prediction_count": len(predictions),
        "test_metrics": metrics["by_split"]["test"]["overall"],
        "split_boundaries": boundaries,
    }


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    print(json.dumps(run(args), sort_keys=True))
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
