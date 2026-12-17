"""Refit one local development candidate, independently matching Phase 3 LightGBM."""

import os

os.environ["OMP_NUM_THREADS"] = "1"
import json
import sys
from pathlib import Path

import numpy as np
import torch  # noqa: F401 - load the pinned CPU OpenMP runtime before LightGBM

# isort: split
import lightgbm as lgb

from experiment import HERE, SRC, sha
from selector import predict

sys.path[:0] = [str(HERE.parent), str(HERE.parent / "benchmark")]
from data import coords, live, nodes
from pipeline.events import FIELDS, stamp, utc

PARAMS = {
    "objective": "regression_l1",
    "num_leaves": 15,
    "min_data_in_leaf": 60,
    "learning_rate": 0.05,
    "verbosity": -1,
    "num_threads": 1,
    "deterministic": True,
    "force_col_wise": True,
    "seed": 42,
}
COLS = [
    "pm2_5",
    "wind_speed",
    "wind_direction",
    "hour_sin",
    "hour_cos",
    "day_sin",
    "day_cos",
    "latitude",
    "longitude",
]


def encode(x, idx, mean, std):
    z = ((x - mean) / std).astype("f")
    lag = z[idx[:, None] - np.arange(24), :, 0].transpose(0, 2, 1)
    return np.concatenate([lag, z[idx, :, 1:]], axis=2).reshape(-1, 32)


def train(x, y, stop):
    idx = np.arange(23, stop - 3)
    mean = x[: stop - 3].mean((0, 1))
    std = x[: stop - 3].std((0, 1)).clip(0.00001)
    xt = encode(x, idx, mean, std)
    trees = []
    for h in (2, 3):
        residual = (y[idx + h] - x[idx, :, 0]).ravel()
        trees.append(
            lgb.train(PARAMS, lgb.Dataset(xt, label=residual), num_boost_round=80)
        )
    return trees, mean, std


def build(folder):
    cfg = json.loads((folder / "candidate.json").read_text())
    if cfg["model"] != "V3-B1-M3" or cfg["selector"] != sha(HERE / "selector.py"):
        raise ValueError("unexpected selection or selector drift")
    times, v, y, _, meta = live()
    expected = json.loads((SRC / "F.json").read_text())
    if any(expected[k] != val for k, val in meta.items()):
        raise ValueError("F source drift")
    from run import design

    x, _, _ = design(times[:672], v[:672])
    # Match the existing first validation block before refitting.
    import pyarrow.parquet as pq

    trees, mean, std = train(x, y, 168)
    idx = np.arange(168, 336)
    xv = encode(x, idx, mean, std)
    true = pq.read_table(SRC / "F1.parquet")["M3"].to_numpy().reshape(-1, 25, 3)
    for j, tree in enumerate(trees):
        p = np.maximum(
            0, x[idx, :, 0] + tree.predict(xv, num_threads=1).reshape(-1, 25)
        )
        np.testing.assert_allclose(p, true[:, :, j + 1], rtol=0, atol=1e-10)
    trees, mean, std = train(x, y, 672)
    for i, model in enumerate(trees, 2):
        model.save_model(str(folder / f"m3_h{i}.txt"))
    files = ["candidate.json", "weights.json", "m3_h2.txt", "m3_h3.txt"]
    spec = {
        "model": cfg["model"],
        "stage": "development",
        "training_origins": 646,
        "training_start": stamp(times[23]),
        "last_training_target": stamp(times[671]),
        "forecast_valid_from": stamp(times[672]),
        "columns": COLS,
        "nodes": nodes,
        "coords": [coords[n] for n in nodes],
        "mean": mean.tolist(),
        "std": std.tolist(),
        "params": PARAMS,
        "rounds": 80,
        "source": meta,
        "hashes": {f: sha(folder / f) for f in files},
        "runtime": sha(HERE / "bundle.py"),
    }
    (folder / "bundle.json").write_text(json.dumps(spec, indent=2) + "\n")
    print("LightGBM replay F1 verified. Refit complete.")


class Candidate:
    def __init__(self, folder):
        self.spec = json.loads((folder / "bundle.json").read_text())
        if self.spec["runtime"] != sha(HERE / "bundle.py") or any(
            sha(folder / k) != v for k, v in self.spec["hashes"].items()
        ):
            raise ValueError("bundle integrity")
        self.cfg = json.loads((folder / "candidate.json").read_text())
        if (
            self.cfg["selector"] != sha(HERE / "selector.py")
            or self.spec["columns"] != COLS
        ):
            raise ValueError("selector or schema drift")
        self.trees = [
            lgb.Booster(model_file=str(folder / f"m3_h{h}.txt")) for h in (2, 3)
        ]

    def forecast(self, record):
        """Require trusted Phase 2 build() output. No weather substitutions."""
        origin = utc(record["origin"])
        if (
            origin < utc(self.spec["forecast_valid_from"])
            or utc(record["cutoff"]) != origin
        ):
            raise ValueError("outside time contract")
        if record["nodes"] != self.spec["nodes"] or record["fields"] != FIELDS:
            raise ValueError("schema mismatch")
        hist = np.asarray(record["history"], float)
        if hist.shape != (24, 25, len(FIELDS)):
            raise ValueError("window mismatch")
        x = hist[:, :, [FIELDS.index(k) for k in COLS]]
        if not np.allclose(x[-1, :, -2:], self.spec["coords"], rtol=0, atol=1e-6):
            raise ValueError("grid mismatch")
        p = np.repeat(x[-1, :, 0, None], 3, 1)
        if np.any(p < 0) or not np.isfinite(p).all():
            raise ValueError("invalid current AQ")
        good = (
            np.isfinite(x[:, :, 0]).all(0)
            & (x[:, :, 0] >= 0).all(0)
            & np.isfinite(x[-1]).all(1)
            & (x[-1, :, 1] >= 0)
            & (x[-1, :, 2] >= 0)
            & (x[-1, :, 2] <= 360)
        )
        m = np.full_like(p, np.nan)
        if good.any():
            xv = encode(
                x,
                np.array([23]),
                np.array(self.spec["mean"]),
                np.array(self.spec["std"]),
            )[good]
            for h, tree in enumerate(self.trees, 1):
                m[good, h] = np.maximum(0, p[good, h] + tree.predict(xv, num_threads=1))
        return predict(self.cfg, p, m)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
