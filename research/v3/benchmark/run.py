"""Run both development panels. All origins share the same 24-hour window."""

import os

for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[key] = "1"
import json
import resource
import sys
from time import perf_counter as timer

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch

# isort: split
import lightgbm as lgb

from data import HERE, coords, digest, live, nodes, official, repo, retro

# isort: split
from prospective_forecast import verify_model_artifacts
from run_dynamic_stgnn import DynamicSTGNN, base_edge_mask, dynamic_adjacency
from run_static_stgnn import build_adjacency
from sklearn.linear_model import Ridge
from torch import nn

SEED = 42
EPOCHS = 6
torch.set_num_threads(1)
torch.use_deterministic_algorithms(True)


def split(n, days):
    # Exclude any training row whose last target reaches the next validation origin.
    width = days * 24
    for start in range(n - 3 * width, n, width):
        tr = np.arange(23, start - 3)
        val = np.arange(start, start + width)
        assert tr[-1] + 3 < val[0]
        yield tr, val


def gate(p, d):
    return np.where((p >= 35) & (np.arange(3) > 0), d, p)


def design(times, v):
    hours = np.array([[t.hour / 24, t.weekday() / 7] for t in times]) * 2 * np.pi
    clock = np.stack([np.sin(hours), np.cos(hours)], -1).reshape(len(times), 1, 4)
    x = np.concatenate(
        [
            v,
            np.broadcast_to(clock, (len(times), 25, 4)),
            np.broadcast_to(np.array([coords[g] for g in nodes]), (len(times), 25, 2)),
        ],
        2,
    )
    _, edges = build_adjacency(nodes, coords)
    mask = base_edge_mask(nodes, edges)
    static = mask + np.eye(25)
    static = static / static.sum(1, keepdims=True)
    if v.shape[2] == 3:
        # Place wind channels in the exact legacy order for adjacency only.
        wind = np.zeros((len(v), 25, 8))
        wind[:, :, 4:6] = v[:, :, 1:3]
    else:
        wind = v
    dynamic = np.asarray(dynamic_adjacency(wind, nodes, coords, mask), np.float32)
    assert np.allclose(dynamic.sum(-1), 1)
    return x, static.astype("f"), dynamic


