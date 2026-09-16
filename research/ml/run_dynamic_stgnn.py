#!/usr/bin/env python3
"""Train M5 Dynamic ST-GNN and emit the graph ablation report."""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from run_persistence import (
    SEED,
    SPLIT_RATIOS,
    calculate_metrics,
    canonical_json,
    sha256,
    verify_dataset,
)
from run_static_stgnn import (
    BATCH_SIZE,
    FEATURE_NAMES,
    GRAPH_HIDDEN_SIZE,
    HORIZON_HOURS,
    K_NEIGHBORS,
    LEARNING_RATE,
    MAX_EPOCHS,
    PATIENCE,
    SEQUENCE_LENGTH,
    TEMPORAL_HIDDEN_SIZE,
    WEIGHT_DECAY,
    build_adjacency,
    build_examples,
    fit_scalers,
    load_aligned,
)


MODEL_NAME = "M5 Dynamic ST-GNN"
MODEL_VERSION = "dynamic-stgnn-v1"
WIND_ALPHA = 2.0
WIND_SPEED_SCALE_MS = 5.0


class DynamicSTGNN(nn.Module):
    def __init__(self, input_size: int) -> None:
        super().__init__()
        self.graph_1 = nn.Linear(input_size, GRAPH_HIDDEN_SIZE)
        self.graph_2 = nn.Linear(GRAPH_HIDDEN_SIZE, GRAPH_HIDDEN_SIZE)
        self.temporal = nn.GRU(
            input_size=GRAPH_HIDDEN_SIZE,
            hidden_size=TEMPORAL_HIDDEN_SIZE,
            batch_first=True,
        )
        self.output = nn.Linear(TEMPORAL_HIDDEN_SIZE, 1)

    def graph_convolution(
        self, values: torch.Tensor, adjacency: torch.Tensor, layer: nn.Linear
    ) -> torch.Tensor:
        aggregated = torch.einsum("btij,btjf->btif", adjacency, values)
        return torch.relu(layer(aggregated))

    def forward(self, values: torch.Tensor, adjacency: torch.Tensor) -> torch.Tensor:
        spatial = self.graph_convolution(values, adjacency, self.graph_1)
        spatial = self.graph_convolution(spatial, adjacency, self.graph_2)
        batch, steps, nodes, channels = spatial.shape
        sequences = spatial.permute(0, 2, 1, 3).reshape(
            batch * nodes, steps, channels
        )
        encoded, _ = self.temporal(sequences)
        return self.output(encoded[:, -1, :]).reshape(batch, nodes)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-root", default="/experiments", type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--git-commit", required=True)
    parser.add_argument(
        "--target-mode", choices=("absolute", "residual"), default="absolute"
    )
    parser.add_argument(
        "--static-experiment-dir",
        default="/experiments/m4.4-static-stgnn-green-aqi-v1-h1",
        type=Path,
    )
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


def initial_bearing_degrees(
    first: tuple[float, float], second: tuple[float, float]
) -> float:
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    longitude_delta = lon2 - lon1
    x = math.sin(longitude_delta) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(
        lat2
    ) * math.cos(longitude_delta)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def base_edge_mask(
    nodes: list[str], edges: list[dict[str, Any]]
) -> np.ndarray:
    indices = {node: index for index, node in enumerate(nodes)}
    mask = np.zeros((len(nodes), len(nodes)), dtype=np.float32)
    for edge in edges:
        first = indices[edge["source"]]
        second = indices[edge["target"]]
        mask[first, second] = 1.0
        mask[second, first] = 1.0
    return mask


def dynamic_adjacency(
    feature_sequence: list[list[list[float]]],
    nodes: list[str],
    coordinates: dict[str, tuple[float, float]],
    edge_mask: np.ndarray,
) -> list[list[list[float]]]:
    speed_index = FEATURE_NAMES.index("wind_speed")
    direction_index = FEATURE_NAMES.index("wind_direction")
    count = len(nodes)
    bearings = np.zeros((count, count), dtype=np.float64)
    for source in range(count):
        for target in range(count):
            if source != target:
                bearings[source, target] = initial_bearing_degrees(
                    coordinates[nodes[source]], coordinates[nodes[target]]
                )
    matrices: list[list[list[float]]] = []
    for graph_features in feature_sequence:
        weights = np.zeros((count, count), dtype=np.float64)
        for source in range(count):
            wind_speed = max(float(graph_features[source][speed_index]), 0.0)
            # Meteorological direction is where wind comes from; transport is opposite.
            transport_direction = (
                float(graph_features[source][direction_index]) + 180.0
            ) % 360.0
            speed_factor = math.tanh(wind_speed / WIND_SPEED_SCALE_MS)
            for target in range(count):
                if edge_mask[source, target] == 0:
                    continue
                angle = math.radians(
                    ((bearings[source, target] - transport_direction + 180.0) % 360.0)
                    - 180.0
                )
                alignment = max(math.cos(angle), 0.0)
                # A[target, source] controls how the target node aggregates the
                # source node's transported signal in A @ X.
                weights[target, source] = 1.0 + WIND_ALPHA * speed_factor * alignment
        weights += np.eye(count)
        row_sums = weights.sum(axis=1, keepdims=True)
        matrices.append((weights / row_sums).astype(np.float32).tolist())
    return matrices


