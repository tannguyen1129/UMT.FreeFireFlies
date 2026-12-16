"""Parse captured response bytes locally. No network or production writes."""

import json
from datetime import UTC, datetime

from .events import AQ, WEATHER, append, sha, stamp, utc
from .features import HOUR

COLUMNS = (
    "temperature_2m",
    "relative_humidity_2m",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
    "cloud_cover",
    "rain",
)


def parse_weather(body):
    if body["utc_offset_seconds"] != 0 or body["timezone"] not in ("GMT", "UTC"):
        raise ValueError("UTC weather required")
    hourly = body["hourly"]
    units = body["hourly_units"]
    if any(
        units[name] != unit
        for name, unit in zip(COLUMNS, WEATHER.values(), strict=True)
    ):
        raise ValueError("weather units")
    times = hourly["time"]
    if not times or any(len(hourly[k]) != len(times) for k in COLUMNS):
        raise ValueError("incomplete hourly response")
    previous = None
    for i, t in enumerate(times):
        d = datetime.fromisoformat(t)
        if d.utcoffset() is None:
            d = d.replace(tzinfo=UTC)
        if (
            d.utcoffset().total_seconds()
            or d.minute
            or d.second
            or d.microsecond
            or (previous and d != previous + HOUR)
        ):
            raise ValueError("non-hourly weather")
        previous = d
        yield d, dict(zip(WEATHER, [hourly[k][i] for k in COLUMNS], strict=True))


def capture(db, raw, *, grid_id, kind, fetched_at, source_issued_at=None):
    """Trusted collector supplies actual retrieval completion and documented issue time.
    Ingest a single response atomically. Never infer issue time from retrieval.
    """
    body = json.loads(raw)
    if kind == "weather_forecast":
        source = "open-meteo"
        rows = parse_weather(body)
        units = WEATHER
    elif kind in ("F", "R"):
        source = "openweathermap"
        units = AQ
        rows = [
            (
                datetime.fromtimestamp(x["dt"], UTC),
                {"pm2_5": x["components"]["pm2_5"]},
            )
            for x in body["list"]
        ]
        if not rows or (kind == "F" and len(rows) != 1):
            raise ValueError("expected one current observation or history batch")
    else:
        raise ValueError("unsupported endpoint")
    digest = sha(raw)
    fetched = stamp(fetched_at)
    issued = stamp(source_issued_at) if source_issued_at is not None else None
    ids = []
    seen = set()
    with db:
        db.execute(
            "INSERT INTO payloads VALUES(?,?) ON CONFLICT(hash) DO NOTHING",
            (digest, raw),
        )
        now = datetime.now(UTC)
        for valid, values in rows:
            if valid in seen:
                raise ValueError("duplicate slot")
            seen.add(valid)
            # Exclude retrospective values returned alongside a forecast.
            if kind == "weather_forecast" and issued and utc(issued) > valid:
                continue
            previous = db.execute(
                """SELECT ingested_at FROM events WHERE grid_id=? AND source=? AND data_vintage=? AND source_valid_at=? AND fetched_at=? AND source_issued_at IS ?""",
                (grid_id, source, kind, stamp(valid), fetched, issued),
            ).fetchone()
            ids.append(
                append(
                    db,
                    grid_id=grid_id,
                    source=source,
                    data_vintage=kind,
                    source_valid_at=valid,
                    source_issued_at=issued,
                    fetched_at=fetched,
                    ingested_at=previous[0] if previous else now,
                    raw_payload_hash=digest,
                    units=units,
                    measurements=values,
                )
            )
        if not ids:
            raise ValueError("no forecast slots")
    return ids


if __name__ == "__main__":
    import argparse
    from contextlib import closing
    from pathlib import Path

    from .events import connect

    parser = argparse.ArgumentParser(
        description="Ingest one saved provider response into an isolated SQLite log"
    )
    parser.add_argument("database", type=Path)
    parser.add_argument("response", type=Path)
    parser.add_argument("--grid", required=True)
    parser.add_argument("--kind", choices=["F", "R", "weather_forecast"], required=True)
    parser.add_argument("--fetched-at", required=True)
    parser.add_argument("--issued-at")
    args = parser.parse_args()
    with closing(connect(args.database)) as connection:
        keys = capture(
            connection,
            args.response.read_bytes(),
            grid_id=args.grid,
            kind=args.kind,
            fetched_at=args.fetched_at,
            source_issued_at=args.issued_at,
        )
        print(json.dumps(keys))
