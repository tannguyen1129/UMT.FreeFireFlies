"""Secondary, NON-GATING sensitivity analysis for the v2 prospective confirmation.

The registered CI gate resamples per-target-timestamp MAE deltas independently
(iid percentile bootstrap). Consecutive hours are autocorrelated, so that CI can
be too narrow. This module reports the same statistic with a circular moving
block bootstrap over the time-ordered series (Kuensch 1989; Politis & Romano
1992), block lengths fixed in advance: 24 h (primary sensitivity), 12 h and 48 h.

Added by the lock addendum on 2026-11-17, before the evaluation opened. It never
changes a gate; it is always reported next to the gated iid CI.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any, Callable

import numpy as np

BLOCK_LENGTHS_HOURS = (24, 12, 48)
SAMPLES = 10_000
SEED_BASE = 1042  # distinct from the gated iid bootstrap (42 + horizon)


def timestamp_deltas(rows: list[dict[str, Any]], to_utc: Callable[[str], datetime]) -> np.ndarray:
    """Mean |v2 - y| - |persistence - y| per target timestamp, in time order (as the gated CI)."""
    deltas: dict[datetime, list[float]] = defaultdict(list)
    for row in rows:
        deltas[to_utc(row["target_timestamp"])].append(
            abs(row["hybrid_prediction"] - row["y_true"]) - abs(row["persistence_prediction"] - row["y_true"])
        )
    return np.asarray([np.mean(values) for _, values in sorted(deltas.items())], dtype=float)


def moving_block_bootstrap_ci(
    values: np.ndarray, block_length: int, seed: int, samples: int = SAMPLES
) -> tuple[float, float] | None:
    """95% percentile CI of the mean with a circular moving block bootstrap."""
    n = len(values)
    if n == 0:
        return None
    length = max(1, min(block_length, n))
    blocks = math.ceil(n / length)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(samples, blocks))
    index = (starts[:, :, None] + np.arange(length)[None, None, :]) % n
    means = values[index.reshape(samples, blocks * length)[:, :n]].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(low), float(high)


def block_bootstrap_report(rows: list[dict[str, Any]], horizon: int, to_utc: Callable[[str], datetime]) -> dict[str, Any]:
    series = timestamp_deltas(rows, to_utc)
    result: dict[str, Any] = {
        "statistic": "mean per-target-timestamp MAE delta (v2 - persistence), same series as the gated CI",
        "target_timestamps": int(len(series)),
        "mean_delta": None if len(series) == 0 else float(series.mean()),
        "samples": SAMPLES,
        "seed": SEED_BASE + horizon,
        "ci95_by_block_length_hours": {},
    }
    for length in BLOCK_LENGTHS_HOURS:
        ci = moving_block_bootstrap_ci(series, length, seed=SEED_BASE + horizon)
        result["ci95_by_block_length_hours"][str(length)] = None if ci is None else {
            "low": ci[0], "high": ci[1], "entirely_below_zero": ci[1] < 0,
        }
    return result