class GraphGRU(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.gru = nn.GRU(2 * width, 16, batch_first=True)
        self.head = nn.Linear(16, 3)

    def forward(self, x, a):
        msg = a @ x if a is not None else torch.zeros_like(x)
        seq = torch.cat([x, msg], -1).transpose(1, 2).reshape(-1, 24, 2 * x.shape[-1])
        return self.head(self.gru(seq)[1][-1]).view(-1, 25, 3)


def neural(x, a, y, tr, va, baseline, direct):
    torch.manual_seed(SEED)
    model = GraphGRU(x.shape[-1])
    opt = torch.optim.Adam(model.parameters(), lr=0.004)
    target = y if direct else y - baseline
    mean = target[tr].mean((0, 1))
    sd = target[tr].std((0, 1)).clip(0.00001)
    z = torch.tensor((target - mean) / sd, dtype=torch.float32)
    xt = torch.from_numpy(x)
    adj = torch.from_numpy(a) if a is not None else None

    def predict(idx):
        win = idx[:, None] + np.arange(-23, 1)
        return model(xt[win], adj[win] if a is not None and a.ndim == 3 else adj)

    for _ in range(EPOCHS):
        for batch in torch.randperm(len(tr)).split(64):
            idx = tr[batch.numpy()]
            opt.zero_grad()
            loss = nn.functional.l1_loss(predict(idx), z[idx])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
    model.eval()
    with torch.inference_mode():
        t = timer()
        pred = (
            np.concatenate(
                [predict(va[i : i + 32]).numpy() for i in range(0, len(va), 32)]
            )
            * sd
            + mean
        )
        if not direct:
            pred += baseline[va]
        return pred, timer() - t, sum(p.numel() for p in model.parameters())


def frozen(x, adj, va):
    root = repo / "experiments"
    path = root / "safe-selector-v1/model-manifest.json"
    assert digest(path) == official("prospective")["model_manifest_sha256"]
    manifest = json.loads(path.read_text())
    verify_model_artifacts(root, manifest)
    pred = []
    elapsed = 0
    with torch.inference_mode():
        for h in ("1", "2", "3"):
            p = root / manifest["models"][h]["experiment_id"]
            sc = json.loads((p / "scaler.json").read_text())
            model = DynamicSTGNN(14)
            model.load_state_dict(
                torch.load(p / "model.pt", map_location="cpu", weights_only=True)
            )
            model.eval()
            t = timer()
            scaled = ((x.astype("f") - sc["feature_mean"]) / sc["feature_std"]).astype(
                "f"
            )
            out = []
            for i in range(0, len(va), 16):
                window = va[i : i + 16, None] + np.arange(-23, 1)
                out.append(
                    model(
                        torch.from_numpy(scaled[window]), torch.from_numpy(adj[window])
                    ).numpy()
                )
            pred.append(
                x[va, :, 0] + np.concatenate(out) * sc["target_std"] + sc["target_mean"]
            )
            elapsed += timer() - t
    return np.maximum(0, np.stack(pred, -1)), elapsed


def panel(name, output):
    t0 = timer()
    times, v, targets, archive, meta = (retro if name == "R" else live)()
    n = len(times) - 3
    x, static, dyn = design(times[:n], v[:n])
    y = np.stack([targets[h : h + n] for h in (1, 2, 3)], -1)
    p = x[:, :, 0, None]
    assert np.isfinite(x).all() and np.isfinite(y[23:]).all()
    runs = []
    for fold, (tr, va) in enumerate(split(n, 14 if name == "R" else 7), 1):
        print(name, fold, len(tr), len(va), flush=True)
        costs = {}
        predictions = {}

        def put(
            k, a, sec, fit=0, size=None, va=va, predictions=predictions, costs=costs
        ):
            assert a.shape == y[va].shape and np.isfinite(a).all()
            predictions[k] = np.maximum(0, a)
            costs[k] = {
                "fit_s": fit,
                "ms_per_origin": None if sec is None else sec * 1000 / len(va),
                "parameters": size,
            }

        t = timer()
        base = np.repeat(p[va], 3, axis=2)
        put("M0", base, timer() - t)
        t = timer()
        seasonal = np.stack([p[va + h - 24, :, 0] for h in (1, 2, 3)], -1)
        put("M1", seasonal, timer() - t)
        train = x[: tr[-1] + 1]
        z = ((x - train.mean((0, 1))) / train.std((0, 1)).clip(0.00001)).astype("f")
        # Lagged PM plus all other contemporaneous channels.
        tab = np.concatenate(
            [
                np.stack(
                    [
                        z[:, :, 0].take(np.maximum(np.arange(n) - i, 0), axis=0)
                        for i in range(24)
                    ],
                    2,
                ),
                z[:, :, 1:],
            ],
            2,
        )
        xt = tab[tr].reshape(-1, tab.shape[-1])
        xv = tab[va].reshape(-1, tab.shape[-1])
        residual = (y[tr] - p[tr]).reshape(-1, 3)
        t = timer()
        ridge = Ridge(alpha=10).fit(xt, residual)
        start = timer()
        out = ridge.predict(xv).reshape(base.shape) + base
        put("M2", out, timer() - start, start - t)
        t = timer()
        trees = [
            lgb.train(
                {
                    "objective": "regression_l1",
                    "num_leaves": 15,
                    "min_data_in_leaf": 60,
                    "learning_rate": 0.05,
                    "verbosity": -1,
                    "num_threads": 1,
                    "deterministic": True,
                    "force_col_wise": True,
                    "seed": SEED,
                },
                lgb.Dataset(xt, label=residual[:, j]),
                num_boost_round=80,
            )
            for j in range(3)
        ]
        start = timer()
        out = (
            np.stack([m.predict(xv, num_threads=1) for m in trees], 1).reshape(
                base.shape
            )
            + base
        )
        put("M3", out, timer() - start, start - t)
        for model, a in [("M4", None), ("M5", static), ("M6", dyn), ("M6_direct", dyn)]:
            t = timer()
            out, sec, size = neural(z, a, y, tr, va, p, model == "M6_direct")
            put(model, out, sec, timer() - t - sec, size)
            print(model, round(timer() - t, 2), flush=True)
        t = timer()
        gated = gate(base, predictions["M6"])
        put(
            "M6_gate",
            gated,
            timer() - t + costs["M6"]["ms_per_origin"] * len(va) / 1000,
            costs["M6"]["fit_s"],
        )
        if archive is not None:
            a, d, s = archive[va].transpose(3, 0, 1, 2)
            assert np.array_equal(s, gate(a, d))
            put("issued_M0", a, None)
            put("frozen_dynamic", d, None)
            put("M7", s, None)
        else:
            d, sec = frozen(x, dyn, va)
            put("frozen_dynamic", d, sec)
            t = timer()
            s = gate(base, d)
            put("M7", s, sec + timer() - t)
        rows = {
            "origin": np.repeat([times[i] for i in va], 75),
            "target": [times[i + h] for i in va for _ in nodes for h in (1, 2, 3)],
            "grid": np.tile(np.repeat(nodes, 3), len(va)),
            "h": np.tile([1, 2, 3], len(va) * 25),
            "y": y[va].ravel(),
            **{k: m.ravel() for k, m in predictions.items()},
        }
        pq.write_table(
            pa.table(rows), output / f"{name}{fold}.parquet", compression="zstd"
        )
        runs.append(
            {
                "fold": fold,
                "train": len(tr),
                "train_start": str(times[tr[0]]),
                "last_training_target": str(times[tr[-1] + 3]),
                "valid": len(va),
                "start": str(times[va[0]]),
                "end_exclusive": str(times[va[-1] + 1]),
                "costs": costs,
            }
        )
    meta.update(
        folds=runs,
        wall_s=timer() - t0,
        peak_RSS_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    )
    (output / f"{name}.json").write_text(json.dumps(meta, indent=2))
    print("done", name, round(timer() - t0, 2))


if __name__ == "__main__":
    panel(sys.argv[1], HERE / sys.argv[2])
