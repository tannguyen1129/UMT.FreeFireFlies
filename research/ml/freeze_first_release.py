#!/usr/bin/env python3
"""Freeze first-release PM2.5 outcomes (view aq_first_release_hourly) into an immutable snapshot.

Output matches the dataset-builder layout (air_quality.parquet + metadata.json with
checksums), so evaluators read it like any other snapshot. Refuses to run before
the protocol's evaluation_opens and refuses to overwrite.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from evaluate_safe_selector import canonical_json, load_json, sha256, utc
from prospective_forecast import database_connection

SCHEMA = pa.schema([
    ("timestamp", pa.timestamp("ms", tz="UTC")),
    ("grid_point_code", pa.string()),
    ("pm2_5", pa.float64()),
    ("is_missing", pa.bool_()),
    ("source_observed_at", pa.timestamp("ms", tz="UTC")),
])


def hours(start: datetime, end: datetime) -> list[datetime]:
    out, cursor = [], start
    while cursor < end:
        out.append(cursor)
        cursor += timedelta(hours=1)
    return out


def snapshot_rows(found: dict[tuple[str, datetime], tuple[float, datetime]], codes: list[str], targets: list[datetime]) -> list[dict]:
    """Dense grid x hour table; absent hours are explicit is_missing rows."""
    rows = []
    for target in targets:
        for code in codes:
            value = found.get((code, target))
            rows.append({
                "timestamp": target, "grid_point_code": code,
                "pm2_5": None if value is None else value[0],
                "is_missing": value is None,
                "source_observed_at": None if value is None else value[1],
            })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=Path("/app/protocols/safe-selector-v2-prospective.json"))
    parser.add_argument("--grid-path", type=Path, default=Path("/grid.json"))
    parser.add_argument("--dataset-id", default="green-aqi-v6-first-release")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"snapshot already exists and is immutable: {args.output_dir}")
    window = load_json(args.protocol)["future_window"]
    if datetime.now(timezone.utc) < utc(window["evaluation_opens"]):
        raise RuntimeError(f"embargoed until {window['evaluation_opens']}")
    start = utc(window["origin_start_inclusive"]) + timedelta(hours=1)
    end = utc(window["origin_end_exclusive"]) + timedelta(hours=3)
    codes = sorted(point["id"] for point in load_json(args.grid_path)["points"])

    with database_connection() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute(
            "SELECT grid_point_code, target_hour, pm2_5, source_observed_at FROM aq_first_release_hourly"
            " WHERE grid_point_code = ANY(%s) AND target_hour >= %s AND target_hour < %s AND pm2_5 IS NOT NULL",
            (codes, start, end),
        )
        found = {(code, t.astimezone(timezone.utc)): (float(v), s.astimezone(timezone.utc)) for code, t, v, s in cursor.fetchall()}

    rows = snapshot_rows(found, codes, hours(start, end))
    args.output_dir.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), args.output_dir / "air_quality.parquet")
    missing = sum(row["is_missing"] for row in rows)
    canonical_json(args.output_dir / "metadata.json", {
        "dataset_id": args.dataset_id,
        "definition": "view aq_first_release_hourly (research/sql/aq_first_release_hourly.sql)",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": args.git_commit,
        "checksums_sha256": {"air_quality.parquet": sha256(args.output_dir / "air_quality.parquet")},
        "missing_data_statistics": {"air_quality": {"count": missing, "rate": missing / len(rows)}},
    })
    print(json.dumps({"dataset_id": args.dataset_id, "rows": len(rows), "missing": missing}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
