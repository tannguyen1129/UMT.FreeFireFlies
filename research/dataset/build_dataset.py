#!/usr/bin/env python3
"""Build an immutable, deterministic Green-AQI Parquet snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
from psycopg.rows import dict_row


SCHEMA_VERSION = "green-aqi-dataset-schema-v1"
CADENCE = timedelta(hours=1)
POLLUTANTS = ("pm2_5", "pm10", "co", "no", "no2", "o3", "so2", "nh3")
WEATHER_FIELDS = (
    "temperature",
    "humidity",
    "pressure",
    "wind_speed",
    "wind_direction",
    "clouds",
    "rain",
)


@dataclass(frozen=True)
class Settings:
    dataset_id: str
    grid_version: str
    start: datetime
    end: datetime
    aq_source: str
    weather_source: str
    git_commit: str
    grid_path: Path
    output_root: Path


def parse_args(argv: list[str]) -> Settings:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-id", default="green-aqi-v1")
    parser.add_argument("--grid-version", required=True)
    parser.add_argument("--start-time", required=True)
    parser.add_argument("--end-time", required=True)
    parser.add_argument("--aq-source", default="openweathermap")
    parser.add_argument("--weather-source", default="open-meteo")
    parser.add_argument("--git-commit", required=True)
    parser.add_argument("--grid-path", default="/app/config/research-grid.json")
    parser.add_argument("--output-root", default="/output")
    args = parser.parse_args(argv)
    start = parse_utc(args.start_time)
    end = parse_utc(args.end_time)
    if end <= start:
        parser.error("--end-time must be after --start-time")
    if start.minute or start.second or start.microsecond or end.minute or end.second or end.microsecond:
        parser.error("snapshot bounds must align to whole UTC hours")
    if not args.git_commit or args.git_commit == "unknown":
        parser.error("--git-commit must identify the source revision")
    return Settings(
        dataset_id=args.dataset_id,
        grid_version=args.grid_version,
        start=start,
        end=end,
        aq_source=args.aq_source,
        weather_source=args.weather_source,
        git_commit=args.git_commit,
        grid_path=Path(args.grid_path),
        output_root=Path(args.output_root),
    )


def parse_utc(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def database_connection() -> psycopg.Connection[Any]:
    required = ("DB_HOST", "DB_USER", "DB_PASS", "DB_NAME")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"missing database environment: {', '.join(missing)}")
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASS"],
        dbname=os.environ["DB_NAME"],
        row_factory=dict_row,
    )


def load_grid(settings: Settings) -> dict[str, Any]:
    grid = json.loads(settings.grid_path.read_text(encoding="utf-8"))
    if grid.get("version") != settings.grid_version:
        raise RuntimeError("configured grid version does not match --grid-version")
    points = grid.get("points", [])
    codes = [point["id"] for point in points]
    if len(points) != 25 or len(set(codes)) != len(codes):
        raise RuntimeError("green-aqi-v1 requires exactly 25 unique grid points")
    grid["points"] = sorted(points, key=lambda point: point["id"])
    return grid


def fetch_observations(
    connection: psycopg.Connection[Any], settings: Settings
) -> tuple[dict[tuple[str, datetime], dict[str, Any]], dict[tuple[str, datetime], dict[str, Any]], datetime]:
    aq_columns = ", ".join(f"observation.{column}" for column in ("aqi", *POLLUTANTS))
    weather_columns = ", ".join(f"observation.{column}" for column in WEATHER_FIELDS)
    common_where = """
      observation.source = %s
      AND point.grid_version = %s
      AND observation.source_observed_at >= %s
      AND observation.source_observed_at < %s
      AND observation.source_observed_at = date_trunc('hour', observation.source_observed_at)
    """
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute(
            f"""
            SELECT point.code AS grid_point_code, observation.source_observed_at, {aq_columns},
                   observation.ingested_at
            FROM air_quality_observations observation
            JOIN aq_grid_points point ON point.id = observation.grid_point_id
            WHERE {common_where}
            ORDER BY point.code, observation.source_observed_at
            """,
            (settings.aq_source, settings.grid_version, settings.start, settings.end),
        )
        aq_rows = cursor.fetchall()
        cursor.execute(
            f"""
            SELECT point.code AS grid_point_code, observation.source_observed_at, {weather_columns},
                   observation.ingested_at
            FROM weather_observations observation
            JOIN aq_grid_points point ON point.id = observation.grid_point_id
            WHERE {common_where}
            ORDER BY point.code, observation.source_observed_at
            """,
            (settings.weather_source, settings.grid_version, settings.start, settings.end),
        )
        weather_rows = cursor.fetchall()

    aq = unique_index(aq_rows, "air quality")
    weather = unique_index(weather_rows, "weather")
    ingested = [row["ingested_at"] for row in (*aq_rows, *weather_rows)]
    if not ingested:
        raise RuntimeError("no observations found for snapshot")
    return aq, weather, max(ingested).astimezone(timezone.utc)


def unique_index(
    rows: Iterable[dict[str, Any]], label: str
) -> dict[tuple[str, datetime], dict[str, Any]]:
    result: dict[tuple[str, datetime], dict[str, Any]] = {}
    for row in rows:
        timestamp = row["source_observed_at"].astimezone(timezone.utc)
        key = (row["grid_point_code"], timestamp)
        if key in result:
            raise RuntimeError(f"duplicate {label} key: {key}")
        result[key] = row
    return result


def expected_keys(grid: dict[str, Any], settings: Settings) -> Iterable[tuple[dict[str, Any], datetime]]:
    for point in grid["points"]:
        timestamp = settings.start
        while timestamp < settings.end:
            yield point, timestamp
            timestamp += CADENCE


def temporal_features(timestamp: datetime) -> dict[str, Any]:
    hour = timestamp.hour
    day_of_week = timestamp.weekday()
    return {
        "hour": hour,
        "day_of_week": day_of_week,
        "is_weekend": day_of_week >= 5,
        "hour_sin": math.sin(2 * math.pi * hour / 24),
        "hour_cos": math.cos(2 * math.pi * hour / 24),
        "day_sin": math.sin(2 * math.pi * day_of_week / 7),
        "day_cos": math.cos(2 * math.pi * day_of_week / 7),
    }


def build_rows(
    grid: dict[str, Any],
    settings: Settings,
    aq_index: dict[tuple[str, datetime], dict[str, Any]],
    weather_index: dict[tuple[str, datetime], dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    aq_rows: list[dict[str, Any]] = []
    weather_rows: list[dict[str, Any]] = []
    for point, timestamp in expected_keys(grid, settings):
        key = (point["id"], timestamp)
        aq = aq_index.get(key)
        weather = weather_index.get(key)
        common = {
            "timestamp": timestamp,
            "grid_point_code": point["id"],
            "latitude": float(point["lat"]),
            "longitude": float(point["lon"]),
            **temporal_features(timestamp),
        }
        aq_rows.append(
            {
                **common,
                "source": settings.aq_source,
                "is_missing": aq is None,
                "weather_is_missing": weather is None,
                "aqi": None if aq is None else aq["aqi"],
                **{column: None if aq is None else aq[column] for column in POLLUTANTS},
            }
        )
        weather_rows.append(
            {
                **common,
                "source": settings.weather_source,
                "is_missing": weather is None,
                **{
                    column: None if weather is None else weather[column]
                    for column in WEATHER_FIELDS
                },
            }
        )
    return aq_rows, weather_rows


def write_parquet(path: Path, rows: list[dict[str, Any]], schema: pa.Schema) -> None:
    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(
        table,
        path,
        compression="zstd",
        compression_level=9,
        use_dictionary=False,
        write_statistics=True,
        data_page_version="2.0",
        version="2.6",
        row_group_size=4096,
        store_schema=True,
    )


def common_fields() -> list[pa.Field]:
    return [
        pa.field("timestamp", pa.timestamp("ms", tz="UTC"), nullable=False),
        pa.field("grid_point_code", pa.string(), nullable=False),
        pa.field("latitude", pa.float64(), nullable=False),
        pa.field("longitude", pa.float64(), nullable=False),
        pa.field("hour", pa.int8(), nullable=False),
        pa.field("day_of_week", pa.int8(), nullable=False),
        pa.field("is_weekend", pa.bool_(), nullable=False),
        pa.field("hour_sin", pa.float64(), nullable=False),
        pa.field("hour_cos", pa.float64(), nullable=False),
        pa.field("day_sin", pa.float64(), nullable=False),
        pa.field("day_cos", pa.float64(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
        pa.field("is_missing", pa.bool_(), nullable=False),
    ]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def write_snapshot(
    directory: Path,
    settings: Settings,
    grid: dict[str, Any],
    aq_rows: list[dict[str, Any]],
    weather_rows: list[dict[str, Any]],
    generation_timestamp: datetime,
) -> dict[str, Any]:
    directory.mkdir(parents=True)
    canonical_json(directory / "grid.json", grid)
    aq_schema = pa.schema(
        common_fields()
        + [pa.field("weather_is_missing", pa.bool_(), nullable=False)]
        + [pa.field("aqi", pa.int16())]
        + [pa.field(column, pa.float64()) for column in POLLUTANTS]
    )
    weather_schema = pa.schema(
        common_fields() + [pa.field(column, pa.float64()) for column in WEATHER_FIELDS]
    )
    write_parquet(directory / "air_quality.parquet", aq_rows, aq_schema)
    write_parquet(directory / "weather.parquet", weather_rows, weather_schema)

    missing_aq = sum(row["is_missing"] for row in aq_rows)
    missing_weather = sum(row["is_missing"] for row in weather_rows)
    readme = f"""# Green-AQI Dataset v1

