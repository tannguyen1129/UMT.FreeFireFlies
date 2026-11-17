#!/usr/bin/env python3
"""Freeze first-release PM2.5 outcomes (view aq_first_release_hourly) into an immutable snapshot.

Output matches the dataset-builder layout (air_quality.parquet + metadata.json with
checksums), so evaluators read it like any other snapshot. Refuses to run before
the protocol's evaluation_opens and refuses to overwrite.

Lock addendum (2026-11-17): refuses to run unless the protocol checksum and every
file pinned in protocols/safe-selector-v2-prospective-lock.json match, and runs the
SELECT from the pinned research/sql/aq_first_release_hourly.sql directly instead of
trusting whatever the database view currently contains. The SQL checksum and lock
checksum are written into metadata.json; the evaluator requires them.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from evaluate_safe_selector import canonical_json, load_json, sha256, utc
from evaluate_selector_v2_prospective import PROTOCOL_SHA256
from prospective_forecast import database_connection
from protocol_lock import DEFAULT_LOCK, FIRST_RELEASE_SQL, default_repo_root, verify_lock

VIEW_PATTERN = re.compile(r"CREATE\s+OR\s+REPLACE\s+VIEW\s+aq_first_release_hourly\s+AS\s+(SELECT\b.*?);\s*\Z", re.S | re.I)


def first_release_select(sql_text: str) -> str:
    """The SELECT body of the pinned view definition (run as a subquery)."""
    match = VIEW_PATTERN.search(sql_text)
    if match is None:
        raise RuntimeError("could not find the aq_first_release_hourly SELECT in the pinned SQL file")
    return match.group(1)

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
    parser.add_argument("--repo-root", type=Path, default=default_repo_root(),
                        help="repository checkout containing the locked files (mount it read-only)")
    parser.add_argument("--lock", type=Path, help="lock addendum (default: <repo-root>/research/ml/protocols/...-lock.json)")
    args = parser.parse_args()
    if args.output_dir.exists():
        raise RuntimeError(f"snapshot already exists and is immutable: {args.output_dir}")
    if sha256(args.protocol) != PROTOCOL_SHA256:
        raise RuntimeError("protocol checksum differs from the registered value")
    lock = verify_lock(args.lock or args.repo_root / DEFAULT_LOCK, args.repo_root, PROTOCOL_SHA256)
    select_sql = first_release_select((args.repo_root / FIRST_RELEASE_SQL).read_text(encoding="utf-8"))
    window = load_json(args.protocol)["future_window"]
    if datetime.now(timezone.utc) < utc(window["evaluation_opens"]):
        raise RuntimeError(f"embargoed until {window['evaluation_opens']}")
    start = utc(window["origin_start_inclusive"]) + timedelta(hours=1)
    end = utc(window["origin_end_exclusive"]) + timedelta(hours=3)
    codes = sorted(point["id"] for point in load_json(args.grid_path)["points"])

    with database_connection() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute(
            "SELECT grid_point_code, target_hour, pm2_5, source_observed_at FROM (" + select_sql + ") AS first_release"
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
        "definition": "SELECT of view aq_first_release_hourly, run from the pinned research/sql/aq_first_release_hourly.sql",
        "definition_sql_sha256": lock["files_sha256"][FIRST_RELEASE_SQL],
        "protocol_sha256": PROTOCOL_SHA256,
        "lock_sha256": lock["lock_sha256"],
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