def add_dynamic_graphs(
    examples: list[dict[str, Any]],
    nodes: list[str],
    coordinates: dict[str, tuple[float, float]],
    edge_mask: np.ndarray,
) -> None:
    for example in examples:
        example["dynamic_adjacency"] = dynamic_adjacency(
            example["features"], nodes, coordinates, edge_mask
        )


def use_residual_targets(examples: list[dict[str, Any]]) -> None:
    pm25_index = FEATURE_NAMES.index("pm2_5")
    for example in examples:
        absolute_targets = list(example["targets"])
        persistence = [
            float(node_features[pm25_index])
            for node_features in example["features"][-1]
        ]
        example["absolute_targets"] = absolute_targets
        example["persistence_targets"] = persistence
        example["targets"] = [
            target - current
            for target, current in zip(absolute_targets, persistence, strict=True)
        ]


def split_arrays(
    examples: list[dict[str, Any]], split: str, scalers: dict[str, Any]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]]]:
    selected = [row for row in examples if row["split"] == split]
    features = np.asarray([row["features"] for row in selected], dtype=np.float32)
    features = (features - scalers["feature_mean"]) / scalers["feature_std"]
    targets = np.asarray([row["targets"] for row in selected], dtype=np.float32)
    targets = (targets - scalers["target_mean"]) / scalers["target_std"]
    adjacency = np.asarray(
        [row["dynamic_adjacency"] for row in selected], dtype=np.float32
    )
    return (
        features.astype(np.float32),
        adjacency,
        targets.astype(np.float32),
        selected,
    )


def evaluate_loss(model: nn.Module, loader: DataLoader, loss_fn: nn.Module) -> float:
    model.eval()
    total = 0.0
    count = 0
    with torch.no_grad():
        for features, adjacency, targets in loader:
            loss = loss_fn(model(features, adjacency), targets)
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
        for features, adjacency, targets in train_loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(features, adjacency), targets)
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
    model: nn.Module,
    features: np.ndarray,
    adjacency: np.ndarray,
    scalers: dict[str, Any],
) -> tuple[np.ndarray, float]:
    loader = DataLoader(
        TensorDataset(torch.from_numpy(features), torch.from_numpy(adjacency)),
        batch_size=BATCH_SIZE,
        shuffle=False,
    )
    outputs: list[np.ndarray] = []
    model.eval()
    started = time.perf_counter()
    with torch.no_grad():
        for batch_features, batch_adjacency in loader:
            outputs.append(model(batch_features, batch_adjacency).numpy())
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
            pa.field("persistence_pred", pa.float64(), nullable=False),
            pa.field("predicted_delta", pa.float64(), nullable=False),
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


def residual_analysis(predictions: list[dict[str, Any]], nodes: list[str]) -> dict[str, Any]:
    test = [row for row in predictions if row["split"] == "test"]
    persistence_rows = [
        {**row, "y_pred": row["persistence_pred"]} for row in test
    ]
    persistence_metrics = calculate_metrics(persistence_rows)
    residual_metrics = calculate_metrics(test)
    bands = {
        "low_lt_15": lambda value: value < 15.0,
        "elevated_15_to_35": lambda value: 15.0 <= value <= 35.0,
        "high_gt_35": lambda value: value > 35.0,
    }
    by_band = {}
    for name, predicate in bands.items():
        selected = [row for row in test if predicate(row["y_true"])]
        by_band[name] = {
            "residual_dynamic": calculate_metrics(selected),
            "persistence": calculate_metrics(
                {**row, "y_pred": row["persistence_pred"]} for row in selected
            ),
        }
    per_grid = {}
    wins = ties = losses = 0
    for node in nodes:
        selected = [row for row in test if row["grid_point_code"] == node]
        dynamic = calculate_metrics(selected)
        persistence = calculate_metrics(
            {**row, "y_pred": row["persistence_pred"]} for row in selected
        )
        delta = dynamic["mae"] - persistence["mae"]
        outcome = "win" if delta < -1e-12 else "loss" if delta > 1e-12 else "tie"
        wins += outcome == "win"
        ties += outcome == "tie"
        losses += outcome == "loss"
        per_grid[node] = {
            "outcome": outcome,
            "mae_residual_dynamic": dynamic["mae"],
            "mae_persistence": persistence["mae"],
            "mae_delta": delta,
        }
    return {
        "overall": {
            "residual_dynamic": residual_metrics,
            "persistence": persistence_metrics,
            "mae_delta": residual_metrics["mae"] - persistence_metrics["mae"],
            "rmse_delta": residual_metrics["rmse"] - persistence_metrics["rmse"],
            "r2_delta": residual_metrics["r2"] - persistence_metrics["r2"],
        },
        "pollution_bands_ug_m3": by_band,
        "grid_point_comparison": {
            "wins": wins,
            "ties": ties,
            "losses": losses,
            "details": per_grid,
        },
    }
