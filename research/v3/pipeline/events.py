"""Immutable event log. All database times are fixed-width UTC strings."""

import hashlib
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

UTC = timezone.utc  # noqa: UP017
AQ = {"pm2_5": "µg/m³"}
WEATHER = {
    "temperature": "°C",
    "humidity": "%",
    "pressure": "hPa",
    "wind_speed": "m/s",
    "wind_direction": "°",
    "clouds": "%",
    "rain": "mm",
}
FIELDS = [
    "pm2_5",
    *WEATHER,
    "hour_sin",
    "hour_cos",
    "day_sin",
    "day_cos",
    "latitude",
    "longitude",
]
BOUNDS = {
    "pm2_5": (0, None),
    "temperature": (-273.15, None),
    "humidity": (0, 100),
    "pressure": (0, None),
    "wind_speed": (0, None),
    "wind_direction": (0, 360),
    "clouds": (0, 100),
    "rain": (0, None),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS payloads(hash TEXT PRIMARY KEY, body BLOB NOT NULL);
CREATE TRIGGER IF NOT EXISTS freeze_body BEFORE UPDATE ON payloads BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS keep_body BEFORE DELETE ON payloads BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TABLE IF NOT EXISTS events(
 id TEXT PRIMARY KEY, grid_id TEXT NOT NULL, source TEXT NOT NULL,
 data_vintage TEXT NOT NULL, source_valid_at TEXT NOT NULL,
 source_issued_at TEXT, fetched_at TEXT, ingested_at TEXT,
 raw_payload_hash TEXT NOT NULL, quality_flags TEXT NOT NULL,
 units TEXT NOT NULL, measurements TEXT NOT NULL,
 UNIQUE(grid_id,source,data_vintage,source_valid_at,fetched_at,source_issued_at,ingested_at)
) WITHOUT ROWID;
CREATE UNIQUE INDEX IF NOT EXISTS version_key ON events(
 grid_id,source,data_vintage,source_valid_at,ifnull(source_issued_at,''),ifnull(fetched_at,''));
CREATE INDEX IF NOT EXISTS pit ON events(grid_id,source,data_vintage,source_valid_at);
CREATE TRIGGER IF NOT EXISTS no_edit BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""


def canonical(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False
    )


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def utc(value):
    d = value
    if isinstance(value, str):
        try:
            d = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 - VM2 runs Python 3.10
        except ValueError:
            # PostgreSQL suppresses trailing fractional zeros. Python 3.10
            # fromisoformat only supports exactly 3 or 6 fractional digits.
            d = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z")
    if not isinstance(d, datetime) or d.utcoffset() is None:
        raise ValueError("timezone required")
    return d.astimezone(UTC)


def stamp(value):
    return utc(value).isoformat(timespec="microseconds")


def connect(path):
    if str(path) != ":memory:" and Path(path).exists():
        with Path(path).open("rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                raise ValueError("expected V3 database")
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    if (
        db.execute("select count(*) from sqlite_master").fetchone()[0]
        and db.execute("pragma application_id").fetchone()[0] != 310003
    ):
        db.close()
        raise ValueError("foreign database")
    db.executescript(
        "PRAGMA application_id=310003; PRAGMA recursive_triggers=ON;" + SCHEMA
    )
    return db


def validate(values, units, expected):
    if units != expected or set(values) != set(expected):
        raise ValueError("unit or feature schema mismatch")
    for name, x in values.items():
        lo, hi = BOUNDS[name]
        if (
            type(x) not in (float, int)
            or not math.isfinite(x)
            or x < lo
            or (hi is not None and x > hi)
            or (name == "pressure" and x == 0)
        ):
            raise ValueError(name)


def append(
    db,
    *,
    grid_id,
    source,
    data_vintage,
    source_valid_at,
    source_issued_at=None,
    fetched_at=None,
    ingested_at=None,
    raw_payload_hash,
    quality_flags=(),
    units,
    measurements,
):
    """Import a version from an archive. Unknown availability is never inferred."""
    if not all(
        isinstance(x, str) and x.strip() for x in (grid_id, source)
    ) or data_vintage not in ("F", "R", "weather_forecast"):
        raise ValueError("identifier or vintage")
    if len(raw_payload_hash) != 64 or len(bytes.fromhex(raw_payload_hash)) != 32:
        raise ValueError("sha256 required")
    if not isinstance(quality_flags, (list, tuple)) or not all(
        isinstance(x, str) and x for x in quality_flags
    ):
        raise ValueError("quality flags")
    weather = data_vintage == "weather_forecast"
    validate(measurements, units, WEATHER if weather else AQ)
    valid = stamp(source_valid_at)
    issued, fetched, ingested = [
        stamp(v) if v is not None else None
        for v in (source_issued_at, fetched_at, ingested_at)
    ]
    sequence = [x for x in (issued, fetched, ingested) if x]
    if (
        sequence != sorted(sequence)
        or (weather and issued and issued > valid)
        or (not weather and any(x and valid > x for x in (fetched, ingested)))
    ):
        raise ValueError("timestamp order")
    flags = set(quality_flags)
    if not fetched or not ingested or (weather and not issued):
        flags.add("unknown_availability")
    fields = [
        grid_id,
        source,
        data_vintage,
        valid,
        issued,
        fetched,
        ingested,
        raw_payload_hash,
        canonical(sorted(flags)),
        canonical(units),
        canonical(measurements),
    ]
    key = sha(canonical(fields).encode())
    # Ignore only byte-equivalent retries. A conflicting version fails.
    db.execute(
        "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
        [key, *fields],
    )
    return key
