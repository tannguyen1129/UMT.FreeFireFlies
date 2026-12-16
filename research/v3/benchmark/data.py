"""Local-only datasets. Do not read any V3 confirmation data."""

import gzip
import json
import sys
from datetime import UTC, timedelta
from datetime import datetime as dt
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "ml")]
from inventory import digest, official, repo, vm
from temporal import forecasts

H = timedelta(hours=1)
R = repo / "datasets/green-aqi-v5-holdout-2025"
F = repo / "datasets/green-aqi-v6-first-release"
grid = json.loads((R / "grid.json").read_text())["points"]
coords = {p["id"]: (p["lat"], p["lon"]) for p in grid}
nodes = sorted(coords)
weather = [
    "temperature",
    "humidity",
    "pressure",
    "wind_speed",
    "wind_direction",
    "clouds",
    "rain",
]


def checked(folder, name):
    path = folder / name
    assert (
        digest(path)
        == json.loads((folder / "metadata.json").read_text())["checksums_sha256"][name]
    )
    return pq.read_table(path).to_pylist()


def retro():
    data = []
    for name in ["air_quality", "weather"]:
        rows = checked(R, name + ".parquet")
        d = {(r["timestamp"], r["grid_point_code"]): r for r in rows}
        assert len(d) == len(rows)
        data.append(d)
    start = dt(2025, 9, 30, tzinfo=UTC)
    times = [start + i * H for i in range(93 * 24 + 1)]
    values = np.array(
        [
            [
                [data[0][t, g]["pm2_5"]] + [data[1][t, g][k] for k in weather]
                for g in nodes
            ]
            for t in times
        ],
        float,
    )
    assert np.isfinite(values).all()
    return (
        times,
        values,
        values[:, :, 0],
        None,
        {
            "dataset": R.name,
            "checksums": json.loads((R / "metadata.json").read_text())[
                "checksums_sha256"
            ],
        },
    )


def observed(start, end):
    # The latest eligible observation per valid hour and grid. Snapshot ingestion is a proxy.
    grids = {}
    obs = [{}, {}]
    with gzip.open(vm / "postgres.sql.gz", "rt") as stream:
        table = ""
        for line in stream:
            if line.startswith("COPY "):
                table = line.split()[1]
            elif line.startswith("\\."):
                table = ""
            elif table == "public.aq_grid_points":
                gid, code, _ = line.split("\t", 2)
                grids[gid] = code
            elif table in (
                "public.air_quality_observations",
                "public.weather_observations",
            ):
                if "2026-11-" not in line[:130] and "2026-12-" not in line[:130]:
                    continue
                row = line.split("\t", 14)
                if row[2] != "openweathermap":
                    continue
                t, ing = map(dt.fromisoformat, row[3:5])
                if not start - 2 * H <= t < end:
                    continue
                w = int(table == "public.weather_observations")
                if not w and '"list"' not in row[14]:
                    continue
                if w and '"wind"' not in row[12]:
                    continue
                fields = row[8:10] if w else row[6:7]
                if any(x == r"\N" for x in fields):
                    continue
                vals = list(map(float, fields))
                if (
                    not np.isfinite(vals).all()
                    or min(vals) < 0
                    or (w and vals[1] > 360)
                ):
                    continue
                slot = t.replace(minute=0, second=0, microsecond=0)
                for i in range(3 if w else 2):
                    s = slot + i * H
                    if (
                        not start <= s < end
                        or not t <= ing <= s
                        or s - t > (2 * H if w else 0.75 * H)
                    ):
                        continue
                    key = (s, row[1])
                    if key not in obs[w] or obs[w][key][0] < t:
                        obs[w][key] = (t, vals)
    return [{(s, grids[gid]): v for (s, gid), v in series.items()} for series in obs]


def live():
    start = dt(2026, 11, 17, tzinfo=UTC)
    times = [start + i * H for i in range(675)]
    aq, wind = observed(start, start + 672 * H)
    y = {
        (r["timestamp"], r["grid_point_code"]): r["pm2_5"]
        for r in checked(F, "air_quality.parquet")
    }
    assert len(y) == 16850
    values = np.full((675, 25, 3), np.nan)
    targets = np.array([[y.get((t, g), np.nan) for g in nodes] for t in times])
    for i, t in enumerate(times[:672]):
        for j, g in enumerate(nodes):
            if (t, g) in aq:
                values[i, j, 0] = aq[t, g][1][0]
            if (t, g) in wind:
                values[i, j, 1:] = wind[t, g][1]
    archived = {}
    for rec in forecasts():
        for r in rec["predictions"]:
            o = dt.fromisoformat(r["forecast_origin"])
            h = r["horizon_hours"]
            key = o, r["grid_point_code"], h
            assert (
                key not in archived
                and dt.fromisoformat(r["target_timestamp"]) == o + h * H
            )
            archived[key] = [
                r[k + "_prediction"] for k in ["persistence", "dynamic", "hybrid"]
            ]
    assert len(archived) == 50400
    saved = np.array(
        [[[archived[t, g, h] for h in (1, 2, 3)] for g in nodes] for t in times[:672]]
    )
    return (
        times,
        values,
        targets,
        saved,
        {
            "dataset": F.name,
            "forecast_hash": official("prospective")["integrity"][
                "forecast_inventory_sha256"
            ],
            "sql_hash": digest(vm / "postgres.sql.gz"),
            "F_hash": digest(F / "air_quality.parquet"),
            "missing_aq": int(np.isnan(values[:672, :, 0]).sum()),
            "missing_wind": int(np.isnan(values[:672, :, 1]).sum()),
        },
    )


if __name__ == "__main__":
    for fn in (retro, live):
        times, v, y, s, m = fn()
        print(m, v.shape, np.where(~np.isfinite(v[:-3]).all((1, 2)))[0][:30])