def load_static_ablation(static_dir: Path) -> dict[str, Any]:
    metrics = json.loads((static_dir / "metrics.json").read_text(encoding="utf-8"))
    config = json.loads((static_dir / "config.json").read_text(encoding="utf-8"))
    return {
        "status": "completed",
        "experiment_id": config["experiment_id"],
        "test": metrics["by_split"]["test"]["overall"],
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    set_deterministic()
    dataset_metadata = verify_dataset(args.dataset_dir)
    nodes, timestamps, aq, weather = load_aligned(args.dataset_dir)
    coordinates = {
        node: (
            float(aq[(node, timestamps[0])]["latitude"]),
            float(aq[(node, timestamps[0])]["longitude"]),
        )
        for node in nodes
    }
    _, edges = build_adjacency(nodes, coordinates)
    edge_mask = base_edge_mask(nodes, edges)
    examples, boundaries = build_examples(nodes, timestamps, aq, weather)
    add_dynamic_graphs(examples, nodes, coordinates, edge_mask)
    if args.target_mode == "residual":
        use_residual_targets(examples)
    scalers = fit_scalers(examples)
    arrays = {
        split: split_arrays(examples, split, scalers)
        for split in ("train", "validation", "test")
    }
    train_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(arrays["train"][0]),
            torch.from_numpy(arrays["train"][1]),
            torch.from_numpy(arrays["train"][2]),
        ),
        batch_size=BATCH_SIZE,
        shuffle=False,
    )
    validation_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(arrays["validation"][0]),
            torch.from_numpy(arrays["validation"][1]),
            torch.from_numpy(arrays["validation"][2]),
        ),
        batch_size=BATCH_SIZE,
        shuffle=False,
    )
    model = DynamicSTGNN(len(FEATURE_NAMES))
    started = time.perf_counter()
    history, best_epoch, best_validation_loss = train_model(
        model, train_loader, validation_loader
    )
    training_seconds = time.perf_counter() - started

    predictions: list[dict[str, Any]] = []
    inference_by_split: dict[str, float] = {}
    for split in ("train", "validation", "test"):
        features, adjacency, _, selected = arrays[split]
        predicted, elapsed = predict(model, features, adjacency, scalers)
        inference_by_split[split] = elapsed
        for example, graph_prediction in zip(selected, predicted, strict=True):
            for node_index, node in enumerate(nodes):
                persistence_pred = float(example["features"][-1][node_index][0])
                predicted_delta = float(graph_prediction[node_index])
                if args.target_mode == "residual":
                    y_true = example["absolute_targets"][node_index]
                    y_pred = persistence_pred + predicted_delta
                else:
                    y_true = example["targets"][node_index]
                    y_pred = predicted_delta
                    predicted_delta = y_pred - persistence_pred
                predictions.append(
                    {
                        "split": split,
                        "grid_point_code": node,
                        "input_timestamp": example["input_timestamp"],
                        "target_timestamp": example["target_timestamp"],
                        "horizon_hours": HORIZON_HOURS,
                        "y_true": y_true,
                        "y_pred": y_pred,
                        "persistence_pred": persistence_pred,
                        "predicted_delta": predicted_delta,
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
    static_result = load_static_ablation(args.static_experiment_dir)
    dynamic_test = metrics["by_split"]["test"]["overall"]
    residual_report = (
        residual_analysis(predictions, nodes)
        if args.target_mode == "residual"
        else None
    )
    ablation = {
        "dataset_id": dataset_metadata["dataset_id"],
        "horizon_hours": HORIZON_HOURS,
        "controlled_graph_ablation": {
            "M4_static_graph": static_result,
            "M5_dynamic_wind_graph": {
                "status": "completed",
                "experiment_id": args.experiment_id,
                "test": dynamic_test,
            },
            "delta_dynamic_minus_static": {
                metric: dynamic_test[metric] - static_result["test"][metric]
                for metric in ("mae", "rmse", "r2")
            },
        },
        "feature_ladder": {
            "M0_pm25_only": {"status": "not_run", "reason": "requires controlled retraining"},
            "M1_plus_weather": {"status": "not_run", "reason": "requires controlled retraining"},
            "M2_plus_temporal": {"status": "not_run", "reason": "requires controlled retraining"},
            "M3_plus_road_urban": {
                "status": "unavailable",
                "reason": "green-aqi-v1 contains no road/urban context features",
            },
            "M4_static_graph": static_result,
            "M5_dynamic_wind_graph": {"status": "completed", "test": dynamic_test},
        },
    }
    scaler_json = {
        "fit_split": "train",
        "fit_graph_sequence_count": scalers["fit_graph_sequence_count"],
        "feature_names": FEATURE_NAMES,
        "feature_mean": scalers["feature_mean"].tolist(),
        "feature_std": scalers["feature_std"].tolist(),
        "target_mean": scalers["target_mean"],
        "target_std": scalers["target_std"],
    }
    graph_json = {
        "type": "directed_wind_adjusted_geographic_knn",
        "base_k": K_NEIGHBORS,
        "base_edge_count": len(edges),
        "wind_alpha": WIND_ALPHA,
        "wind_speed_scale_ms": WIND_SPEED_SCALE_MS,
        "direction_semantics": "Open-Meteo meteorological direction converted to transport direction by +180 degrees",
        "normalization": "row stochastic after adding self-loops",
        "node_order": nodes,
        "base_edges": edges,
    }
    config = {
        "experiment_id": args.experiment_id,
        "model": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "dataset_id": dataset_metadata["dataset_id"],
        "dataset_checksums_sha256": dataset_metadata["checksums_sha256"],
        "git_commit": args.git_commit,
        "random_seed": SEED,
        "target": (
            "delta_pm2_5_at_all_25_nodes"
            if args.target_mode == "residual"
            else "pm2_5_at_all_25_nodes"
        ),
        "target_mode": args.target_mode,
        "forecast_reconstruction": (
            "predicted_pm2_5 = current_pm2_5 + predicted_delta"
            if args.target_mode == "residual"
            else "predicted_pm2_5 = direct_model_output"
        ),
        "horizon_hours": HORIZON_HOURS,
        "sequence_length_hours": SEQUENCE_LENGTH,
        "features": FEATURE_NAMES,
        "graph": graph_json,
        "split_strategy": "rolling_origin_expanding_window" if boundaries.get("rolling_origin") else "chronological_global_target_timestamps",
        "split_ratios": SPLIT_RATIOS,
        "split_boundaries": boundaries,
        "shuffle": False,
        "scaler_fit_split": "train",
        "missing_value_policy": "require complete 25-node PM2.5 sequence and target; no interpolation",
        "architecture": {
            "dynamic_graph_layers": 2,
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
        canonical_json(staged / "dynamic-graph.json", graph_json)
        canonical_json(staged / "ablation-results.json", ablation)
        if residual_report is not None:
            canonical_json(staged / "residual-analysis.json", residual_report)
        canonical_json(staged / "training-history.json", history)
        torch.save(model.state_dict(), staged / "model.pt")
        write_predictions(staged / "predictions.parquet", predictions)
        (staged / "training.log").write_text(
            "\n".join(
                [
                    f"model={MODEL_NAME}",
                    f"dataset_id={dataset_metadata['dataset_id']}",
                    f"train_graph_sequences={len(arrays['train'][3])}",
                    f"validation_graph_sequences={len(arrays['validation'][3])}",
                    f"test_graph_sequences={len(arrays['test'][3])}",
                    f"base_edge_count={len(edges)}",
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
        "base_edge_count": len(edges),
        "prediction_count": len(predictions),
        "test_metrics": dynamic_test,
        "static_test_metrics": static_result["test"],
        "target_mode": args.target_mode,
        "persistence_comparison": (
            residual_report["overall"] if residual_report is not None else None
        ),
        "delta_dynamic_minus_static": ablation["controlled_graph_ablation"][
            "delta_dynamic_minus_static"
        ],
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
