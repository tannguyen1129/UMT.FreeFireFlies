#!/usr/bin/env python3
"""Create an immutable M5 ablation summary from completed experiment artifacts."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any


EXPERIMENTS = {
    "M0_pm25_only": "m5-ablation-m0-pm25",
    "M1_plus_weather": "m5-ablation-m1-weather",
    "M2_plus_temporal": "m5-ablation-m2-temporal",
    "M4_static_stgnn": "m4.4-static-stgnn-green-aqi-v1-h1",
    "M5_dynamic_stgnn": "m5-dynamic-stgnn-green-aqi-v1-h1",
}


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str]) -> int:
    root = Path(argv[0] if argv else "/experiments")
    destination = root / "m5-ablation-summary"
    if destination.exists():
        raise RuntimeError(f"summary already exists and is immutable: {destination}")
    variants: dict[str, Any] = {}
    for label, experiment_id in EXPERIMENTS.items():
        directory = root / experiment_id
        config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        metrics = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
        variants[label] = {
            "status": "completed",
            "experiment_id": experiment_id,
            "features": config.get("features"),
            "test": metrics["by_split"]["test"]["overall"],
        }
    variants["M3_plus_road_urban"] = {
        "status": "unavailable",
        "reason": "green-aqi-v1 contains no versioned road/urban context features",
    }
    order = [
        "M0_pm25_only",
        "M1_plus_weather",
        "M2_plus_temporal",
        "M3_plus_road_urban",
        "M4_static_stgnn",
        "M5_dynamic_stgnn",
    ]
    completed = [label for label in order if variants[label]["status"] == "completed"]
    deltas = {}
    for previous, current in zip(completed, completed[1:]):
        deltas[f"{previous}_to_{current}"] = {
            metric: variants[current]["test"][metric] - variants[previous]["test"][metric]
            for metric in ("mae", "rmse", "r2")
        }
    summary = {
        "dataset_id": "green-aqi-v1",
        "horizon_hours": 1,
        "protocol": {
            "split": "same chronological 70/15/15 target-timestamp split",
            "sequence_length_hours": 24,
            "seed": 42,
            "feature_ablation_control": "M0-M2 use the same static ST-GNN architecture and adjacency; only feature columns change",
            "graph_ablation_control": "M4 and M5 use the same features, architecture, split and optimization; adjacency is static versus wind-dynamic",
            "test_used_for_model_selection": False,
        },
        "variants": variants,
        "ordered_variants": order,
        "successive_deltas": deltas,
    }
    destination.mkdir()
    canonical_json(destination / "ablation-summary.json", summary)
    canonical_json(
        destination / "checksums.json",
        {"ablation-summary.json": sha256(destination / "ablation-summary.json")},
    )
    print(json.dumps({"event": "ablation_summary_created", "path": str(destination), "variants": order}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        print(json.dumps({"event": "ablation_summary_failed", "message": str(error)}), file=sys.stderr)
        raise SystemExit(1)