Immutable hourly research snapshot for `{settings.grid_version}`.

- Interval: `{settings.start.isoformat()}` (inclusive) to `{settings.end.isoformat()}` (exclusive)
- Grid points: `{len(grid['points'])}`
- Cadence: `1 hour`
- Rows per table: `{len(aq_rows)}`
- AQ source: `{settings.aq_source}`
- Weather source: `{settings.weather_source}`
- Missing AQ rows: `{missing_aq}`
- Missing weather rows: `{missing_weather}`

Missing values are flagged and preserved. No interpolation is performed. Temporal
features are derived only from each row's timestamp. The split for model training
must be chronological and is intentionally not encoded in this snapshot.
"""
    (directory / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    checksums = {
        name: sha256(directory / name)
        for name in ("grid.json", "air_quality.parquet", "weather.parquet", "README.md")
    }
    metadata = {
        "dataset_id": settings.dataset_id,
        "schema_version": SCHEMA_VERSION,
        "grid_version": settings.grid_version,
        "sources": {"air_quality": settings.aq_source, "weather": settings.weather_source},
        "start_time": settings.start.isoformat(),
        "end_time": settings.end.isoformat(),
        "end_time_semantics": "exclusive",
        "cadence": "1 hour",
        "record_count": {"air_quality": len(aq_rows), "weather": len(weather_rows)},
        "git_commit": settings.git_commit,
        "generation_timestamp": generation_timestamp.isoformat(),
        "checksums_sha256": checksums,
        "missing_data_statistics": {
            "air_quality": {"count": missing_aq, "rate": missing_aq / len(aq_rows)},
            "weather": {"count": missing_weather, "rate": missing_weather / len(weather_rows)},
        },
        "quality": {
            "duplicate_keys": {"air_quality": 0, "weather": 0},
            "future_leakage": False,
            "interpolation_applied": False,
        },
        "parquet_writer": {"library": "pyarrow", "version": pa.__version__},
    }
    canonical_json(directory / "metadata.json", metadata)
    return metadata


def publish_immutable(staged: Path, destination: Path) -> str:
    names = ("metadata.json", "grid.json", "air_quality.parquet", "weather.parquet", "README.md")
    if destination.exists():
        changed = [name for name in names if not (destination / name).exists() or sha256(staged / name) != sha256(destination / name)]
        if changed:
            raise RuntimeError(
                f"immutable dataset {destination.name} already exists with different files: {', '.join(changed)}"
            )
        return "unchanged"
    staged.rename(destination)
    return "created"


def main(argv: list[str]) -> int:
    settings = parse_args(argv)
    grid = load_grid(settings)
    settings.output_root.mkdir(parents=True, exist_ok=True)
    with database_connection() as connection:
        aq, weather, generation_timestamp = fetch_observations(connection, settings)
    aq_rows, weather_rows = build_rows(grid, settings, aq, weather)
    with tempfile.TemporaryDirectory(prefix=f".{settings.dataset_id}-", dir=settings.output_root) as temp:
        staged = Path(temp) / settings.dataset_id
        metadata = write_snapshot(
            staged, settings, grid, aq_rows, weather_rows, generation_timestamp
        )
        status = publish_immutable(staged, settings.output_root / settings.dataset_id)
    print(
        json.dumps(
            {
                "event": "dataset_built",
                "dataset_id": settings.dataset_id,
                "status": status,
                "record_count": metadata["record_count"],
                "missing_data_statistics": metadata["missing_data_statistics"],
                "checksums_sha256": metadata["checksums_sha256"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        print(json.dumps({"event": "dataset_build_failed", "message": str(error)}), file=sys.stderr)
        raise SystemExit(1)
