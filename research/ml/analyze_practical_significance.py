#!/usr/bin/env python3
"""Practical significance of the v2 prospective result (protocols/practical-significance-plan.json).

Secondary, non-gating, descriptive. Translates forecasts and first-release outcomes into
air-quality categories (VN_AQI, Quyet dinh 1459/QD-TCMT; US EPA 2024 PM2.5 breakpoints) and
alert events, then compares persistence, raw dynamic and v2 on the v2 primary valid keys.
Refuses to run before the v2 evaluation exists. Written and tested on synthetic data only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from analyze_owm_revisions import load_first_release

PLAN_SHA256 = "a34b5882b9a11af82ecbeca2ab321183591f3426f89c1a3e1289fd06cdc66641"
EVALUATION_OPENS = datetime(2026, 12, 15, 3, tzinfo=timezone.utc)
ORIGIN_START = datetime(2026, 11, 17, tzinfo=timezone.utc)
ORIGIN_END = datetime(2026, 12, 15, tzinfo=timezone.utc)  # exclusive
MODELS = {"persistence": "persistence_prediction", "dynamic": "dynamic_prediction", "v2": "hybrid_prediction"}
COMPARISONS = (("v2", "persistence"), ("dynamic", "persistence"))
HORIZONS = (1, 2, 3)
BLOCK_HOURS, SAMPLES, SEED_BASE = 24, 10_000, 3042

# VN_AQI, Quyet dinh 1459/QD-TCMT (2019), Bang 2, PM2.5
VN_BREAKPOINTS = (0.0, 25.0, 50.0, 80.0, 150.0, 250.0, 350.0, 500.0)
VN_INDEX = (0, 50, 100, 150, 200, 300, 400, 500)
VN_CATEGORIES = ("tot", "trung_binh", "kem", "xau", "rat_xau", "nguy_hai")
# US EPA 2024 PM2.5 AQI breakpoints (upper bound of each category, truncated concentration)
EPA_UPPER = (9.0, 35.4, 55.4, 125.4, 225.4)
EPA_CATEGORIES = ("good", "moderate", "usg", "unhealthy", "very_unhealthy", "hazardous")
SCALES = {"vn_aqi": VN_CATEGORIES, "us_epa_2024": EPA_CATEGORIES}
EVENTS = {  # name: (scale, lowest category index that counts as an event)
    "epa_usg_or_worse": ("us_epa_2024", 2),
    "epa_unhealthy_or_worse": ("us_epa_2024", 3),
    "vn_kem_or_worse": ("vn_aqi", 2),
    "vn_xau_or_worse": ("vn_aqi", 3),
}


# ------------------------------------------------------------------ categories

def vn_aqi(concentration: float) -> int:
    """Hourly VN_AQI of a PM2.5 value (linear interpolation, rounded half up, capped at 500)."""
    c = max(float(concentration), 0.0)
    if c >= VN_BREAKPOINTS[-1]:
        return VN_INDEX[-1]
    for i in range(len(VN_BREAKPOINTS) - 1):
        low, high = VN_BREAKPOINTS[i], VN_BREAKPOINTS[i + 1]
        if low <= c <= high:
            value = VN_INDEX[i] + (VN_INDEX[i + 1] - VN_INDEX[i]) * (c - low) / (high - low)
            return int(math.floor(value + 0.5))
    raise AssertionError("unreachable")


def vn_category(concentration: float) -> int:
    aqi = vn_aqi(concentration)
    for index, upper in enumerate((50, 100, 150, 200, 300)):
        if aqi <= upper:
            return index
    return 5


def epa_category(concentration: float) -> int:
    truncated = math.floor(round(max(float(concentration), 0.0) * 10, 6)) / 10
    for index, upper in enumerate(EPA_UPPER):
        if truncated <= upper:
            return index
    return 5


CATEGORIZE = {"vn_aqi": vn_category, "us_epa_2024": epa_category}


# ------------------------------------------------------------------ analysis

def block_indices(n: int, seed: int, samples: int = SAMPLES, block: int = BLOCK_HOURS) -> np.ndarray:
    """Circular moving block bootstrap index matrix (samples x n), as in block_bootstrap.py."""
    length = max(1, min(block, n))
    blocks = math.ceil(n / length)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(samples, blocks))
    return ((starts[:, :, None] + np.arange(length)[None, None, :]) % n).reshape(samples, blocks * length)[:, :n]


def ratio(numerator: float, denominator: float) -> float | None:
    return None if denominator == 0 else float(numerator / denominator)


def event_scores(hits: float, misses: float, false_alarms: float) -> dict[str, float | None]:
    return {"pod": ratio(hits, hits + misses), "far": ratio(false_alarms, hits + false_alarms),
            "csi": ratio(hits, hits + misses + false_alarms)}


def analyze_horizon(rows: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    """rows: dicts with target (datetime), y (float) and one prediction per model."""
    timestamps = sorted({row["target"] for row in rows})
    t_index = {t: i for i, t in enumerate(timestamps)}
    n_t = len(timestamps)
    result: dict[str, Any] = {"keys": len(rows), "target_timestamps": n_t, "scales": {}, "events": {}, "comparisons": {}}
    # per-timestamp counts for the bootstrap
    correct = {(s, m): np.zeros(n_t) for s in SCALES for m in MODELS}
    counts = np.zeros(n_t)
    event_counts = {(e, m, k): np.zeros(n_t) for e in EVENTS for m in MODELS for k in ("hit", "miss", "fa")}

    categories = {s: [(CATEGORIZE[s](row["y"]), {m: CATEGORIZE[s](row[m]) for m in MODELS}) for row in rows] for s in SCALES}
    for i, row in enumerate(rows):
        t = t_index[row["target"]]
        counts[t] += 1
        for s in SCALES:
            observed, forecast = categories[s][i]
            for m in MODELS:
                correct[(s, m)][t] += forecast[m] == observed
        for e, (s, lowest) in EVENTS.items():
            observed, forecast = categories[s][i]
            for m in MODELS:
                o, f = observed >= lowest, forecast[m] >= lowest
                if o and f:
                    event_counts[(e, m, "hit")][t] += 1
                elif o:
                    event_counts[(e, m, "miss")][t] += 1
                elif f:
                    event_counts[(e, m, "fa")][t] += 1

    for s, names in SCALES.items():
        entry: dict[str, Any] = {}
        for m in MODELS:
            matrix = np.zeros((6, 6), dtype=int)
            for observed, forecast in categories[s]:
                matrix[observed, forecast[m]] += 1
            n = int(matrix.sum())
            within_one = sum(int(matrix[o, f]) for o in range(6) for f in range(6) if abs(o - f) <= 1)
            entry[m] = {"accuracy": ratio(np.trace(matrix), n), "within_one_accuracy": ratio(within_one, n),
                        "confusion_rows_observed_cols_forecast": {"categories": list(names), "counts": matrix.tolist()}}
        result["scales"][s] = entry

    for e in EVENTS:
        entry = {}
        for m in MODELS:
            hits, misses, fas = (float(event_counts[(e, m, k)].sum()) for k in ("hit", "miss", "fa"))
            entry[m] = {"observed_events": int(hits + misses), "hits": int(hits), "misses": int(misses),
                        "false_alarms": int(fas), "correct_negatives": int(len(rows) - hits - misses - fas),
                        **event_scores(hits, misses, fas)}
        result["events"][e] = entry

    if n_t:
        index = block_indices(n_t, SEED_BASE + horizon)
        for better, base in COMPARISONS:
            name = f"{better}_minus_{base}"
            comparison: dict[str, Any] = {}
            for s in SCALES:
                point = ratio(correct[(s, better)].sum(), counts.sum()) - ratio(correct[(s, base)].sum(), counts.sum())
                draws = (correct[(s, better)][index].sum(1) - correct[(s, base)][index].sum(1)) / counts[index].sum(1)
                comparison[f"{s}_accuracy"] = {"difference": point, "ci95_block24h": [float(x) for x in np.percentile(draws, [2.5, 97.5])]}
            for e in EVENTS:
                def csi_of(model: str, idx: np.ndarray | None = None):
                    h, mi, f = (event_counts[(e, model, k)] if idx is None else event_counts[(e, model, k)][idx] for k in ("hit", "miss", "fa"))
                    if idx is None:
                        return ratio(h.sum(), h.sum() + mi.sum() + f.sum())
                    denominator = h.sum(1) + mi.sum(1) + f.sum(1)
                    with np.errstate(invalid="ignore", divide="ignore"):
                        return np.where(denominator > 0, h.sum(1) / np.where(denominator > 0, denominator, 1), np.nan)
                a, b = csi_of(better), csi_of(base)
                draws = csi_of(better, index) - csi_of(base, index)
                draws = draws[~np.isnan(draws)]
                comparison[f"{e}_csi"] = {
                    "difference": None if a is None or b is None else a - b,
                    "ci95_block24h": None if draws.size == 0 else [float(x) for x in np.percentile(draws, [2.5, 97.5])],
                    "bootstrap_draws_with_defined_csi": int(draws.size),
                }
            result["comparisons"][name] = comparison
    return result


def valid_rows(predictions: Iterable[dict[str, Any]], outcomes: dict[tuple[str, datetime], float]) -> dict[int, list[dict[str, Any]]]:
    """v2 primary valid keys: every comparator finite and the first-release outcome present."""
    by_horizon: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        values = {m: row.get(field) for m, field in MODELS.items()}
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values.values()):
            continue
        target = datetime.fromisoformat(row["target_timestamp"]).astimezone(timezone.utc)
        y = outcomes.get((row["grid_point_code"], target))
        if y is None:
            continue
        by_horizon[int(row["horizon_hours"])].append({"target": target, "y": y, **values})
    return by_horizon


def analyze(predictions: Iterable[dict[str, Any]], outcomes: dict[tuple[str, datetime], float]) -> dict[str, Any]:
    rows = valid_rows(predictions, outcomes)
    return {str(h): analyze_horizon(rows.get(h, []), h) for h in HORIZONS}


# ------------------------------------------------------------------ CLI with guards

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_ready(now: datetime, evaluation_dir: Path, fr_metadata: dict[str, Any]) -> str:
    if now < EVALUATION_OPENS:
        raise RuntimeError(f"practical-significance analysis is blinded until {EVALUATION_OPENS.isoformat()}")
    evaluation = evaluation_dir / "evaluation.json"
    if not evaluation.is_file():
        raise RuntimeError("v2 evaluation.json not found: run the v2 evaluation first")
    checksums = json.loads((evaluation_dir / "checksums.json").read_text(encoding="utf-8"))
    if checksums.get("evaluation.json") != sha256(evaluation):
        raise RuntimeError("v2 evaluation.json checksum mismatch")
    used = json.loads(evaluation.read_text(encoding="utf-8"))["primary_outcome"]["dataset_checksums_sha256"]
    if used != fr_metadata["checksums_sha256"]:
        raise RuntimeError("first-release snapshot differs from the one the v2 evaluation used")
    return sha256(evaluation)


def load_predictions(forecasts_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in sorted(forecasts_dir.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        origin = datetime.fromisoformat(record["forecast_origin"]).astimezone(timezone.utc)
        if ORIGIN_START <= origin < ORIGIN_END:
            rows.extend(record["predictions"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent
    parser.add_argument("--plan", type=Path, default=here / "protocols/practical-significance-plan.json")
    parser.add_argument("--first-release-dir", type=Path, required=True)
    parser.add_argument("--v2-evaluation-dir", type=Path, required=True)
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins-v2"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"result already exists and is one-shot: {args.output_dir}")
    if sha256(args.plan) != PLAN_SHA256:
        raise RuntimeError("practical-significance plan differs from the registered version")
    outcomes, fr_metadata = load_first_release(args.first_release_dir)
    evaluation_sha = check_ready(datetime.now(timezone.utc), args.v2_evaluation_dir, fr_metadata)
    result = {"horizons": analyze(load_predictions(args.forecasts_dir), outcomes)}
    result["provenance"] = {
        "plan_sha256": PLAN_SHA256, "script_sha256": sha256(Path(__file__)),
        "first_release_checksums_sha256": fr_metadata["checksums_sha256"],
        "v2_evaluation_json_sha256": evaluation_sha, "git_commit": args.git_commit,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    args.output_dir.mkdir(parents=True)
    output = args.output_dir / "practical-significance.json"
    output.write_text(json.dumps(result, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    (args.output_dir / "checksums.json").write_text(json.dumps({output.name: sha256(output)}) + "\n", encoding="utf-8")
    print(json.dumps({"event": "practical_significance_completed", "output": str(output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
