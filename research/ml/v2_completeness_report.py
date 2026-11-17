#!/usr/bin/env python3
"""Completeness report for the running safe-selector v2 prospective window (counts only).

Safe to run during the embargo: it never reads a PM2.5 value, prediction or outcome.
It counts, per UTC day of the window so far:
  - forecast artifacts: due / present / ok / degraded origins and degraded reasons;
  - live inputs taken from whole-hour (backfilled, revised) rows (expected 0);
  - first-release outcome coverage: grid-hours that have a row under the pinned
    first-release rule (research/sql/aq_first_release_hourly.sql), selecting only
    grid code and target hour;
  - whole-hour OpenWeather rows written inside the AQ backfill freeze (expected 0);
  - age of the newest live collector row;
  - OWM revision-study snapshots per day (file count, files with errors or
    fewer than 25 points); snapshot values are never read into the report.
A degraded origin removes all 75 keys of that origin from scoring, and collector
gaps tend to cluster in bad weather, so problems should be fixed while the window runs.
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from evaluate_safe_selector import load_json, utc
from freeze_first_release import first_release_select
from protocol_lock import FIRST_RELEASE_SQL, default_repo_root

GRID_POINTS = 25
RUNNER_GRACE = timedelta(hours=2)  # an origin is "due" once the runner had time to finalize it
OUTCOME_COVERAGE_WARN = 0.95
FREEZE_START = datetime(2026, 11, 16, tzinfo=timezone.utc)


def day(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d")


def is_whole_hour(moment: datetime) -> bool:
    return moment.minute == 0 and moment.second == 0 and moment.microsecond == 0


def artifact_counts(forecasts_dir: Path, start: datetime, end: datetime, now: datetime) -> dict[str, Any]:
    due_end = min(end, now - RUNNER_GRACE)
    per_day: dict[str, Counter] = defaultdict(Counter)
    reasons: Counter = Counter()
    missing: list[str] = []
    whole_hour_inputs = aq_inputs = 0
    origin = start
    while origin < due_end:
        stats = per_day[day(origin)]
        stats["due"] += 1
        path = forecasts_dir / f"{origin.strftime('%Y%m%dT%H0000Z')}.json"
        if not path.exists():
            missing.append(origin.isoformat())
        else:
            record = load_json(path)  # blinded artifact: inputs and forecasts only, no outcome
            status = record.get("run_status", "ok")
            stats["present"] += 1
            stats[status] += 1
            if status == "degraded":
                reasons[str(record.get("degraded_reason", "unknown"))[:120]] += 1
            for item in record.get("input_provenance", []):
                if "aq_source_observed_at" in item:
                    aq_inputs += 1
                    whole_hour_inputs += is_whole_hour(utc(item["aq_source_observed_at"]))
        origin += timedelta(hours=1)
    return {
        "per_day": {key: dict(value) for key, value in sorted(per_day.items())},
        "missing_origins": missing,
        "degraded_reasons": dict(reasons),
        "aq_inputs": aq_inputs,
        "whole_hour_aq_inputs": whole_hour_inputs,
    }


def snapshot_counts(revision_dir: Path, start: datetime, now: datetime) -> dict[str, Any]:
    """Hourly OWM revision snapshots: files per day and files with errors (structure only)."""
    per_day: dict[str, Counter] = defaultdict(Counter)
    newest = None
    for path in sorted(revision_dir.glob("*.json.gz")):
        fetched = datetime.strptime(path.name[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        if fetched < start - timedelta(days=1):
            continue
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
        stats = per_day[day(fetched)]
        stats["files"] += 1
        if payload.get("errors") or len(payload.get("points", {})) != GRID_POINTS:
            stats["files_with_errors"] += 1
        newest = fetched
    return {
        "per_day": {key: dict(value) for key, value in sorted(per_day.items())},
        "newest_snapshot_age_minutes": None if newest is None else round((now - newest).total_seconds() / 60, 1),
    }


def database_counts(repo_root: Path, codes: list[str], start: datetime, end: datetime, now: datetime) -> dict[str, Any]:
    from prospective_forecast import database_connection

    select_sql = first_release_select((repo_root / FIRST_RELEASE_SQL).read_text(encoding="utf-8"))
    first_target = start + timedelta(hours=1)
    last_target = min(end + timedelta(hours=3), now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    with database_connection() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        # Only code and target hour are selected; pm2_5 is never read.
        cursor.execute(
            "SELECT date_trunc('day', target_hour), count(*) FROM (SELECT grid_point_code, target_hour FROM ("
            + select_sql + ") AS first_release) AS keys"
            " WHERE grid_point_code = ANY(%s) AND target_hour >= %s AND target_hour < %s GROUP BY 1",
            (codes, first_target, last_target),
        )
        covered = {day(row[0].astimezone(timezone.utc)): int(row[1]) for row in cursor.fetchall()}
        cursor.execute(
            "SELECT count(*) FROM air_quality_observations WHERE source = 'openweathermap'"
            " AND source_observed_at = date_trunc('hour', source_observed_at) AND source_observed_at >= %s",
            (FREEZE_START,),
        )
        whole_hour_rows = int(cursor.fetchone()[0])
        cursor.execute(
            "SELECT max(source_observed_at) FROM air_quality_observations WHERE source = 'openweathermap'"
            " AND source_observed_at <> date_trunc('hour', source_observed_at)"
        )
        newest = cursor.fetchone()[0]
    expected: Counter = Counter()
    target = first_target
    while target < last_target:
        expected[day(target)] += len(codes)
        target += timedelta(hours=1)
    coverage = {
        key: {"covered": covered.get(key, 0), "expected": count, "rate": covered.get(key, 0) / count}
        for key, count in sorted(expected.items())
    }
    return {
        "first_release_outcome_coverage": coverage,
        "whole_hour_rows_since_freeze_start": whole_hour_rows,
        "newest_live_row_age_minutes": None if newest is None else round((now - newest).total_seconds() / 60, 1),
    }


def attention(report: dict[str, Any]) -> list[str]:
    notes = []
    artifacts = report["artifacts"]
    if artifacts["missing_origins"]:
        notes.append(f"{len(artifacts['missing_origins'])} due origin(s) have no artifact")
    degraded = sum(stats.get("degraded", 0) for stats in artifacts["per_day"].values())
    if degraded:
        notes.append(f"{degraded} degraded origin(s): {artifacts['degraded_reasons']}")
    if artifacts["whole_hour_aq_inputs"]:
        notes.append(f"{artifacts['whole_hour_aq_inputs']} live input(s) came from whole-hour (revised) rows")
    database = report.get("database")
    if database:
        if database["whole_hour_rows_since_freeze_start"]:
            notes.append(f"{database['whole_hour_rows_since_freeze_start']} whole-hour AQ row(s) written inside the backfill freeze")
        age = database["newest_live_row_age_minutes"]
        if age is None or age > 45:
            notes.append(f"newest live collector row is {age} minutes old")
        low = {k: round(v["rate"], 3) for k, v in database["first_release_outcome_coverage"].items()
               if v["rate"] < OUTCOME_COVERAGE_WARN and k != day(utc(report["generated_at"]))}
        if low:
            notes.append(f"outcome coverage below {OUTCOME_COVERAGE_WARN:.0%} on {low}")
    snapshots = report.get("revision_snapshots")
    if snapshots:
        age = snapshots["newest_snapshot_age_minutes"]
        if age is None or age > 120:
            notes.append(f"newest OWM revision snapshot is {age} minutes old (hourly cron)")
        generated = utc(report["generated_at"])
        recent_days = {day(generated), day(generated - timedelta(days=1))}
        errors = sum(stats.get("files_with_errors", 0) for key, stats in snapshots["per_day"].items() if key in recent_days)
        if errors:
            notes.append(f"{errors} OWM revision snapshot file(s) with errors or missing points (today/yesterday)")
    return notes


def summary_text(report: dict[str, Any]) -> str:
    lines = [f"Green-AQI v2 prospective window: completeness report (counts only, no PM2.5 values)",
             f"generated {report['generated_at']}; window {report['window']['start']} -> {report['window']['end']}", ""]
    notes = report["attention"]
    lines.append("ATTENTION:" if notes else "No problems found.")
    lines += [f"  - {note}" for note in notes]
    lines += ["", "day         due  ok  degraded  outcome-coverage"]
    coverage = (report.get("database") or {}).get("first_release_outcome_coverage", {})
    for key in sorted(set(report["artifacts"]["per_day"]) | set(coverage)):
        stats = report["artifacts"]["per_day"].get(key, {})
        cov = coverage.get(key)
        cov_text = "-" if cov is None else f"{cov['covered']}/{cov['expected']} ({cov['rate']:.1%})"
        lines.append(f"{key}  {stats.get('due', 0):>4} {stats.get('ok', 0):>3} {stats.get('degraded', 0):>9}  {cov_text}")
    artifacts = report["artifacts"]
    lines += ["", f"whole-hour live inputs: {artifacts['whole_hour_aq_inputs']} of {artifacts['aq_inputs']}"]
    if report.get("database"):
        database = report["database"]
        lines.append(f"whole-hour AQ rows since {FREEZE_START.date()}: {database['whole_hour_rows_since_freeze_start']}")
        lines.append(f"newest live collector row: {database['newest_live_row_age_minutes']} min old")
    if report.get("revision_snapshots"):
        snapshots = report["revision_snapshots"]
        per_day = ", ".join(f"{k}: {v.get('files', 0)} ({v.get('files_with_errors', 0)} err)" for k, v in snapshots["per_day"].items())
        lines.append(f"OWM revision snapshots per day: {per_day}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=Path("protocols/safe-selector-v2-prospective.json"))
    parser.add_argument("--forecasts-dir", type=Path, default=Path("/forecasts/origins-v2"))
    parser.add_argument("--grid-path", type=Path, default=Path("/app/config/research-grid.json"))
    parser.add_argument("--repo-root", type=Path, default=default_repo_root())
    parser.add_argument("--no-database", action="store_true", help="artifact counts only")
    parser.add_argument("--revision-dir", type=Path, help="OWM revision snapshot directory (structure is checked, values unused)")
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    window = load_json(args.protocol)["future_window"]
    start, end = utc(window["origin_start_inclusive"]), utc(window["origin_end_exclusive"])
    codes = sorted(point["id"] for point in load_json(args.grid_path)["points"])
    if len(codes) != GRID_POINTS:
        raise RuntimeError(f"expected {GRID_POINTS} grid points, found {len(codes)}")
    report: dict[str, Any] = {
        "generated_at": now.isoformat(),
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "artifacts": artifact_counts(args.forecasts_dir, start, end, now),
        "database": None if args.no_database else database_counts(args.repo_root, codes, start, end, now),
        "revision_snapshots": None if args.revision_dir is None else snapshot_counts(args.revision_dir, start, now),
    }
    report["attention"] = attention(report)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(summary_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
