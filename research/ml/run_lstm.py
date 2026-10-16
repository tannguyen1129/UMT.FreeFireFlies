#!/usr/bin/env python3
"""Train and evaluate the B2 LSTM PM2.5 baseline."""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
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
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from run_persistence import (
    HORIZON_HOURS,
    SEED,
    SPLIT_RATIOS,
    calculate_metrics,
    canonical_json,
    sha256,
    sequence_bounds,
    target_split_map,
    verify_dataset,
)


MODEL_NAME = "B2 LSTM"
MODEL_VERSION = "lstm-v1"
SEQUENCE_LENGTH = 24
HIDDEN_SIZE = 64
NUM_LAYERS = 2
DROPOUT = 0.1
BATCH_SIZE = 64
MAX_EPOCHS = 100
PATIENCE = 12
LEARNING_RATE = 1e-3
WEIGHT_DECAY = 1e-5
WEATHER_FEATURES = (
    "temperature",
    "humidity",
    "pressure",
    "wind_speed",
    "wind_direction",
    "clouds",
    "rain",
)
TEMPORAL_FEATURES = ("hour_sin", "hour_cos", "day_sin", "day_cos")


class LSTMRegressor(nn.Module):
    def __init__(self, input_size: int) -> None:
        super().__init__()
        self.lstm = nn.LSTM(
            input_size=input_size,
            hidden_size=HIDDEN_SIZE,
            num_layers=NUM_LAYERS,
            dropout=DROPOUT,
            batch_first=True,
        )
        self.output = nn.Linear(HIDDEN_SIZE, 1)

    def forward(self, values: torch.Tensor) -> torch.Tensor:
        encoded, _ = self.lstm(values)
        return self.output(encoded[:, -1, :]).squeeze(-1)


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


def set_deterministic() -> None:
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)


def load_rows(
    dataset_dir: Path,
) -> tuple[dict[str, list[dict[str, Any]]], dict[tuple[str, datetime], dict[str, Any]]]:
    aq_rows = pq.read_table(dataset_dir / "air_quality.parquet").to_pylist()
    weather_rows = pq.read_table(dataset_dir / "weather.parquet").to_pylist()
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    weather: dict[tuple[str, datetime], dict[str, Any]] = {}
    for row in aq_rows:
        row["timestamp"] = row["timestamp"].astimezone(timezone.utc)
        grouped[row["grid_point_code"]].append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: row["timestamp"])
    for row in weather_rows:
        timestamp = row["timestamp"].astimezone(timezone.utc)
        key = (row["grid_point_code"], timestamp)
        if key in weather:
            raise RuntimeError(f"duplicate weather key: {key}")
        weather[key] = row
    return dict(sorted(grouped.items())), weather


def feature_names(grids: list[str]) -> list[str]:
    return (
        ["pm2_5"]
        + list(WEATHER_FEATURES)
        + list(TEMPORAL_FEATURES)
        + ["latitude", "longitude"]
        + [f"grid_{grid}" for grid in grids]
    )


def row_features(
    aq: dict[str, Any], weather: dict[str, Any], grid: str, grids: list[str]
) -> list[float]:
    return (
        [float(aq["pm2_5"])]
        + [float(weather[name]) for name in WEATHER_FEATURES]
        + [float(aq[name]) for name in TEMPORAL_FEATURES]
        + [float(aq["latitude"]), float(aq["longitude"])]
        + [1.0 if candidate == grid else 0.0 for candidate in grids]
    )


