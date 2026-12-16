"""VM2 shadow collector. Read the existing collector feed, never its credentials."""

import json
import shutil
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from .collect import COLUMNS, parse_weather
from .events import AQ, UTC, WEATHER, append, canonical, connect, sha, stamp, utc
from .features import HOUR, MAX_AQ, Missing, asof, build

META = "https://api.open-meteo.com/data/dwd_icon/static/meta.json"
RUNS = "https://single-runs-api.open-meteo.com/v1/forecast"
SQL = """BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL timezone='UTC';
SELECT json_agg(latest ORDER BY grid_id) FROM (
 SELECT DISTINCT ON (p.code) p.code AS grid_id, o.source_observed_at AS valid,
 o.ingested_at AS db_ingested, o.pm2_5 AS value, o.raw_payload AS payload
 FROM air_quality_observations o JOIN aq_grid_points p ON p.id=o.grid_point_id
 WHERE o.source='openweathermap' AND o.source_observed_at BETWEEN now()-interval '45 minutes' AND now()
 AND o.ingested_at<=now() AND o.raw_payload::jsonb ? 'list' AND p.active
 ORDER BY p.code,o.source_observed_at DESC
) latest;
ROLLBACK;
"""


def clock():
    return datetime.now(UTC)


def store(db, raw):
    digest = sha(raw)
    db.execute(
        "INSERT INTO payloads VALUES(?,?) ON CONFLICT(hash) DO NOTHING", (digest, raw)
    )
    return digest


def air(db, points):
    raw = subprocess.check_output(
        [
            "docker",
            "exec",
            "-i",
            "green-aqi-research-postgres-1",
            "sh",
            "-c",
            'psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
        ],
        input=SQL.encode(),
        timeout=15,
    )
    fetched = clock()
    rows = json.loads(raw)
    if (
        not rows
        or len(rows) != len(points)
        or {r["grid_id"] for r in rows} != {p["id"] for p in points}
    ):
        raise ValueError("incomplete collector grid")
    with db:
        digest = store(db, raw)
        for row in rows:
            t = utc(row["valid"])
            upstream = row["payload"]["list"][0]
            if (
                not t <= utc(row["db_ingested"]) <= fetched
                or fetched - t > MAX_AQ
                or upstream["dt"] != t.timestamp()
                or upstream["components"]["pm2_5"] != row["value"]
            ):
                raise ValueError("collector provenance mismatch")
            append(
                db,
                grid_id=row["grid_id"],
                source="openweathermap",
                data_vintage="F",
                source_valid_at=t,
                fetched_at=fetched,
                ingested_at=clock(),
                raw_payload_hash=digest,
                units=AQ,
                measurements={"pm2_5": row["value"]},
            )
    return {"rows": len(rows), "fetched": stamp(fetched), "hash": digest}


def run_times(meta, now):
    init, issued = [
        datetime.fromtimestamp(meta[k], UTC)
        for k in ("last_run_initialisation_time", "last_run_availability_time")
    ]
    if (
        init > issued
        or issued > now
        or now - init > 24 * HOUR
        or init.hour % 6
        or init.minute
        or init.second
    ):
        raise ValueError("invalid ICON run metadata")
    return init, issued


