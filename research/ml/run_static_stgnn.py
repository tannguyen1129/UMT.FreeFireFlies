#!/usr/bin/env python3
"""Train and evaluate the B3 static spatio-temporal GNN baseline."""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import sys
import tempfile
import time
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


MODEL_NAME = "B3 Static ST-GNN"
MODEL_VERSION = "static-stgnn-v1"
SEQUENCE_LENGTH = 24
K_NEIGHBORS = 4
GRAPH_HIDDEN_SIZE = 32
TEMPORAL_HIDDEN_SIZE = 64
BATCH_SIZE = 16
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
FEATURE_NAMES = ["pm2_5", *WEATHER_FEATURES, *TEMPORAL_FEATURES, "latitude", "longitude"]


class StaticSTGNN(nn.Module):
    def __init__(self, input_size: int, adjacency: torch.Tensor) -> None:
        super().__init__()
        self.register_buffer("adjacency", adjacency)
        self.graph_1 = nn.Linear(input_size, GRAPH_HIDDEN_SIZE)
        self.graph_2 = nn.Linear(GRAPH_HIDDEN_SIZE, GRAPH_HIDDEN_SIZE)
        self.temporal = nn.GRU(
            input_size=GRAPH_HIDDEN_SIZE,
            hidden_size=TEMPORAL_HIDDEN_SIZE,
            batch_first=True,
        )
        self.output = nn.Linear(TEMPORAL_HIDDEN_SIZE, 1)

    def graph_convolution(self, values: torch.Tensor, layer: nn.Linear) -> torch.Tensor:
        aggregated = torch.einsum("ij,btjf->btif", self.adjacency, values)
        return torch.relu(layer(aggregated))

    def forward(self, values: torch.Tensor) -> torch.Tensor:
        spatial = self.graph_convolution(values, self.graph_1)
        spatial = self.graph_convolution(spatial, self.graph_2)
        batch, steps, nodes, channels = spatial.shape
        sequences = spatial.permute(0, 2, 1, 3).reshape(
            batch * nodes, steps, channels
        )
        encoded, _ = self.temporal(sequences)
        outputs = self.output(encoded[:, -1, :]).reshape(batch, nodes)
        return outputs


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-root", default="/experiments", type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--git-commit", required=True)
    parser.add_argument(
        "--feature-set",
        choices=("pm25", "weather", "temporal", "all"),
        default="all",
    )
    args = parser.parse_args(argv)
    if not args.git_commit or args.git_commit == "unknown":
        parser.error("--git-commit must identify the source revision")
    return args


def selected_features(feature_set: str) -> list[str]:
    if feature_set == "pm25":
        return ["pm2_5"]
    if feature_set == "weather":
        return ["pm2_5", *WEATHER_FEATURES]
    if feature_set == "temporal":
        return ["pm2_5", *WEATHER_FEATURES, *TEMPORAL_FEATURES]
    return FEATURE_NAMES


def select_example_features(
    examples: list[dict[str, Any]], names: list[str]
) -> None:
    indices = [FEATURE_NAMES.index(name) for name in names]
    for example in examples:
        example["features"] = [
            [[node_features[index] for index in indices] for node_features in graph]
            for graph in example["features"]
        ]


def set_deterministic() -> None:
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)


def haversine_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(value))