def build_examples(
    grouped: dict[str, list[dict[str, Any]]],
    weather: dict[tuple[str, datetime], dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    split_input = {
        grid: [(row["timestamp"], None if row["is_missing"] else row["pm2_5"]) for row in rows]
        for grid, rows in grouped.items()
    }
    split_map, boundaries = target_split_map(split_input)
    grids = sorted(grouped)
    names = feature_names(grids)
    examples: list[dict[str, Any]] = []
    expected_step = timedelta(hours=1)

    for grid, rows in grouped.items():
        first_target = SEQUENCE_LENGTH + HORIZON_HOURS - 1
        for target_index in range(first_target, len(rows)):
            target = rows[target_index]
            start, end = sequence_bounds(target_index, SEQUENCE_LENGTH)
            sequence = rows[start:end]
            if target["timestamp"] - sequence[-1]["timestamp"] != expected_step * HORIZON_HOURS:
                raise RuntimeError(f"incorrect forecast horizon for {grid}")
            if target["is_missing"] or any(row["is_missing"] for row in sequence):
                continue
            if any(
                sequence[index]["timestamp"] - sequence[index - 1]["timestamp"]
                != expected_step
                for index in range(1, len(sequence))
            ):
                raise RuntimeError(f"non-hourly sequence for {grid}")
            feature_sequence: list[list[float]] = []
            valid = True
            for aq in sequence:
                weather_row = weather.get((grid, aq["timestamp"]))
                if weather_row is None or weather_row["is_missing"]:
                    valid = False
                    break
                feature_sequence.append(row_features(aq, weather_row, grid, grids))
            if not valid:
                continue
            split = split_map.get(target["timestamp"], "excluded")
            if split == "excluded":
                continue
            examples.append(
                {
                    "split": split,
                    "grid_point_code": grid,
                    "input_timestamp": sequence[-1]["timestamp"],
                    "target_timestamp": target["timestamp"],
                    "features": feature_sequence,
                    "target": float(target["pm2_5"]),
                }
            )
    return examples, names, boundaries


def fit_scalers(
    examples: list[dict[str, Any]], continuous_count: int
) -> dict[str, Any]:
    train = [row for row in examples if row["split"] == "train"]
    features = np.asarray([row["features"] for row in train], dtype=np.float64)
    targets = np.asarray([row["target"] for row in train], dtype=np.float64)
    continuous = features[:, :, :continuous_count].reshape(-1, continuous_count)
    feature_mean = continuous.mean(axis=0)
    feature_std = continuous.std(axis=0)
    feature_std[feature_std == 0] = 1.0
    target_mean = float(targets.mean())
    target_std = float(targets.std()) or 1.0
    return {
        "feature_mean": feature_mean,
        "feature_std": feature_std,
        "target_mean": target_mean,
        "target_std": target_std,
        "fit_split": "train",
        "fit_example_count": len(train),
    }


def arrays(
    examples: list[dict[str, Any]],
    split: str,
    scalers: dict[str, Any],
    continuous_count: int,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    selected = [row for row in examples if row["split"] == split]
    x = np.asarray([row["features"] for row in selected], dtype=np.float32)
    x[:, :, :continuous_count] = (
        x[:, :, :continuous_count] - scalers["feature_mean"]
    ) / scalers["feature_std"]
    y = np.asarray([row["target"] for row in selected], dtype=np.float32)
    y = (y - scalers["target_mean"]) / scalers["target_std"]
    return x, y, selected


def evaluate_loss(
    model: nn.Module, loader: DataLoader[tuple[torch.Tensor, torch.Tensor]], loss_fn: nn.Module
) -> float:
    model.eval()
    total = 0.0
    count = 0
    with torch.no_grad():
        for features, targets in loader:
            loss = loss_fn(model(features), targets)
            total += float(loss) * len(targets)
            count += len(targets)
    return total / count


def train_model(
    model: nn.Module,
    train_loader: DataLoader[tuple[torch.Tensor, torch.Tensor]],
    validation_loader: DataLoader[tuple[torch.Tensor, torch.Tensor]],
) -> tuple[list[dict[str, Any]], int, float]:
    optimizer = torch.optim.Adam(
        model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY
    )
    loss_fn = nn.MSELoss()
    history: list[dict[str, Any]] = []
    best_loss = math.inf
    best_epoch = 0
    best_state: dict[str, torch.Tensor] | None = None
    stale = 0
    for epoch in range(1, MAX_EPOCHS + 1):
        model.train()
        train_total = 0.0
        train_count = 0
        for features, targets in train_loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(features), targets)
            loss.backward()
            optimizer.step()
            train_total += float(loss.detach()) * len(targets)
            train_count += len(targets)
        train_loss = train_total / train_count
        validation_loss = evaluate_loss(model, validation_loader, loss_fn)
        history.append(
            {"epoch": epoch, "train_mse_scaled": train_loss, "validation_mse_scaled": validation_loss}
        )
        if validation_loss < best_loss - 1e-8:
            best_loss = validation_loss
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())
            stale = 0
        else:
            stale += 1
            if stale >= PATIENCE:
                break
    if best_state is None:
        raise RuntimeError("training did not produce a checkpoint")
    model.load_state_dict(best_state)
    return history, best_epoch, best_loss


def predict(
    model: nn.Module,
    x: np.ndarray,
    batch_size: int,
    scalers: dict[str, Any],
) -> tuple[np.ndarray, float]:
    loader = DataLoader(TensorDataset(torch.from_numpy(x)), batch_size=batch_size, shuffle=False)
    outputs: list[np.ndarray] = []
    model.eval()
    started = time.perf_counter()
    with torch.no_grad():
        for (features,) in loader:
            outputs.append(model(features).numpy())
    elapsed = time.perf_counter() - started
    scaled = np.concatenate(outputs)
    return scaled * scalers["target_std"] + scalers["target_mean"], elapsed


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
    set_deterministic()
    dataset_metadata = verify_dataset(args.dataset_dir)
    grouped, weather = load_rows(args.dataset_dir)
    examples, names, boundaries = build_examples(grouped, weather)
    continuous_count = 1 + len(WEATHER_FEATURES) + len(TEMPORAL_FEATURES) + 2
    scalers = fit_scalers(examples, continuous_count)
    split_arrays: dict[str, tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]] = {
        split: arrays(examples, split, scalers, continuous_count)
        for split in ("train", "validation", "test")
    }
    train_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(split_arrays["train"][0]),
            torch.from_numpy(split_arrays["train"][1]),
        ),
        batch_size=BATCH_SIZE,
        shuffle=False,
    )
    validation_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(split_arrays["validation"][0]),
            torch.from_numpy(split_arrays["validation"][1]),
        ),
        batch_size=BATCH_SIZE,
        shuffle=False,
    )
    model = LSTMRegressor(len(names))
    training_started = time.perf_counter()
    history, best_epoch, best_validation_loss = train_model(
        model, train_loader, validation_loader
    )
    training_seconds = time.perf_counter() - training_started

    predictions: list[dict[str, Any]] = []
    inference_by_split: dict[str, float] = {}
    for split in ("train", "validation", "test"):
        x, _, selected = split_arrays[split]
        predicted, elapsed = predict(model, x, BATCH_SIZE, scalers)
        inference_by_split[split] = elapsed
        for example, y_pred in zip(selected, predicted, strict=True):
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

    grids = sorted(grouped)
    metrics = metrics_report(predictions, grids)
    total_inference = sum(inference_by_split.values())
    metrics.update(
        {
            "best_epoch": best_epoch,
            "best_validation_mse_scaled": best_validation_loss,
            "timing_seconds": {
                "training": training_seconds,
                "inference_total": total_inference,
                "inference_per_prediction": total_inference / len(predictions),
                "inference_by_split": inference_by_split,
            },
        }
    )
    serializable_scalers = {
        "fit_split": scalers["fit_split"],
        "fit_example_count": scalers["fit_example_count"],
        "continuous_feature_names": names[:continuous_count],
        "feature_mean": scalers["feature_mean"].tolist(),
        "feature_std": scalers["feature_std"].tolist(),
        "target_mean": scalers["target_mean"],
        "target_std": scalers["target_std"],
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
        "sequence_length_hours": SEQUENCE_LENGTH,
        "features": names,
        "split_strategy": "rolling_origin_expanding_window" if boundaries.get("rolling_origin") else "chronological_global_target_timestamps",
        "split_ratios": SPLIT_RATIOS,
        "split_boundaries": boundaries,
        "shuffle": False,
        "scaler_fit_split": "train",
        "missing_value_policy": "require complete PM2.5 input sequence and observed target; no interpolation",
        "architecture": {
            "hidden_size": HIDDEN_SIZE,
            "num_layers": NUM_LAYERS,
            "dropout": DROPOUT,
        },
        "optimization": {
            "optimizer": "Adam",
            "learning_rate": LEARNING_RATE,
            "weight_decay": WEIGHT_DECAY,
            "batch_size": BATCH_SIZE,
            "max_epochs": MAX_EPOCHS,
            "patience": PATIENCE,
        },
        "deterministic_algorithms": True,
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
        canonical_json(staged / "scaler.json", serializable_scalers)
        canonical_json(staged / "training-history.json", history)
        torch.save(model.state_dict(), staged / "model.pt")
        write_predictions(staged / "predictions.parquet", predictions)
        (staged / "training.log").write_text(
            "\n".join(
                [
                    f"model={MODEL_NAME}",
                    f"dataset_id={dataset_metadata['dataset_id']}",
                    f"train_sequences={len(split_arrays['train'][2])}",
                    f"validation_sequences={len(split_arrays['validation'][2])}",
                    f"test_sequences={len(split_arrays['test'][2])}",
                    f"best_epoch={best_epoch}",
                    f"training_time_seconds={training_seconds:.9f}",
                    f"inference_time_seconds={total_inference:.9f}",
                    "shuffle=false",
                    "scaler_fit_split=train",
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
        "best_epoch": best_epoch,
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
