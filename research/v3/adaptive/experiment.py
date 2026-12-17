import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from selector import BASES, WEEK, fit, folds, predict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "benchmark"))
from evaluate import read, scores, write

SRC = HERE.parent / "benchmark/results"
H = timedelta(hours=1)
FALLBACK = "V3-Fallback"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def panel(name):
    info, data = read(SRC, name)
    original = json.loads((SRC / "benchmark_results.json").read_text())["panels"][name]
    if any(original.get(k) != value for k, value in info.items()):
        raise ValueError("Phase 3 input drift")
    start = datetime.fromisoformat(info["folds"][0]["start"])
    p = data["M0"]
    assert np.array_equal(p, p[:, :, :1].repeat(3, 2))
    prev = np.full_like(p, np.nan)
    prev[1:] = p[:-1]
    return start, info, data, prev


def roll(start, d, prev, locked=False):
    p = d["M0"]
    preds = {FALLBACK: p[WEEK:]}
    alphas = {FALLBACK: np.zeros_like(p[WEEK:])}
    trace = []
    for tr, va in folds(len(p)):
        if locked:
            tr = slice(0, WEEK - 3)
        assert tr.stop - 1 + 3 < va.start
        local = {
            "train_hours": tr.stop,
            "last_target": str(start + (tr.stop + 2) * H),
            "val_start": str(start + va.start * H),
            "val_end_exclusive": str(start + va.stop * H),
            "models": {},
        }
        for base, aid in BASES.items():
            configs = fit(p[tr], d[base][tr], d["y"][tr], prev[tr])
            for code, cfg in configs.items():
                key = "V3-" + (aid if code == "A" else code + "-" + base)
                local["models"][key] = {"base": base, **cfg}
                val, alpha = predict(cfg, p[va], d[base][va], prev[va])
                dest = slice(va.start - WEEK, va.stop - WEEK)
                if key not in preds:
                    preds[key] = np.full_like(p[WEEK:], np.nan)
                    alphas[key] = np.full_like(p[WEEK:], np.nan)
                preds[key][dest] = val
                alphas[key][dest] = alpha
        trace.append(local)
    return preds, alphas, trace


