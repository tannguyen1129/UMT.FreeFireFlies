#!/usr/bin/env python3
"""Create immutable diagnostic error slices for the locked M5.3 evaluation."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq


LOCAL_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
FOLDS = ("f5", "f6", "f7")
HORIZONS = (1, 2, 3)
BASELINE = "persistence"
CANDIDATE = "residual-dynamic-stgnn"
SLICE_DIMENSIONS = (
    "fold",
    "grid",
    "hour_band",
    "day_type",
    "rain",
    "wind",
    "pm25_level",
    "pm25_change",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--dataset-dir", type=Path, default=Path("/datasets/green-aqi-v3"))
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def verify_checksums(directory: Path) -> None:
    expected = json.loads((directory / "checksums.json").read_text(encoding="utf-8"))
    for filename, digest in expected.items():
        if sha256(directory / filename) != digest:
            raise RuntimeError(f"checksum mismatch: {directory.name}/{filename}")


def assign_slices(
    row: dict[str, Any], weather: dict[str, Any], origin_pm25: float
) -> dict[str, str]:
    local = row["target_timestamp"].astimezone(LOCAL_TIMEZONE)
    hour = local.hour
    if hour < 6:
        hour_band = "overnight_00_05"
    elif hour < 10:
        hour_band = "morning_peak_06_09"
    elif hour < 16:
        hour_band = "midday_10_15"
    elif hour < 20:
        hour_band = "evening_peak_16_19"
    else:
        hour_band = "night_20_23"

    pm25 = float(row["y_true"])
    change = pm25 - origin_pm25
    return {
        "grid": row["grid_point_code"],
        "hour_band": hour_band,
        "day_type": "weekend" if local.weekday() >= 5 else "weekday",
        "rain": "rain" if float(weather["rain"] or 0.0) > 0 else "no_rain",
        "wind": "high_ge_2ms" if float(weather["wind_speed"]) >= 2 else "low_lt_2ms",
        "pm25_level": (
            "low_lt_15" if pm25 < 15 else "moderate_15_35" if pm25 < 35 else "high_ge_35"
        ),
        "pm25_change": (
            "falling_le_minus_5"
            if change <= -5
            else "rising_ge_5"
            if change >= 5
            else "stable_abs_lt_5"
        ),
    }


def model_metrics(y_true: np.ndarray, predicted: np.ndarray) -> dict[str, float | None]:
    residual = y_true - predicted
    denominator = float(np.sum((y_true - np.mean(y_true)) ** 2))
    return {
        "mae": float(np.mean(np.abs(residual))),
        "rmse": float(np.sqrt(np.mean(residual**2))),
        "r2": None if denominator == 0 else 1.0 - float(np.sum(residual**2)) / denominator,
    }


def paired_metrics(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    y_true = np.asarray([row["y_true"] for row in pairs], dtype=np.float64)
    baseline = np.asarray([row["baseline_pred"] for row in pairs], dtype=np.float64)
    candidate = np.asarray([row["candidate_pred"] for row in pairs], dtype=np.float64)
    baseline_metrics = model_metrics(y_true, baseline)
    candidate_metrics = model_metrics(y_true, candidate)
    baseline_error = np.abs(y_true - baseline)
    candidate_error = np.abs(y_true - candidate)
    return {
        "sample_count": len(pairs),
        "baseline": baseline_metrics,
        "candidate": candidate_metrics,
        "mae_delta": candidate_metrics["mae"] - baseline_metrics["mae"],
        "rmse_delta": candidate_metrics["rmse"] - baseline_metrics["rmse"],
        "r2_delta": (
            None
            if candidate_metrics["r2"] is None or baseline_metrics["r2"] is None
            else candidate_metrics["r2"] - baseline_metrics["r2"]
        ),
        "candidate_error_win_rate": float(np.mean(candidate_error < baseline_error)),
        "candidate_error_tie_rate": float(np.mean(candidate_error == baseline_error)),
    }


def prediction_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["grid_point_code"],
        row["input_timestamp"],
        row["target_timestamp"],
        row["horizon_hours"],
    )


def load_weather(dataset_dir: Path) -> dict[tuple[str, datetime], dict[str, Any]]:
    rows = pq.read_table(
        dataset_dir / "weather.parquet",
        columns=["grid_point_code", "timestamp", "is_missing", "rain", "wind_speed"],
    ).to_pylist()
    return {
        (row["grid_point_code"], row["timestamp"]): row
        for row in rows
        if not row["is_missing"]
    }


def load_pairs(root: Path, horizon: int, weather: dict[tuple[str, datetime], dict[str, Any]]) -> list[dict[str, Any]]:
    combined: list[dict[str, Any]] = []
    for fold in FOLDS:
        directories = {
            model: root / f"m5.3-rolling-h{horizon}-{fold}-{model}"
            for model in (BASELINE, CANDIDATE)
        }
        for directory in directories.values():
            verify_checksums(directory)
        predictions = {
            model: {
                prediction_key(row): row
                for row in pq.read_table(
                    directory / "predictions.parquet",
                    filters=[("split", "=", "test")],
                ).to_pylist()
            }
            for model, directory in directories.items()
        }
        if predictions[BASELINE].keys() != predictions[CANDIDATE].keys():
            raise RuntimeError(f"paired prediction keys differ for h{horizon}/{fold}")
        for key, baseline in predictions[BASELINE].items():
            candidate = predictions[CANDIDATE][key]
            if baseline["y_true"] != candidate["y_true"]:
                raise RuntimeError(f"paired targets differ for h{horizon}/{fold}/{key}")
            context = weather.get((baseline["grid_point_code"], baseline["target_timestamp"]))
            if context is None:
                raise RuntimeError(f"weather context missing for h{horizon}/{fold}/{key}")
            row = {
                "fold": fold,
                "grid_point_code": baseline["grid_point_code"],
                "input_timestamp": baseline["input_timestamp"],
                "target_timestamp": baseline["target_timestamp"],
                "y_true": baseline["y_true"],
                "baseline_pred": baseline["y_pred"],
                "candidate_pred": candidate["y_pred"],
            }
            row.update(assign_slices(row, context, float(baseline["y_pred"])))
            combined.append(row)
    return combined


def slice_rows(pairs: list[dict[str, Any]], horizon: int) -> list[dict[str, Any]]:
    output = [
        {"horizon_hours": horizon, "dimension": "overall", "slice": "all", **paired_metrics(pairs)}
    ]
    for dimension in SLICE_DIMENSIONS:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in pairs:
            grouped[str(row[dimension])].append(row)
        output.extend(
            {
                "horizon_hours": horizon,
                "dimension": dimension,
                "slice": label,
                **paired_metrics(rows),
            }
            for label, rows in sorted(grouped.items())
        )
    return output


def flatten(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "horizon_hours": row["horizon_hours"],
        "dimension": row["dimension"],
        "slice": row["slice"],
        "sample_count": row["sample_count"],
        "baseline_mae": row["baseline"]["mae"],
        "candidate_mae": row["candidate"]["mae"],
        "mae_delta": row["mae_delta"],
        "baseline_rmse": row["baseline"]["rmse"],
        "candidate_rmse": row["candidate"]["rmse"],
        "rmse_delta": row["rmse_delta"],
        "baseline_r2": row["baseline"]["r2"],
        "candidate_r2": row["candidate"]["r2"],
        "r2_delta": row["r2_delta"],
        "candidate_error_win_rate": row["candidate_error_win_rate"],
        "candidate_error_tie_rate": row["candidate_error_tie_rate"],
    }


def main() -> int:
    args = parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"analysis already exists and is immutable: {args.output_dir}")
    weather = load_weather(args.dataset_dir)
    rows: list[dict[str, Any]] = []
    episodes: list[dict[str, Any]] = []
    for horizon in HORIZONS:
        pairs = load_pairs(args.experiments_root, horizon, weather)
        rows.extend(slice_rows(pairs, horizon))
        for row in pairs:
            baseline_error = abs(row["y_true"] - row["baseline_pred"])
            candidate_error = abs(row["y_true"] - row["candidate_pred"])
            episodes.append(
                {
                    "horizon_hours": horizon,
                    "fold": row["fold"],
                    "grid_point_code": row["grid_point_code"],
                    "target_timestamp": row["target_timestamp"].isoformat(),
                    "y_true": row["y_true"],
                    "baseline_pred": row["baseline_pred"],
                    "candidate_pred": row["candidate_pred"],
                    "baseline_absolute_error": baseline_error,
                    "candidate_absolute_error": candidate_error,
                    "absolute_error_delta": candidate_error - baseline_error,
                }
            )

    flattened = [flatten(row) for row in rows]
    args.output_dir.mkdir(parents=True)
    with (args.output_dir / "slice-metrics.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(flattened[0]))
        writer.writeheader()
        writer.writerows(flattened)
    canonical_json(
        args.output_dir / "slice-analysis.json",
        {
            "evaluation_id": "m5.3-error-slice-analysis-v1",
            "dataset_id": "green-aqi-v3",
            "baseline": BASELINE,
            "candidate": CANDIDATE,
            "slice_definitions": {
                "timezone": str(LOCAL_TIMEZONE),
                "wind_threshold_ms": 2,
                "pm25_bands_ugm3": [15, 35],
                "pm25_change_threshold_ugm3": 5,
                "rain_threshold": "rain > 0",
            },
            "rows": rows,
            "diagnostic_best_episodes": sorted(episodes, key=lambda row: row["absolute_error_delta"])[:20],
            "diagnostic_worst_episodes": sorted(episodes, key=lambda row: row["absolute_error_delta"], reverse=True)[:20],
        },
    )
    checksums = {
        path.name: sha256(path)
        for path in sorted(args.output_dir.iterdir())
        if path.name != "checksums.json"
    }
    canonical_json(args.output_dir / "checksums.json", checksums)
    print(json.dumps({"event": "m5.3_slice_analysis_completed", "rows": len(rows), "checksums": checksums}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
