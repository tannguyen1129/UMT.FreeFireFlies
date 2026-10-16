#!/usr/bin/env python3
"""Build the immutable seven-day matched traffic pilot dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq


DATA_START = datetime(2026, 9, 15, 16, tzinfo=timezone.utc)
DATA_END = datetime(2026, 9, 23, 18, tzinfo=timezone.utc)
TRAFFIC_START = datetime(2026, 9, 16, 16, tzinfo=timezone.utc)
TRAFFIC_END = datetime(2026, 9, 23, 15, tzinfo=timezone.utc)
SUPPORTED_GRIDS = 22
EXPECTED_TRAFFIC_ROWS = SUPPORTED_GRIDS * 167


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dataset", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--dataset-id", default="green-aqi-v3-traffic-v1")
    parser.add_argument("--git-commit", required=True)
    return parser.parse_args()


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_traffic_rows(rows: list[dict[str, Any]], expected_rows: int) -> None:
    if len(rows) != expected_rows:
        raise RuntimeError(f"expected {expected_rows} matched traffic rows, got {len(rows)}")
    if any(row["sample_count"] != 2 for row in rows):
        raise RuntimeError("every matched traffic hour must contain two samples")


def load_traffic() -> list[dict[str, Any]]:
    connection = psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASS"],
    )
    query = """
        SELECT p.code AS grid_point_code,
               date_trunc('hour', t.source_observed_at) AS timestamp,
               avg(t.current_speed_kph) AS current_speed_kph,
               avg(t.free_flow_speed_kph) AS free_flow_speed_kph,
               avg(t.congestion_ratio) AS congestion_ratio,
               avg(t.confidence) AS confidence,
               bool_or(t.road_closure)::int AS road_closure,
               count(*) AS sample_count
        FROM traffic_observations t
        JOIN aq_grid_points p ON p.id = t.grid_point_id
        WHERE t.source = 'tomtom'
          AND t.source_observed_at >= %s
          AND t.source_observed_at < %s
        GROUP BY p.code, date_trunc('hour', t.source_observed_at)
        ORDER BY p.code, timestamp
    """
    try:
        with connection.cursor(row_factory=psycopg.rows.dict_row) as cursor:
            cursor.execute(query, (TRAFFIC_START, TRAFFIC_END))
            rows = list(cursor.fetchall())
    finally:
        connection.close()
    validate_traffic_rows(rows, EXPECTED_TRAFFIC_ROWS)
    return rows


def filter_source_table(path: Path, grids: set[str]) -> pa.Table:
    table = pq.read_table(path)
    timestamps = table.column("timestamp")
    mask = pc.and_(
        pc.and_(pc.greater_equal(timestamps, DATA_START), pc.less(timestamps, DATA_END)),
        pc.is_in(table.column("grid_point_code"), value_set=pa.array(sorted(grids))),
    )
    return table.filter(mask)


def write_parquet(table: pa.Table, path: Path) -> None:
    pq.write_table(
        table,
        path,
        compression="zstd",
        compression_level=9,
        use_dictionary=False,
        version="2.6",
        data_page_version="2.0",
        row_group_size=4096,
    )


def main() -> int:
    args = parse_args()
    destination = args.output_root / args.dataset_id
    if destination.exists():
        raise RuntimeError(f"dataset already exists and is immutable: {destination}")

    traffic_rows = load_traffic()
    grids = {row["grid_point_code"] for row in traffic_rows}
    if len(grids) != SUPPORTED_GRIDS:
        raise RuntimeError(f"expected {SUPPORTED_GRIDS} supported grids, got {len(grids)}")

    destination.mkdir(parents=True)
    aq = filter_source_table(args.source_dataset / "air_quality.parquet", grids)
    weather = filter_source_table(args.source_dataset / "weather.parquet", grids)
    expected_environment_rows = SUPPORTED_GRIDS * 194
    if aq.num_rows != expected_environment_rows or weather.num_rows != expected_environment_rows:
        raise RuntimeError("AQ/weather rows do not cover the matched feature and target window")
    write_parquet(aq, destination / "air_quality.parquet")
    write_parquet(weather, destination / "weather.parquet")

    traffic_schema = pa.schema(
        [
            pa.field("grid_point_code", pa.string(), nullable=False),
            pa.field("timestamp", pa.timestamp("ms", tz="UTC"), nullable=False),
            pa.field("current_speed_kph", pa.float64(), nullable=False),
            pa.field("free_flow_speed_kph", pa.float64(), nullable=False),
            pa.field("congestion_ratio", pa.float64(), nullable=False),
            pa.field("confidence", pa.float64(), nullable=False),
            pa.field("road_closure", pa.int8(), nullable=False),
            pa.field("sample_count", pa.int8(), nullable=False),
        ]
    )
    write_parquet(
        pa.Table.from_pylist(traffic_rows, schema=traffic_schema),
        destination / "traffic.parquet",
    )
    shutil.copyfile(args.source_dataset / "grid.json", destination / "grid.json")
    (destination / "README.md").write_text(
        "# green-aqi-v3-traffic-v1\n\nMatched seven-day TomTom traffic pilot; 22 supported grids.\n",
        encoding="utf-8",
    )

    checksums = {
        path.name: sha256(path)
        for path in sorted(destination.iterdir())
        if path.name != "metadata.json"
    }
    parent = json.loads((args.source_dataset / "metadata.json").read_text(encoding="utf-8"))
    metadata = {
        "dataset_id": args.dataset_id,
        "schema_version": "green-aqi-traffic-pilot-v1",
        "parent_dataset_id": parent["dataset_id"],
        "grid_version": parent["grid_version"],
        "grid_count": SUPPORTED_GRIDS,
        "cadence": "1 hour",
        "start_time": DATA_START.isoformat(),
        "end_time": DATA_END.isoformat(),
        "end_time_semantics": "exclusive",
        "traffic_origin_start": TRAFFIC_START.isoformat(),
        "traffic_origin_end": TRAFFIC_END.isoformat(),
        "traffic_origin_end_semantics": "exclusive",
        "sources": {"air_quality": "openweathermap", "weather": "open-meteo", "traffic": "tomtom"},
        "record_count": {"air_quality": aq.num_rows, "weather": weather.num_rows, "traffic": len(traffic_rows)},
        "traffic_samples_per_hour": 2,
        "traffic_aggregation": "hourly arithmetic mean; closure boolean OR",
        "quality": {"matched_grid_hours": len(traffic_rows), "interpolation_applied": False, "future_leakage": False},
        "git_commit": args.git_commit,
        "checksums_sha256": checksums,
    }
    canonical_json(destination / "metadata.json", metadata)
    print(json.dumps({"event": "traffic_dataset_built", "dataset_id": args.dataset_id, "record_count": metadata["record_count"], "checksums_sha256": checksums}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"event": "traffic_dataset_failed", "message": str(error)}))
        raise SystemExit(1)
