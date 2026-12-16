"""Independent aggregation of aligned, expanding-window development predictions."""

import csv
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

BASE = Path(__file__).resolve().parent
PAIRS = [
    ("M5", "M4"),
    ("M6", "M5"),
    ("M6", "M6_direct"),
    ("M6", "M0"),
    ("M6_gate", "M6"),
    ("M6_gate", "M0"),
    ("M7", "frozen_dynamic"),
    ("M7", "M0"),
    ("M2", "M0"),
    ("M3", "M0"),
    ("M4", "M0"),
]


def scores(y, p):
    e = p - y
    if not e.size:
        return {
            "n": 0,
            "mae": None,
            "rmse": None,
            "r2": None,
            "bias": None,
            "p95": None,
            "p99": None,
        }
    return {
        "n": e.size,
        "mae": np.abs(e).mean(),
        "rmse": np.sqrt((e**2).mean()),
        "r2": 1 - (e**2).sum() / ((y - y.mean()) ** 2).sum() if y.var() > 0 else None,
        "bias": e.mean(),
        "p95": np.percentile(abs(e), 95),
        "p99": np.percentile(abs(e), 99),
    }


def write(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def block_indices(n, h):
    rng = np.random.default_rng(1042 + h)
    starts = rng.integers(n, size=(3000, n // 24))
    return (starts[:, :, None] + np.arange(24)) % n


def read(folder, name):
    info = json.loads((folder / f"{name}.json").read_text())
    hashes = {}
    blocks = []
    for i, fold in enumerate(info["folds"], 1):
        path = folder / f"{name}{i}.parquet"
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        data = pq.read_table(path)
        start = datetime.fromisoformat(fold["start"])
        assert datetime.fromisoformat(fold["last_training_target"]) < start
        origins = data["origin"].to_pylist()
        assert len(origins) == fold["valid"] * 75
        assert all(t == start + timedelta(hours=j // 75) for j, t in enumerate(origins))
        assert all(
            t == o + timedelta(hours=h)
            for o, t, h in zip(
                origins, data["target"].to_pylist(), data["h"].to_pylist(), strict=True
            )
        )
        assert data["h"].to_pylist() == [1, 2, 3] * (len(origins) // 3)
        assert (
            data["grid"].to_pylist()
            == [f"HCMC-G{j + 1:03}" for j in range(25) for _ in range(3)]
            * fold["valid"]
        )
        if i > 1:
            assert info["folds"][i - 2]["end_exclusive"] == fold["start"]
        blocks.append(data)
    import pyarrow as pa

    allrows = pa.concat_tables(blocks)
    m = {k: allrows[k].to_numpy().reshape(-1, 25, 3) for k in allrows.column_names[4:]}
    assert all(np.isfinite(v).all() and (v >= 0).all() for v in m.values())
    assert np.array_equal(
        m["M7"],
        np.where(
            (m.get("issued_M0", m["M0"]) >= 35) & (np.arange(3) > 0),
            m["frozen_dynamic"],
            m.get("issued_M0", m["M0"]),
        ),
    )
    info["sha256"] = hashes
    info["origins"] = len(m["y"])
    info["mismatch_issued_vs_rebuilt"] = (
        int((m["issued_M0"][:, :, 0] != m["M0"][:, :, 0]).sum())
        if "issued_M0" in m
        else None
    )
    return info, m


def evaluate(folder):
    summary = {"seed": 42, "epochs": 6, "block_hours": 24, "draws": 3000, "panels": {}}
    comparison, ablation, weekly, grids = [], [], [], []
    for name in ["F", "R"]:
        info, m = read(folder, name)
        summary["panels"][name] = info
        y = m.pop("y")
        n = len(y)
        high = m["M0"][:, :, 0] >= 35
        info["high_n"] = int(high.sum())
        info["high_rate"] = float(high.mean())
        start = datetime.fromisoformat(info["folds"][0]["start"])
        for k, p in m.items():
            cost = [f["costs"][k] for f in info["folds"]]
            ms = [c["ms_per_origin"] for c in cost if c["ms_per_origin"] is not None]
            for h in [0, 1, 2, 3]:
                a, b = (y, p) if not h else (y[:, :, h - 1], p[:, :, h - 1])
                row = {
                    "panel": name,
                    "model": k,
                    "h": h,
                    **scores(a, b),
                    **{"high_" + key: x for key, x in scores(a[high], b[high]).items()},
                    "fit_s": sum(c["fit_s"] for c in cost),
                    "ms_origin": np.mean(ms) if ms else None,
                }
                comparison.append(row)
                for i in range(0, n, 168):
                    weekly.append(
                        {
                            "panel": name,
                            "model": k,
                            "h": h,
                            "week": i // 168 + 1,
                            "start": str(start + i * timedelta(hours=1)),
                            **scores(a[i : i + 168], b[i : i + 168]),
                        }
                    )
                for g in range(25):
                    grids.append(
                        {
                            "panel": name,
                            "model": k,
                            "h": h,
                            "grid": f"HCMC-G{g + 1:03}",
                            **scores(a[:, g], b[:, g]),
                        }
                    )
        pairs = PAIRS + ([("M7", "issued_M0")] if name == "F" else [])
        for h in [0, 1, 2, 3]:
            idx = block_indices(n, h)
            for k, ref in pairs:
                d = abs(m[k] - y) - abs(m[ref] - y)
                d = d.mean(2) if h == 0 else d[:, :, h - 1]
                hourly = d.mean(1)
                ci = np.percentile(hourly[idx].mean((1, 2)), [2.5, 97.5])
                ablation.append(
                    {
                        "panel": name,
                        "h": h,
                        "model": k,
                        "ref": ref,
                        "delta_mae": d.mean(),
                        "low": ci[0],
                        "high": ci[1],
                        "weeks_won": int((hourly.reshape(-1, 168).mean(1) < 0).sum()),
                        "n_weeks": n // 168,
                        "grids_won": int((d.mean(0) < 0).sum()),
                    }
                )
    for file, items in [
        ("model_comparison", comparison),
        ("ablation_results", ablation),
        ("weekly", weekly),
        ("grid", grids),
    ]:
        write(folder / (file + ".csv"), items)
    summary.update(metrics=comparison, ablation=ablation)
    (folder / "benchmark_results.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    evaluate(BASE / sys.argv[1])