def weather(db, points):
    with urlopen(META, timeout=15) as response:
        metadata = response.read()
    checked = clock()
    init, issued = run_times(json.loads(metadata), checked)
    if checked - issued < timedelta(minutes=10):
        return {"waiting_for_replication": stamp(issued)}
    db.execute("""CREATE TABLE IF NOT EXISTS runs(init TEXT PRIMARY KEY,issued TEXT NOT NULL,metadata_hash TEXT NOT NULL,
        response_hash TEXT NOT NULL,request TEXT NOT NULL,checked TEXT NOT NULL,fetched TEXT NOT NULL)""")
    if db.execute("SELECT 1 FROM runs WHERE init=?", (stamp(init),)).fetchone():
        return {"already_archived": stamp(init)}
    query = urlencode(
        {
            "latitude": ",".join(str(p["lat"]) for p in points),
            "longitude": ",".join(str(p["lon"]) for p in points),
            "hourly": ",".join(COLUMNS),
            "wind_speed_unit": "ms",
            "timezone": "UTC",
            "models": "icon_global",
            "run": init.strftime("%Y-%m-%dT%H:%M"),
        }
    )
    url = RUNS + "?" + query
    with urlopen(url, timeout=50) as response:
        raw = response.read()
    fetched = clock()
    batch = json.loads(raw)
    if len(batch) != len(points) or fetched < checked:
        raise ValueError("bad batch or clock")
    count = 0
    with db:
        digest = store(db, raw)
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?,?)",
            (
                stamp(init),
                stamp(issued),
                store(db, metadata),
                digest,
                url,
                stamp(checked),
                stamp(fetched),
            ),
        )
        for i, (p, body) in enumerate(zip(points, batch, strict=True)):
            if body.get("location_id", i) != i or any(
                abs(body[k] - p[f]) > 0.25
                for k, f in [("latitude", "lat"), ("longitude", "lon")]
            ):
                raise ValueError("model grid mismatch")
            first = fetched.replace(minute=0, second=0, microsecond=0) + HOUR
            times = []
            for t, v in parse_weather(body):
                if not first <= t < first + 24 * HOUR:
                    continue
                append(
                    db,
                    grid_id=p["id"],
                    source="open-meteo",
                    data_vintage="weather_forecast",
                    source_valid_at=t,
                    source_issued_at=issued,
                    fetched_at=fetched,
                    ingested_at=clock(),
                    raw_payload_hash=digest,
                    units=WEATHER,
                    measurements=v,
                )
                times.append(t)
                count += 1
            if len(times) != 24:
                raise ValueError("missing ICON forecast hours")
    return {
        "init": stamp(init),
        "issued": stamp(issued),
        "fetched": stamp(fetched),
        "rows": count,
        "hash": digest,
    }


def status(db, grid, origin):
    stats = {}
    for name, source, weather, offsets in [
        ("aq", "openweathermap", False, range(-23, 1)),
        ("weather_history", "open-meteo", True, range(-23, 1)),
        ("future", "open-meteo", True, range(1, 4)),
    ]:
        hits = 0
        for p in grid["points"]:
            for h in offsets:
                try:
                    asof(db, p["id"], source, origin + h * HOUR, origin, weather)
                    hits += 1
                except Missing:
                    pass
        stats[name] = hits
    if stats == {"aq": 600, "weather_history": 600, "future": 75}:
        features = build(
            db, grid, origin, aq_source="openweathermap", weather_source="open-meteo"
        )
        stats["feature_hash"] = sha(canonical(features).encode())
    return {"origin": stamp(origin), **stats}


def main():
    db_path = Path(sys.argv[1])
    if shutil.disk_usage(db_path.parent).free < 5 * 1024**3:
        raise RuntimeError("less than 5 GiB free, collection suspended")
    grid = json.loads(Path(sys.argv[2]).read_text())
    points = grid["points"]
    if len(points) != 25 or len({p["id"] for p in points}) != 25:
        raise ValueError("grid")
    log = {"started": stamp(clock())}
    with closing(connect(db_path)) as db:
        errors = []
        for label, fn in [("aq", air), ("weather", weather)]:
            try:
                log[label] = fn(db, points)
            except Exception as exc:  # noqa: BLE001 - log independent sources and fail the service
                errors.append(f"{label}: {type(exc).__name__} {str(exc)[:160]}")
        log["coverage"] = status(
            db, grid, clock().replace(minute=0, second=0, microsecond=0)
        )
        log["errors"] = errors
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS checkpoints(started TEXT PRIMARY KEY,report TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO checkpoints VALUES(?,?)", (log["started"], canonical(log))
            )
        print(canonical(log))
        return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
