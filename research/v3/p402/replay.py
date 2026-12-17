"""P4-02: train/serve wind shift. M3 is trained on OpenWeather observed wind, served on ICON.

Replays the Phase 3 F folds of M3 exactly, then swaps only the inference-row wind
for ICON (Open-Meteo icon_global) and applies the Phase 4 B1-M3 weights as frozen.
Training rows, labels, normalisation and trees are untouched.
"""

import os

os.environ["OMP_NUM_THREADS"] = "1"
import gzip
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import torch  # noqa: F401 - pinned OpenMP runtime before LightGBM

# isort: split
import lightgbm as lgb

HERE = Path(__file__).resolve().parent
V3 = HERE.parent
sys.path[:0] = [str(V3 / "adaptive"), str(V3 / "benchmark"), str(V3)]
from data import coords, live, nodes  # noqa: E402
from experiment import intervals, panel  # noqa: E402
from selector import WEEK, fit, predict  # noqa: E402

H = timedelta(hours=1)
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
SOURCES = {
    "hist": ("wind_speed_10m", "wind_direction_10m"),
    "day1": ("wind_speed_10m_previous_day1", "wind_direction_10m_previous_day1"),
}


def icon(name, times):
    path = HERE / "data" / f"icon_{name}.json.gz"
    raw = gzip.decompress(path.read_bytes())
    body = json.loads(raw)
    assert len(body) == len(nodes)
    clock = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in body[0]["hourly"]["time"]]
    at = {t: i for i, t in enumerate(clock)}
    rows = [at[t] for t in times]
    s, d = SOURCES[name]
    out = np.array([[b["hourly"][s], b["hourly"][d]] for b in body], float)  # node, var, hour
    out = out[:, :, rows].transpose(2, 0, 1)
    assert np.isfinite(out).all()
    return out, hashlib.sha256(path.read_bytes()).hexdigest()


def design(times, v):
    hours = np.array([[t.hour / 24, t.weekday() / 7] for t in times]) * 2 * np.pi
    clock = np.stack([np.sin(hours), np.cos(hours)], -1).reshape(len(times), 1, 4)
    return np.concatenate(
        [
            v,
            np.broadcast_to(clock, (len(times), 25, 4)),
            np.broadcast_to(np.array([coords[g] for g in nodes]), (len(times), 25, 2)),
        ],
        2,
    )


def tabular(z, n):
    lags = np.stack([z[:, :, 0].take(np.maximum(np.arange(n) - i, 0), axis=0) for i in range(24)], 2)
    return np.concatenate([lags, z[:, :, 1:]], 2)


def split(n, days=7):
    width = days * 24
    for start in range(n - 3 * width, n, width):
        yield np.arange(23, start - 3), np.arange(start, start + width)


def m3(x, y, winds):
    n = len(x)
    p = x[:, :, 0, None]
    out = {k: [] for k in ["owm", *winds]}
    for tr, va in split(n):
        train = x[: tr[-1] + 1]
        mean, std = train.mean((0, 1)), train.std((0, 1)).clip(0.00001)
        tab = tabular(((x - mean) / std).astype("f"), n)
        xt = tab[tr].reshape(-1, tab.shape[-1])
        residual = (y[tr] - p[tr]).reshape(-1, 3)
        trees = [
            lgb.train(PARAMS, lgb.Dataset(xt, label=residual[:, j]), num_boost_round=80)
            for j in range(3)
        ]
        base = np.repeat(p[va], 3, axis=2)

        def run(t, base=base, va=va, trees=trees):
            xv = t[va].reshape(-1, t.shape[-1])
            pred = np.stack([m.predict(xv, num_threads=1) for m in trees], 1)
            return np.maximum(0, pred.reshape(base.shape) + base)

        out["owm"].append(run(tab))
        for k, w in winds.items():
            xi = x.copy()
            xi[va, :, 1:3] = w[va]  # serve-time swap only
            out[k].append(run(tabular(((xi - mean) / std).astype("f"), n)))
    return {k: np.concatenate(v) for k, v in out.items()}


def circ(a, b):
    d = np.abs(a - b) % 360
    return np.minimum(d, 360 - d)


def wind_stats(obs, alt, std):
    ds, dd = alt[..., 0] - obs[..., 0], circ(alt[..., 1], obs[..., 1])
    return {
        "speed_bias_ms": float(ds.mean()),
        "speed_mae_ms": float(np.abs(ds).mean()),
        "speed_corr": float(np.corrcoef(alt[..., 0].ravel(), obs[..., 0].ravel())[0, 1]),
        "speed_mean_obs_ms": float(obs[..., 0].mean()),
        "speed_mean_icon_ms": float(alt[..., 0].mean()),
        "direction_mean_abs_deg": float(dd.mean()),
        "direction_share_over_45deg": float((dd > 45).mean()),
        "shift_in_train_std": {
            "speed": float(np.abs(ds).mean() / std[1]),
            "direction_raw": float(np.abs(alt[..., 1] - obs[..., 1]).mean() / std[2]),
        },
    }


