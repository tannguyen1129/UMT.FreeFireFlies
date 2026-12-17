"""Precision of a 720-origin prospective window, from development loss differentials only.

d_t = mean over 25 points and h in {2,3} of |V3-B1-M3 - y| - |Persistence - y| at origin t.
SE of the window mean is the spread of circular 24h-block bootstrap means of 720 hours
drawn from each development panel. MDE uses one-sided 2.5% and 80% power.
"""

import json
import math
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "adaptive/results"
N, BLOCK, DRAWS = 720, 24, 10000
Z = 1.959964 + 0.841621


def series(name):
    t = pq.read_table(SRC / f"{name}_selector.parquet")
    col = {k: t[k].to_numpy().reshape(-1, 25, 3)[:, :, 1:] for k in ["y", "V3-B1-M3", "V3-Fallback"]}
    assert t["h"].to_pylist()[:3] == [1, 2, 3]
    e0 = np.abs(col["V3-Fallback"] - col["y"])
    d = (np.abs(col["V3-B1-M3"] - col["y"]) - e0).mean((1, 2))
    high = col["V3-Fallback"][:, :, 0] >= 35  # point-origin pairs, M0 is flat across h
    return d, e0.mean((1, 2)), int(high.sum()), int(high.any(1).sum())


def window_se(d, seed):
    rng = np.random.default_rng(seed)
    n = len(d)
    k = (N + BLOCK - 1) // BLOCK
    starts = rng.integers(n, size=(DRAWS, k))
    idx = ((starts[:, :, None] + np.arange(BLOCK)) % n).reshape(DRAWS, -1)[:, :N]
    return float(d[idx].mean(1).std(ddof=1))


def main():
    out = {}
    for seed, name in enumerate(["F", "R"], 20261217):
        d, e0, high_pairs, high_origins = series(name)
        se = window_se(d, seed)
        mae0 = float(e0.mean())
        effect = float(d.mean())
        out[name] = {
            "hours": len(d),
            "persistence_mae_23": mae0,
            "observed_delta": effect,
            "observed_gain_pct": -100 * effect / mae0,
            "lag1_autocorr": float(np.corrcoef(d[:-1], d[1:])[0, 1]),
            "se_720h": se,
            "mde_abs_80pct": Z * se,
            "mde_pct_of_persistence": 100 * Z * se / mae0,
            "p_point_gain_ge_1pct_if_effect_true": float(
                0.5 * (1 + math.erf(((-effect) - 0.01 * mae0) / se / np.sqrt(2)))
            ),
            "elevated_pairs": int(high_pairs),
            "elevated_origins": int(high_origins),
        }
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/mde.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
