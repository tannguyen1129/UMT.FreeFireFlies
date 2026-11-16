#!/usr/bin/env python3
"""One-shot prospective evaluation of safe-selector v2 (protocols/safe-selector-v2-prospective.json).

Gates are scored on the primary first-release outcome snapshot (freeze_first_release.py).
An optional revised-history snapshot (dataset-builder, v1 outcome definition) is scored
as a secondary, non-gating result. Reuses the v1 evaluator's loaders, metrics and gates;
only the selector replay and the high-PM2.5 gate differ (as in the v2 hold-out).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from evaluate_safe_selector import (
    COMPARATORS, PREDICTION_FIELD, canonical_json, evaluate_horizon, finite, gates,
    load_forecasts, load_json, replay_selector, sha256, utc,
)
from prospective_forecast import SELECTOR_ID, select_v2, verify_model_artifacts

PROTOCOL_SHA256 = "43181a51219c8d3cd3f7f82dc0b055aefcd988434c2169224d9aa74852878535"
HORIZONS = (1, 2, 3)


def load_outcomes(dataset_dir: Path, dataset_id: str, first_target: datetime, last_target: datetime) -> tuple[dict, dict]:
    metadata = load_json(dataset_dir / "metadata.json")
    if metadata["dataset_id"] != dataset_id:
        raise RuntimeError(f"expected {dataset_id}, found {metadata['dataset_id']}")
    for filename, digest in metadata["checksums_sha256"].items():
        if sha256(dataset_dir / filename) != digest:
            raise RuntimeError(f"dataset checksum mismatch: {dataset_id}/{filename}")
    if utc(metadata["start_time"]) > first_target or utc(metadata["end_time"]) <= last_target:
        raise RuntimeError(f"{dataset_id} does not cover every target timestamp")
    outcomes = {}
    for row in pq.read_table(dataset_dir / "air_quality.parquet", columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"]).to_pylist():
        if not row["is_missing"] and finite(row["pm2_5"]):
            outcomes[(row["grid_point_code"], row["timestamp"].astimezone(timezone.utc))] = float(row["pm2_5"])
    return outcomes, metadata


def replay_v2(row: dict[str, Any]) -> bool:
    if row["_status"] == "degraded":  # dynamic unavailable: the runner's v1 fallback emits persistence
        return replay_selector(row, {})
    value, model, reason = select_v2(row["horizon_hours"], row["persistence_prediction"], row["dynamic_prediction"])
    return (value, model, reason) == (row["hybrid_prediction"], row["selected_model"], row["primary_reason"])


def score(rows: list[dict[str, Any]], outcomes: dict, blocks: list, grids: list[str]) -> dict[int, dict[str, Any]]:
    scored_rows = []
    for row in rows:
        y = outcomes.get((row["grid_point_code"], utc(row["target_timestamp"])))
        if y is not None and all(finite(row[PREDICTION_FIELD[name]]) for name in COMPARATORS):
            scored_rows.append({**row, "y_true": y})
    return {h: evaluate_horizon(h, [r for r in scored_rows if r["horizon_hours"] == h], {"weekly_blocks": blocks}, grids) for h in HORIZONS}


def evaluate(*, protocol_path: Path, model_manifest_path: Path, model_root: Path, forecasts_dir: Path,
             primary_dir: Path, secondary_dir: Path | None, now: datetime,
             protocol_sha256: str = PROTOCOL_SHA256) -> dict[str, Any]:
    if sha256(protocol_path) != protocol_sha256:
        raise RuntimeError("protocol checksum differs from the registered value")
    protocol = load_json(protocol_path)
    window = protocol["future_window"]
    if now < utc(window["evaluation_opens"]):
        raise RuntimeError(f"evaluation is embargoed until {window['evaluation_opens']}")
    model_sha = sha256(model_manifest_path)
    if model_sha != protocol["models"]["model_manifest_sha256"]:
        raise RuntimeError("model manifest checksum mismatch")
    model_manifest = load_json(model_manifest_path)
    verify_model_artifacts(model_root, model_manifest)

    frozen = {"checksums_sha256": {"model_manifest": model_sha, "selector_manifest": model_manifest["selector_manifest_sha256"]}}
    rows, integrity = load_forecasts(forecasts_dir, window, frozen)
    problems = Counter(integrity["integrity_problems"])
    for path in sorted(forecasts_dir.glob("*.json")):
        if load_json(path).get("selector_id") != SELECTOR_ID:
            problems["selector_id_mismatch"] += 1
    integrity["integrity_problems"] = dict(problems)
    integrity["selector_replay_mismatches"] = sum(not replay_v2(row) for row in rows)

    first_target = utc(window["origin_start_inclusive"]) + timedelta(hours=1)
    last_target = utc(window["origin_end_exclusive"]) + timedelta(hours=2)
    primary, primary_meta = load_outcomes(primary_dir, protocol["outcomes"]["primary_dataset_id"], first_target, last_target)
    grids = sorted({row["grid_point_code"] for row in rows})
    horizons = score(rows, primary, protocol["blocks"], grids)

    h1 = [row for row in rows if row["horizon_hours"] == 1]
    h1_equal = bool(h1) and all(json.dumps(r["hybrid_prediction"]) == json.dumps(r["persistence_prediction"]) for r in h1)
    result_gates = gates(horizons, h1_equal, integrity)
    # Same thresholds as v1 (>= 3 of 4 weeks, >= 13 of 25 grids); renamed to the protocol's gate id.
    result_gates["h2_h3_block_and_grid_majority"] = result_gates.pop("h2_h3_weekly_and_grid_majority")
    # v2 uses dynamic on the high slice, so v1's "lower than dynamic" clause is replaced (as in the hold-out).
    result_gates["high_origin_pm25_safety"] = {"passed": all(
        horizons[h]["high_origin_pm25_slice"]["hybrid"]["n"] > 0
        and horizons[h]["high_origin_pm25_slice"]["hybrid"]["mae"] <= horizons[h]["high_origin_pm25_slice"]["persistence"]["mae"]
        for h in (2, 3))}

    secondary = None
    if secondary_dir is not None:
        revised, revised_meta = load_outcomes(secondary_dir, protocol["outcomes"]["secondary_dataset_id"], first_target, last_target)
        secondary = {"dataset_checksums_sha256": revised_meta["checksums_sha256"],
                     "horizons": {str(h): v for h, v in score(rows, revised, protocol["blocks"], grids).items()}}

    return {
        "evaluation_id": "safe-selector-v2-prospective-evaluation",
        "protocol_sha256": protocol_sha256,
        "model_manifest_sha256": model_sha,
        "future_window": window,
        "integrity": integrity,
        "prediction_rows": len(rows),
        "primary_outcome": {"dataset_id": primary_meta["dataset_id"], "dataset_checksums_sha256": primary_meta["checksums_sha256"],
                            "missing_data_statistics": primary_meta["missing_data_statistics"]},
        "reason_counts": {f"h{h}:{r}": n for (h, r), n in sorted(Counter((row["horizon_hours"], row["primary_reason"]) for row in rows).items())},
        "horizons": {str(h): v for h, v in horizons.items()},
        "gates": result_gates,
        "supported": all(g["passed"] for g in result_gates.values()),
        "secondary_revised_history_non_gating": secondary,
        "failure_policy": protocol["failure_policy"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=Path("/app/protocols/safe-selector-v2-prospective.json"))
    parser.add_argument("--model-manifest", type=Path, default=Path("/experiments/safe-selector-v1/model-manifest.json"))
    parser.add_argument("--model-root", type=Path, default=Path("/experiments"))
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins-v2"))
    parser.add_argument("--primary-dataset-dir", type=Path, required=True)
    parser.add_argument("--secondary-dataset-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"result already exists and is one-shot: {args.output_dir}")
    result = evaluate(protocol_path=args.protocol, model_manifest_path=args.model_manifest, model_root=args.model_root,
                      forecasts_dir=args.forecasts_dir, primary_dir=args.primary_dataset_dir,
                      secondary_dir=args.secondary_dataset_dir, now=datetime.now(timezone.utc))
    result["git_commit"] = args.git_commit
    result["evaluator_sha256"] = sha256(Path(__file__))
    result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    args.output_dir.mkdir(parents=True)
    canonical_json(args.output_dir / "evaluation.json", result)
    canonical_json(args.output_dir / "checksums.json", {"evaluation.json": sha256(args.output_dir / "evaluation.json")})
    print(json.dumps({"supported": result["supported"], "gates": result["gates"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
