from collections import defaultdict
from datetime import datetime as dt, timedelta
import json
from pathlib import Path
import numpy as np
import pyarrow.parquet as pq
from inventory import repo, official
from temporal import forecasts

hour = timedelta(hours=1)
names = ["persistence", "dynamic", "hybrid"]


def stats(x):
    a = x[np.isfinite(x)]
    return dict(
        n=len(a),
        mean=a.mean(),
        sd=a.std(),
        **dict(
            zip(
                ["min", "p5", "p25", "median", "p75", "p95", "p99", "max"],
                np.percentile(a, [0, 5, 25, 50, 75, 95, 99, 100]),
            )
        ),
    )


def metric(y, p, w=None):
    ok = np.isfinite(y + p)
    y, p = y[ok], p[ok]

    def avg(x):
        return np.average(x, weights=w[ok] if w is not None else None)

    e = p - y
    var = avg((y - avg(y)) ** 2)
    return dict(
        n=len(e),
        mae=avg(abs(e)),
        rmse=np.sqrt(avg(e**2)),
        bias=avg(e),
        r2=1 - avg(e**2) / var if var else None,
    )


def groups(x):
    clusters = defaultdict(list)
    near = []
    for j, col in enumerate(x.T):
        clusters[col.tobytes()].append(j + 1)
        for i in range(j):
            d = abs(col - x[:, i])
            if (
                np.isfinite(d).mean() >= 0.9
                and np.nanmean(d) <= 0.5
                and col.tobytes() != x[:, i].tobytes()
            ):
                near.append([i + 1, j + 1, np.nanmean(d)])
    return list(clusters.values()), near


def load(folder):
    table = pq.read_table(folder / "air_quality.parquet")
    vals = {}
    for r in table.to_pylist():
        t, g = r["timestamp"], r["grid_point_code"]
        assert t.utcoffset() == timedelta() and not (
            t.minute or t.second or t.microsecond
        )
        assert (t, g) not in vals
        v = r["pm2_5"]
        assert r["is_missing"] == (v is None)
        if v is not None:
            assert np.isfinite(v) and v >= 0
        vals[t, g] = v
    times = sorted({t for t, g in vals})
    grids = sorted({g for t, g in vals})
    assert len(grids) == 25 and times[-1] - times[0] == hour * (len(times) - 1)
    x = np.array([[vals[t, g] for g in grids] for t in times], float)
    missing = [str(t) for t, row in zip(times, x) if np.isnan(row).any()]
    clusters, near = groups(x)
    report = dict(
        rows=len(vals),
        start=str(times[0]),
        end=str(times[-1]),
        duplicate_keys=0,
        pm=stats(x),
        high_rate=np.nanmean(np.where(np.isnan(x), np.nan, x >= 35)),
        missing_hours=missing,
        missing_by_grid=np.isnan(x).sum(0).tolist(),
        groups=clusters,
        near=near,
        changes={},
    )
    if (folder / "weather.parquet").exists():
        w = pq.read_table(folder / "weather.parquet")
        wk = list(zip(w["timestamp"].to_pylist(), w["grid_point_code"].to_pylist()))
        assert len(wk) == len(vals) and set(wk) == set(vals)
        report["weather_missing"] = sum(w["is_missing"].to_pylist())
    for h in range(1, 4):
        a, b = x[:-h], x[h:]
        ok = np.isfinite(a + b)
        report["changes"][h] = dict(
            signed=stats(b - a),
            absolute=stats(abs(b - a)),
            acf=np.corrcoef(a[ok], b[ok])[0, 1],
        )
    return vals, grids, report


def check(result, ref):
    for k in ["mae", "rmse", "r2", "n"]:
        np.testing.assert_allclose(result[k], ref[k], atol=1e-10, rtol=0)


def historical(data, grids):
    out = {}
    for h in range(1, 4):
        pairs = []
        for year, vals in data.items():
            start = dt.fromisoformat(f"{year}-10-01T00:00+00:00")
            for i in range(2208):
                o = start + i * hour
                if any(vals[o - j * hour, g] is None for j in range(24) for g in grids):
                    continue
                for g in grids:
                    y = vals[o + h * hour, g]
                    if y is not None:
                        pairs.append((y, vals[o, g]))
        y, p = np.array(pairs).T
        out[h] = metric(y, p)
        check(out[h], official("holdout")["horizons"][str(h)]["pooled"]["persistence"])
        out[h]["high_rate"] = (p >= 35).mean()
    return out