def build_adjacency(
    nodes: list[str], coordinates: dict[str, tuple[float, float]]
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    count = len(nodes)
    raw = np.zeros((count, count), dtype=np.float64)
    distance_matrix = np.zeros((count, count), dtype=np.float64)
    for first in range(count):
        for second in range(first + 1, count):
            distance = haversine_km(coordinates[nodes[first]], coordinates[nodes[second]])
            distance_matrix[first, second] = distance_matrix[second, first] = distance
    for node in range(count):
        nearest = np.argsort(distance_matrix[node] + np.eye(count)[node] * 1e9)[:K_NEIGHBORS]
        raw[node, nearest] = 1.0
    raw = np.maximum(raw, raw.T)
    edges = [
        {
            "source": nodes[first],
            "target": nodes[second],
            "distance_km": float(distance_matrix[first, second]),
        }
        for first in range(count)
        for second in range(first + 1, count)
        if raw[first, second] > 0
    ]
    with_self = raw + np.eye(count)
    degrees = with_self.sum(axis=1)
    inverse = np.diag(np.power(degrees, -0.5))
    normalized = inverse @ with_self @ inverse
    return normalized.astype(np.float32), edges


def load_aligned(
    dataset_dir: Path,
) -> tuple[list[str], list[datetime], dict[tuple[str, datetime], dict[str, Any]], dict[tuple[str, datetime], dict[str, Any]]]:
    aq_rows = pq.read_table(dataset_dir / "air_quality.parquet").to_pylist()
    weather_rows = pq.read_table(dataset_dir / "weather.parquet").to_pylist()
    aq: dict[tuple[str, datetime], dict[str, Any]] = {}
    weather: dict[tuple[str, datetime], dict[str, Any]] = {}
    for row in aq_rows:
        timestamp = row["timestamp"].astimezone(timezone.utc)
        key = (row["grid_point_code"], timestamp)
        if key in aq:
            raise RuntimeError(f"duplicate AQ key: {key}")
        aq[key] = row
    for row in weather_rows:
        timestamp = row["timestamp"].astimezone(timezone.utc)
        key = (row["grid_point_code"], timestamp)
        if key in weather:
            raise RuntimeError(f"duplicate weather key: {key}")
        weather[key] = row
    nodes = sorted({key[0] for key in aq})
    timestamps = sorted({key[1] for key in aq})
    if len(nodes) != 25:
        raise RuntimeError("static graph requires exactly 25 nodes")
    if set(aq) != set(weather):
        raise RuntimeError("AQ and weather grid/time keys are not aligned")
    return nodes, timestamps, aq, weather


def row_features(aq: dict[str, Any], weather: dict[str, Any]) -> list[float]:
    return (
        [float(aq["pm2_5"])]
        + [float(weather[name]) for name in WEATHER_FEATURES]
        + [float(aq[name]) for name in TEMPORAL_FEATURES]
        + [float(aq["latitude"]), float(aq["longitude"])]
    )


def build_examples(
    nodes: list[str],
    timestamps: list[datetime],
    aq: dict[tuple[str, datetime], dict[str, Any]],
    weather: dict[tuple[str, datetime], dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    split_input = {
        node: [
            (timestamp, None if aq[(node, timestamp)]["is_missing"] else aq[(node, timestamp)]["pm2_5"])
            for timestamp in timestamps
        ]
        for node in nodes
    }
    split_map, boundaries = target_split_map(split_input)
    examples: list[dict[str, Any]] = []
    expected_duration = timedelta(hours=SEQUENCE_LENGTH)
    first_target = SEQUENCE_LENGTH + HORIZON_HOURS - 1
    for target_index in range(first_target, len(timestamps)):
        target_timestamp = timestamps[target_index]
        start, end = sequence_bounds(target_index, SEQUENCE_LENGTH)
        input_timestamps = timestamps[start:end]
        if target_timestamp - input_timestamps[-1] != timedelta(hours=HORIZON_HOURS):
            raise RuntimeError(f"incorrect forecast horizon ending {target_timestamp}")
        if input_timestamps[-1] - input_timestamps[0] != expected_duration - timedelta(hours=1):
            raise RuntimeError(f"non-hourly graph sequence ending {target_timestamp}")
        if any(aq[(node, target_timestamp)]["is_missing"] for node in nodes):
            continue
        if any(
            aq[(node, timestamp)]["is_missing"]
            or weather[(node, timestamp)]["is_missing"]
            for timestamp in input_timestamps
            for node in nodes
        ):
            continue
        features = [
            [row_features(aq[(node, timestamp)], weather[(node, timestamp)]) for node in nodes]
            for timestamp in input_timestamps
        ]
        targets = [float(aq[(node, target_timestamp)]["pm2_5"]) for node in nodes]
        split = split_map.get(target_timestamp, "excluded")
        if split == "excluded":
            continue
        examples.append(
            {
                "split": split,
                "input_timestamp": input_timestamps[-1],
                "target_timestamp": target_timestamp,
                "features": features,
                "targets": targets,
            }
        )
    return examples, boundaries


def fit_scalers(examples: list[dict[str, Any]]) -> dict[str, Any]:
    train = [row for row in examples if row["split"] == "train"]
    features = np.asarray([row["features"] for row in train], dtype=np.float64)
    targets = np.asarray([row["targets"] for row in train], dtype=np.float64)
    flattened = features.reshape(-1, features.shape[-1])
    feature_mean = flattened.mean(axis=0)
    feature_std = flattened.std(axis=0)
    feature_std[feature_std == 0] = 1.0
    target_mean = float(targets.mean())
    target_std = float(targets.std()) or 1.0
    return {
        "feature_mean": feature_mean,
        "feature_std": feature_std,
        "target_mean": target_mean,
        "target_std": target_std,
        "fit_split": "train",
        "fit_graph_sequence_count": len(train),
    }


def arrays(
    examples: list[dict[str, Any]], split: str, scalers: dict[str, Any]
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    selected = [row for row in examples if row["split"] == split]
    x = np.asarray([row["features"] for row in selected], dtype=np.float32)
    x = (x - scalers["feature_mean"]) / scalers["feature_std"]
    y = np.asarray([row["targets"] for row in selected], dtype=np.float32)
    y = (y - scalers["target_mean"]) / scalers["target_std"]
    return x.astype(np.float32), y.astype(np.float32), selected


def evaluate_loss(model: nn.Module, loader: DataLoader, loss_fn: nn.Module) -> float:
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
    model: nn.Module, train_loader: DataLoader, validation_loader: DataLoader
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
        total = 0.0
        count = 0
        for features, targets in train_loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(features), targets)
            loss.backward()
            optimizer.step()
            total += float(loss.detach()) * len(targets)
            count += len(targets)
        validation_loss = evaluate_loss(model, validation_loader, loss_fn)
        history.append(
            {
                "epoch": epoch,
                "train_mse_scaled": total / count,
                "validation_mse_scaled": validation_loss,
            }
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
    model: nn.Module, x: np.ndarray, scalers: dict[str, Any]
) -> tuple[np.ndarray, float]:
    loader = DataLoader(TensorDataset(torch.from_numpy(x)), batch_size=BATCH_SIZE, shuffle=False)
    outputs: list[np.ndarray] = []
    model.eval()
    started = time.perf_counter()
    with torch.no_grad():
        for (features,) in loader:
            outputs.append(model(features).numpy())
    elapsed = time.perf_counter() - started
    scaled = np.concatenate(outputs)
    return scaled * scalers["target_std"] + scalers["target_mean"], elapsed


def metrics_report(predictions: list[dict[str, Any]], nodes: list[str]) -> dict[str, Any]:
    report: dict[str, Any] = {"horizon_hours": HORIZON_HOURS, "by_split": {}}
    for split in ("train", "validation", "test"):
        rows = [row for row in predictions if row["split"] == split]
        report["by_split"][split] = {
            "overall": calculate_metrics(rows),
            "by_grid_point": {
                node: calculate_metrics(
                    row for row in rows if row["grid_point_code"] == node
                )
                for node in nodes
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
    nodes, timestamps, aq, weather = load_aligned(args.dataset_dir)
    coordinates = {
        node: (float(aq[(node, timestamps[0])]["latitude"]), float(aq[(node, timestamps[0])]["longitude"]))
        for node in nodes
    }
    adjacency, edges = build_adjacency(nodes, coordinates)
    examples, boundaries = build_examples(nodes, timestamps, aq, weather)
    active_features = selected_features(args.feature_set)
    select_example_features(examples, active_features)
    scalers = fit_scalers(examples)
    split_arrays = {
        split: arrays(examples, split, scalers)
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
    model = StaticSTGNN(len(active_features), torch.from_numpy(adjacency))
    started = time.perf_counter()
    history, best_epoch, best_validation_loss = train_model(
        model, train_loader, validation_loader
    )
    training_seconds = time.perf_counter() - started

    predictions: list[dict[str, Any]] = []
    inference_by_split: dict[str, float] = {}
    for split in ("train", "validation", "test"):
        x, _, selected = split_arrays[split]
        predicted, elapsed = predict(model, x, scalers)
        inference_by_split[split] = elapsed
        for example, graph_prediction in zip(selected, predicted, strict=True):
            for node_index, node in enumerate(nodes):
                y_true = example["targets"][node_index]
                y_pred = float(graph_prediction[node_index])
                predictions.append(
                    {
                        "split": split,
                        "grid_point_code": node,
                        "input_timestamp": example["input_timestamp"],
                        "target_timestamp": example["target_timestamp"],
                        "horizon_hours": HORIZON_HOURS,
                        "y_true": y_true,
                        "y_pred": y_pred,
                        "absolute_error": abs(y_true - y_pred),
                        "squared_error": (y_true - y_pred) ** 2,
                    }
                )

    metrics = metrics_report(predictions, nodes)
    total_inference = sum(inference_by_split.values())
    metrics.update(
        {
            "best_epoch": best_epoch,
            "best_validation_mse_scaled": best_validation_loss,
            "timing_seconds": {
                "training": training_seconds,
                "inference_total": total_inference,
                "inference_per_graph_sequence": total_inference / len(examples),
                "inference_per_node_prediction": total_inference / len(predictions),
                "inference_by_split": inference_by_split,
            },
        }
    )
    scaler_json = {
        "fit_split": "train",
        "fit_graph_sequence_count": scalers["fit_graph_sequence_count"],
        "feature_names": active_features,
        "feature_mean": scalers["feature_mean"].tolist(),
        "feature_std": scalers["feature_std"].tolist(),
        "target_mean": scalers["target_mean"],
        "target_std": scalers["target_std"],
    }
    adjacency_json = {
        "type": "symmetric_geographic_knn",
        "k": K_NEIGHBORS,
        "normalization": "D^-1/2 (A+I) D^-1/2",
        "node_order": nodes,
        "edge_count": len(edges),
        "edges": edges,
        "normalized_adjacency": adjacency.tolist(),
    }
    config = {
        "experiment_id": args.experiment_id,
        "model": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "dataset_id": dataset_metadata["dataset_id"],
        "dataset_checksums_sha256": dataset_metadata["checksums_sha256"],
        "git_commit": args.git_commit,
        "random_seed": SEED,
        "target": "pm2_5_at_all_25_nodes",
        "horizon_hours": HORIZON_HOURS,
        "sequence_length_hours": SEQUENCE_LENGTH,
        "features": active_features,
        "feature_set": args.feature_set,
        "graph": {"type": "static_geographic_knn", "k": K_NEIGHBORS},
        "split_strategy": "rolling_origin_expanding_window" if boundaries.get("rolling_origin") else "chronological_global_target_timestamps",
        "split_ratios": SPLIT_RATIOS,
        "split_boundaries": boundaries,
        "shuffle": False,
        "scaler_fit_split": "train",
        "missing_value_policy": "require complete 25-node PM2.5 sequence and target; no interpolation",
        "architecture": {
            "graph_layers": 2,
            "graph_hidden_size": GRAPH_HIDDEN_SIZE,
            "temporal_layer": "GRU",
            "temporal_hidden_size": TEMPORAL_HIDDEN_SIZE,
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
        canonical_json(staged / "scaler.json", scaler_json)
        canonical_json(staged / "adjacency.json", adjacency_json)
        canonical_json(staged / "training-history.json", history)
        torch.save(model.state_dict(), staged / "model.pt")
        write_predictions(staged / "predictions.parquet", predictions)
        (staged / "training.log").write_text(
            "\n".join(
                [
                    f"model={MODEL_NAME}",
                    f"dataset_id={dataset_metadata['dataset_id']}",
                    f"train_graph_sequences={len(split_arrays['train'][2])}",
                    f"validation_graph_sequences={len(split_arrays['validation'][2])}",
                    f"test_graph_sequences={len(split_arrays['test'][2])}",
                    f"edge_count={len(edges)}",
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
        "edge_count": len(edges),
        "graph_sequence_count": len(examples),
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
