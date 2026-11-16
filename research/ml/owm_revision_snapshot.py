#!/usr/bin/env python3
"""Hourly snapshot of OWM air_pollution/history for the research grid, to measure revisions.

Each run fetches the last LOOKBACK hours for every grid point and writes one gzip JSON
file named by fetch time. Comparing the same target hour across files (and against the
first-release view aq_first_release_hourly) shows how much and how late OWM revises.

Writes files only, never the database: the live runner reads openweathermap rows and
must not see revised values during a prospective window. The API key is read from
OWM_API_KEY and never logged.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from prospective_forecast import load_json, retry_call

URL = "https://api.openweathermap.org/data/2.5/air_pollution/history"
LOOKBACK = timedelta(days=7)


def parse_history(payload: dict) -> list[list]:
    """[[unix_dt, pm2_5], ...] for whole-hour rows only."""
    return [[item["dt"], item["components"]["pm2_5"]] for item in payload.get("list", []) if item["dt"] % 3600 == 0]


def fetch(point: dict, start: datetime, end: datetime, key: str) -> list[list]:
    query = urllib.parse.urlencode({"lat": point["lat"], "lon": point["lon"], "start": int(start.timestamp()),
                                    "end": int(end.timestamp()), "appid": key})
    with urllib.request.urlopen(f"{URL}?{query}", timeout=30) as response:
        return parse_history(json.load(response))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grid-path", type=Path, default=Path("/grid.json"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    key = os.environ["OWM_API_KEY"]
    fetched_at = datetime.now(timezone.utc)
    points, errors = {}, {}
    for point in sorted(load_json(args.grid_path)["points"], key=lambda p: p["id"]):
        try:
            points[point["id"]] = retry_call(lambda: fetch(point, fetched_at - LOOKBACK, fetched_at, key), attempts=3)
        except Exception as error:  # record the type only; messages could carry the request URL
            errors[point["id"]] = type(error).__name__
        time.sleep(0.5)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / f"{fetched_at.strftime('%Y%m%dT%H%M%SZ')}.json.gz"
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as output:
        json.dump({"fetched_at": fetched_at.isoformat(), "lookback_hours": int(LOOKBACK / timedelta(hours=1)),
                   "points": points, "errors": errors}, output, separators=(",", ":"))
    temporary.replace(path)
    print(json.dumps({"event": "owm_revision_snapshot", "file": path.name, "points": len(points), "errors": errors}))
    return 0 if points else 1


if __name__ == "__main__":
    assert parse_history({"list": [{"dt": 7200, "components": {"pm2_5": 1.5}}, {"dt": 7210, "components": {"pm2_5": 9}}]}) == [[7200, 1.5]]
    raise SystemExit(main())