def intervals(delta, h, block):
    n = len(delta)
    rng = np.random.default_rng(1042 + h)
    starts = rng.integers(n, size=(3000, (n + block - 1) // block))
    draw = ((starts[:, :, None] + np.arange(block)) % n).reshape(3000, -1)[:, :n]
    return np.percentile(delta[draw].mean(axis=1), [2.5, 97.5])


def run(out):
    out.mkdir(exist_ok=True, parents=True)
    metrics = []
    weekly = []
    params = {}
    sensitivity = []
    grid = []
    for name in ["F", "R"]:
        start, info, d, prev = panel(name)
        pred, aa, trace = roll(start, d, prev)
        frozen, _, _ = roll(start, d, prev, True)
        params[name] = {"source": info["sha256"], "trace": trace}
        y = d["y"][WEEK:]
        p = pred[FALLBACK]
        high = p[:, :, 0] >= 35
        n = len(p)
        print(name, n, high.sum())
        keys = pq.read_table(SRC / f"{name}1.parquet").column_names[:4]
        table = pa.concat_tables(
            [pq.read_table(SRC / f"{name}{i}.parquet", columns=keys) for i in (1, 2, 3)]
        ).slice(WEEK * 75)
        table = table.append_column("y", pa.array(y.ravel()))
        for key, arr in pred.items():
            assert np.isfinite(arr).all() and np.array_equal(arr[:, :, 0], p[:, :, 0])
            table = table.append_column(key, pa.array(arr.ravel()))
            table = table.append_column(key + "_alpha", pa.array(aa[key].ravel()))
            base = trace[0]["models"].get(key, {}).get("base", "M0")
            cost = np.mean([r["costs"][base]["ms_per_origin"] for r in info["folds"]])
            for h, idx in [
                (0, slice(1, 3)),
                (1, slice(0, 1)),
                (2, slice(1, 2)),
                (3, slice(2, 3)),
            ]:
                target, pr, ref, a = (x[:, :, idx] for x in (y, arr, p, aa[key]))
                delta = abs(pr - target) - abs(ref - target)
                hourly = delta.mean((1, 2))
                lo, hi = intervals(hourly, h, 24)
                l48, u48 = intervals(hourly, h, 48)
                week = hourly.reshape(-1, WEEK).mean(1)
                row = {
                    "panel": name,
                    "model": key,
                    "base": base,
                    "h": h,
                    **scores(target, pr),
                    "delta": hourly.mean(),
                    "lo24": lo,
                    "hi24": hi,
                    "lo48": l48,
                    "hi48": u48,
                    "gain_pct": -100 * hourly.mean() / np.abs(target - ref).mean(),
                    "high_n": int(high.sum()) * pr.shape[2],
                    "high_mae": abs(target[high] - pr[high]).mean(),
                    "high_delta": delta[high].mean(),
                    "alpha": a.mean(),
                    "active": (a > 0).mean(),
                    "wins": int((week < 0).sum()),
                    "weeks": len(week),
                    "worst_week": week.max(),
                    "grid_wins": int((delta.mean((0, 2)) < 0).sum()),
                    "base_ms": cost,
                }
                metrics.append(row)
                if h == 0:
                    fixed = frozen[key][:, :, idx]
                    sensitivity.append(
                        {
                            "panel": name,
                            "model": key,
                            "fixed_first_week_mae": abs(target - fixed).mean(),
                            "expanding_mae": row["mae"],
                            "baseline_mae": abs(target - ref).mean(),
                        }
                    )
                    for i, v in enumerate(week):
                        weekly.append(
                            {
                                "panel": name,
                                "model": key,
                                "start": trace[i]["val_start"],
                                "delta": v,
                                "high_grid_hours": int(
                                    high[i * WEEK : (i + 1) * WEEK].sum()
                                ),
                            }
                        )
                    for i, v in enumerate(delta.mean((0, 2))):
                        grid.append(
                            {
                                "panel": name,
                                "model": key,
                                "grid": f"HCMC-G{i + 1:03}",
                                "delta": v,
                            }
                        )
        pq.write_table(table, out / f"{name}_selector.parquet", compression="zstd")
    for filename, items in [
        ("metrics", metrics),
        ("weekly", weekly),
        ("grid", grid),
        ("sensitivity", sensitivity),
    ]:
        write(out / (filename + ".csv"), items)
    (out / "weights.json").write_text(
        json.dumps(params, indent=2, allow_nan=False) + "\n"
    )
    return metrics, params


def select(metrics):
    by = {(r["panel"], r["model"], r["h"]): r for r in metrics}
    passes = []
    audit = {}
    for r in metrics:
        key = r["model"]
        if key == FALLBACK or r["panel"] != "F" or r["h"] != 0:
            continue
        checks = {
            "gain": r["gain_pct"] >= 1,
            "rmse": r["rmse"] <= by["F", FALLBACK, 0]["rmse"],
            "high": r["high_delta"] <= 0,
            "h2": by["F", key, 2]["delta"] <= 0,
            "h3": by["F", key, 3]["delta"] <= 0,
            "majority": 2 * r["wins"] > r["weeks"],
            "ci": r["hi24"] < 0,
            "R": by["R", key, 0]["delta"] <= 0,
        }
        audit[key] = {k: bool(v) for k, v in checks.items()}
        if all(checks.values()):
            priority = next(
                i
                for i, t in enumerate(("A", "B1", "B2", "C"))
                if key.startswith("V3-" + t)
            )
            passes.append((priority, r["mae"], r["base_ms"], key))
    return min(passes)[-1] if passes else FALLBACK, audit


if __name__ == "__main__":
    out = Path(sys.argv[1])
    metrics, params = run(out)
    choice, audit = select(metrics)
    config = {
        "status": "development_only",
        "model": choice,
        "protocol_locked": False,
        "horizons": [1, 2, 3],
        "missing_candidate": "persistence",
        "missing_persistence": "reject",
        "plan": sha(HERE / "DEVELOPMENT_PLAN.md"),
        "selector": sha(HERE / "selector.py"),
        "weights_hash": sha(out / "weights.json"),
    }
    if choice == FALLBACK:
        config.update(base="M0", default=[0, 0, 0])
    else:
        _, _, d, prev = panel("F")
        b = params["F"]["trace"][0]["models"][choice]["base"]
        k = choice.split("-")[1]
        cfg = fit(d["M0"][:-3], d[b][:-3], d["y"][:-3], prev[:-3])[
            "A" if k.startswith("A") else k
        ]
        config.update(base=b, **cfg)
    for file, obj in [("candidate", config), ("selection_checks", audit)]:
        (out / (file + ".json")).write_text(
            json.dumps(obj, indent=2, allow_nan=False) + "\n"
        )
    print(choice)