def score(pred, y, m0, hours):
    e, e0 = np.abs(pred - y)[:, :, 1:], np.abs(m0 - y)[:, :, 1:]
    hi = m0[:, :, 1:] >= 35
    delta = (e - e0).mean((1, 2))
    return {
        "mae_23": float(e.mean()),
        "mae_2h": float(e[:, :, 0].mean()),
        "mae_3h": float(e[:, :, 1].mean()),
        "rmse_23": float(np.sqrt(((pred - y)[:, :, 1:] ** 2).mean())),
        "mae_high": float(e[hi].mean()),
        "gain_vs_persistence_pct": float(100 * (1 - e.mean() / e0.mean())),
        "weeks_better": int(sum(delta[i : i + WEEK].mean() < 0 for i in range(0, hours, WEEK))),
        "delta_ci95_block24": [float(v) for v in intervals(delta, 0, 24)],
    }


def main():
    start, info, d, prev = panel("F")
    times, v, targets, _, meta = live()
    n = 672
    x = design(times[:n], v[:n])
    y = np.stack([targets[h : h + n] for h in (1, 2, 3)], -1)
    assert np.isfinite(x).all() and np.isfinite(y[23:]).all()
    winds, hashes = {}, {}
    for k in SOURCES:
        winds[k], hashes[k] = icon(k, times[:n])
    preds = m3(x, y, winds)
    np.testing.assert_allclose(preds["owm"], d["M3"], rtol=0, atol=1e-9)
    assert start == times[n - 3 * WEEK]

    weights = json.loads((V3 / "adaptive/results/weights.json").read_text())["F"]["trace"]
    p, yy = d["M0"], d["y"]
    ev = slice(WEEK, 3 * WEEK)
    evaluation = {"persistence": score(p[ev], yy[ev], p[ev], 2 * WEEK)}
    for k, m in preds.items():
        frozen, refit = np.empty_like(p[ev]), np.empty_like(p[ev])
        for i, s in enumerate(range(WEEK, 3 * WEEK, WEEK)):
            va, out = slice(s, s + WEEK), slice(s - WEEK, s)
            cfg = weights[i]["models"]["V3-B1-M3"]
            frozen[out] = predict(cfg, p[va], m[va], prev[va])[0]
            tr = slice(0, s - 3)
            cfg2 = {"default": fit(p[tr], m[tr], yy[tr], prev[tr])["B1"]["default"]}
            refit[out] = predict(cfg2, p[va], m[va], prev[va])[0]
        evaluation[f"M3_raw_{k}"] = score(m[ev], yy[ev], p[ev], 2 * WEEK)
        evaluation[f"B1M3_frozen_{k}"] = score(frozen, yy[ev], p[ev], 2 * WEEK)
        evaluation[f"B1M3_refit_{k}"] = score(refit, yy[ev], p[ev], 2 * WEEK)
        if k != "owm":
            evaluation[f"forecast_shift_{k}"] = {
                "M3_mean_abs_change_23": float(np.abs(m[ev] - preds["owm"][ev])[:, :, 1:].mean()),
                "B1M3_mean_abs_change_23": float(
                    np.abs(frozen - evaluation["_owm_frozen"])[:, :, 1:].mean()
                ),
            }
        else:
            evaluation["_owm_frozen"] = frozen
    evaluation.pop("_owm_frozen")

    rows = slice(n - 3 * WEEK, n)
    obs = x[rows, :, 1:3]
    std = x[: n - 3 * WEEK - 3].std((0, 1))
    result = {
        "question": "P4-02 train/serve wind shift for V3-B1-M3",
        "panel": "F",
        "inference_hours": [str(times[n - 3 * WEEK]), str(times[n - 1])],
        "evaluation_hours": [str(start + WEEK * H), str(start + (3 * WEEK - 1) * H)],
        "m3_owm_replay_matches_phase3": True,
        "icon_sha256": hashes,
        "wind_vs_openweather": {k: wind_stats(obs, w[rows], std) for k, w in winds.items()},
        "evaluation": evaluation,
        "source_meta": meta,
    }
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / "replay.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ["wind_vs_openweather", "evaluation"]}, indent=1))


if __name__ == "__main__":
    main()