def bootstrap(delta, h):
    result = {}
    for length in [1, 12, 24, 48]:
        rng = np.random.default_rng((42 if length == 1 else 1042) + h)
        starts = rng.integers(len(delta), size=(10000, len(delta) // length))
        samples = sum(delta[(starts + i) % len(delta)] for i in range(length)) / length
        result[length] = np.percentile(samples.mean(1), [2.5, 97.5]).tolist()
    return result


def prospective(f, r, grids):
    ref = official("prospective")
    records = {}
    start = dt.fromisoformat("2026-11-17T00:00+00:00")
    for rec in forecasts():
        o = dt.fromisoformat(rec["forecast_origin"])
        for row in rec["predictions"]:
            h = row["horizon_hours"]
            t = dt.fromisoformat(row["target_timestamp"])
            key = o, row["grid_point_code"], h
            assert (
                key not in records
                and t == o + h * hour
                and dt.fromisoformat(row["forecast_origin"]) == o
                and dt.fromisoformat(rec["created_at"]) < t
            )
            p, d, v = [row[k + "_prediction"] for k in names]
            assert np.isfinite([p, d, v]).all() and v == (d if h > 1 and p >= 35 else p)
            records[key] = [
                f[t, key[1]],
                r[t, key[1]],
                p,
                d,
                v,
                r[o, key[1]],
                f.get((o, key[1])),
            ]
    assert len(records) == 50400
    out = {}
    for h in range(1, 4):
        y, z, p, d, v, ro, fo = np.array(
            [[records[start + i * hour, g, h] for g in grids] for i in range(672)],
            float,
        ).transpose(2, 0, 1)
        assert np.isfinite(y).all()
        m = np.isfinite(z)
        clusters, near = groups(y)
        weights = np.ones_like(y)
        for group in clusters:
            weights[:, np.array(group) - 1] = 1 / len(group)
        delta = abs(v - y) - abs(p - y)
        hourly = delta.mean(1)
        ci = bootstrap(hourly, h)
        base = ref["horizons"][str(h)]
        np.testing.assert_allclose(
            ci[1],
            base["hybrid_minus_persistence_mae_timestamp_bootstrap_95_ci"],
            atol=1e-10,
        )
        for l in [12, 24, 48]:
            block = ref["secondary_block_bootstrap_non_gating"]["horizons"][str(h)][
                "ci95_by_block_length_hours"
            ][str(l)]
            np.testing.assert_allclose(ci[l], [block["low"], block["high"]], atol=1e-10)
        out[h] = dict(
            ci=ci,
            weekly_delta=delta.reshape(4, -1).mean(1).tolist(),
            grid_wins=int((delta.mean(0) < 0).sum()),
            acf_delta=float(np.corrcoef(hourly[1:], hourly[:-1])[0, 1])
            if h > 1
            else None,
            groups=clusters,
            near=near,
            FR_abs=stats(abs(y - z)),
            FR_bias=np.nanmean(z - y),
            R_missing=int((~m).sum()),
            R_to_R=metric(z, ro),
            F_to_F=metric(y, fo),
            origin_mismatch_F=int((np.isfinite(fo) & (fo != p)).sum()),
            models={},
        )
        for name, a in zip(names, [p, d, v]):
            scores = dict(
                full=metric(y, a),
                unique=metric(y, a, weights),
                F=metric(y[m], a[m]),
                R=metric(z[m], a[m]),
                excluded_F=metric(y[~m], a[~m]),
                high=metric(y[p >= 35], a[p >= 35]),
            )
            check(scores["full"], base["pooled"][name])
            check(
                scores["R"],
                ref["secondary_revised_history_non_gating"]["horizons"][str(h)][
                    "pooled"
                ][name],
            )
            out[h]["models"][name] = scores
    return out


def main():
    data = {}
    result = {"datasets": {}}
    for path in sorted((repo / "datasets").glob("green-aqi-v[56]*")):
        vals, grids, report = load(path)
        result["datasets"][path.name] = report
        if "v5-" in path.name:
            assert not report["weather_missing"]
            data[path.name[-4:]] = vals
        elif "first" in path.name:
            f = vals
        else:
            r = vals
    result["historical"] = historical(data, grids)
    result["prospective"] = prospective(f, r, grids)
    result["official_gates"] = official("prospective")["gates"]
    import csv

    def read_rows(name):
        with open(name) as handle:
            return list(csv.DictReader(handle))

    exact = read_rows("exact.csv")
    late = read_rows("late.csv")
    diffs = read_rows("origin_differences.csv")
    result["temporal"] = dict(
        exact_positions=len(exact),
        exact_keys=len({(r["grid"], r["slot_valid"]) for r in exact}),
        exact_after_origin=sum(r["by_origin"] == "False" for r in exact),
        after_origin=len(late),
        affected_origins=len({r["origin"] for r in late}),
        different_source=sum(r["live_source"] != r["F_source"] for r in diffs),
        different_value=sum(
            float(r["issued_persistence"]) != float(r["F_value"]) for r in diffs
        ),
    )
    result["official_supported"] = official("prospective")["supported"]
    Path("audit_summary.json").write_text(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
