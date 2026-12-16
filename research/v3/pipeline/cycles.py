"""Summarize only collector cycle metadata from Docker logs on stdin."""

import json
import sys
from datetime import timedelta

from .events import stamp, utc


def summarize(lines, now, interval_minutes=15):
    now = utc(now)
    period = timedelta(minutes=interval_minutes)
    cycles = {"air_quality": {}, "weather": {}}
    for line in lines:
        start = line.find('{"event":')
        if start < 0:
            continue
        try:
            row, _ = json.JSONDecoder().raw_decode(line[start:])
        except ValueError:
            continue
        source = row.get("source")
        if source not in cycles or row.get("event") not in (
            "collection_completed",
            "collection_failed",
        ):
            continue
        t = utc(row["timestamp"])
        cycles[source][t] = (
            row["event"] == "collection_completed"
            and row.get("successful_grid_points") == 25
            and row.get("failed_grid_points") == 0
        )
    report = {}
    for name, values in cycles.items():
        last = sorted(values)[-2:]
        ok = (
            len(last) == 2
            and all(values[t] for t in last)
            and timedelta() <= now - last[-1] <= period * 1.5
            and period * 0.5 <= last[1] - last[0] <= period * 1.5
        )
        report[name] = {
            "last_two": [{"at": stamp(t), "complete": values[t]} for t in last],
            "recent_two_complete": ok,
        }
    return {
        "checked_at": stamp(now),
        "interval_minutes": interval_minutes,
        "observations": report,
    }


def health_report(lines):
    health = json.loads(next(lines))
    coverage = json.loads(next(lines))
    events = list(lines)
    results = {}
    for source, key in [("air_quality", "aqInterval"), ("weather", "weatherInterval")]:
        period = health[key]
        if period <= 0:
            raise ValueError("invalid collection interval")
        results[source] = summarize(events, health["checkedAt"], period)[
            "observations"
        ][source]
    healthy = (
        health["status"] == "ok"
        and health["grids"] == 25
        and all(
            health[k] == 0
            for k in ("aqMissing", "weatherMissing", "aqStale", "weatherStale")
        )
        and all(c["recent_two_complete"] for c in results.values())
    )
    return {
        "health": health,
        "coverage_diagnostic": coverage,
        "cycles": results,
        "observation_check_passed": healthy,
    }


if __name__ == "__main__":
    report = health_report(sys.stdin)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["observation_check_passed"] else 1)
