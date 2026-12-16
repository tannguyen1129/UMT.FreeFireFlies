"""One public forecast request for the configured grid. Missing issue stays unknown."""

import argparse
import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from .collect import COLUMNS, parse_weather
from .events import WEATHER, append, connect, sha, stamp


def record(db, raw, points, fetched):
    batch = json.loads(raw)
    if (
        not isinstance(batch, list)
        or len(batch) != len(points)
        or len({p["id"] for p in points}) != len(points)
    ):
        raise ValueError("batch size or grid mismatch")
    digest = sha(raw)
    count = 0
    with db:
        db.execute(
            "INSERT INTO payloads VALUES(?,?) ON CONFLICT(hash) DO NOTHING",
            (digest, raw),
        )
        previous = db.execute(
            """SELECT ingested_at FROM events WHERE source='open-meteo'
            AND raw_payload_hash=? AND fetched_at=? LIMIT 1""",
            (digest, stamp(fetched)),
        ).fetchone()
        now = previous[0] if previous else datetime.now(UTC)
        for i, (point, body) in enumerate(zip(points, batch, strict=True)):
            if body.get("location_id", i) != i or any(
                abs(body[k] - point[f]) > 0.25
                for k, f in [("latitude", "lat"), ("longitude", "lon")]
            ):
                raise ValueError("response coordinates do not match grid")
            for t, v in parse_weather(body):
                if t <= fetched:
                    continue
                append(
                    db,
                    grid_id=point["id"],
                    source="open-meteo",
                    data_vintage="weather_forecast",
                    source_valid_at=t,
                    units=WEATHER,
                    measurements=v,
                    raw_payload_hash=digest,
                    fetched_at=fetched,
                    ingested_at=now,
                )
                count += 1
        if not count:
            raise ValueError("no future weather")
    return {
        "hash": digest,
        "fetched_at": stamp(fetched),
        "grids": len(points),
        "future_rows": count,
        "eligible": 0,
        "metadata_keys": sorted(batch[0]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("grid", type=Path)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    points = json.loads(args.grid.read_text())["points"]
    query = urlencode(
        {
            "latitude": ",".join(str(p["lat"]) for p in points),
            "longitude": ",".join(str(p["lon"]) for p in points),
            "hourly": ",".join(COLUMNS),
            "wind_speed_unit": "ms",
            "timezone": "UTC",
            "forecast_days": 2,
        }
    )
    with urlopen(
        "https://api.open-meteo.com/v1/forecast?" + query, timeout=15
    ) as response:
        raw = response.read()
        fetched = datetime.now(UTC)
    with closing(connect(args.database)) as db:
        print(json.dumps(record(db, raw, points, fetched), indent=2))
