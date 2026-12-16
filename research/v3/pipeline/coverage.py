"""Read-only shadow windows. Never emit a forecast or replace missing values."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .events import stamp, utc
from .features import HOUR, Missing, asof, build


def coverage(db, grid, start, end):
    start, end = utc(start), utc(end)
    if start >= end or any(t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("expected increasing hourly bounds")
    nodes = [p["id"] for p in grid["points"]]
    if not nodes or len(set(nodes)) != len(nodes):
        raise ValueError("invalid grid")
    sources = {"aq": "openweathermap", "weather": "open-meteo"}
    totals = {k: 0 for k in sources}
    by_grid = {g: dict.fromkeys(sources, 0) for g in nodes}
    windows = 0
    ready = 0
    origin = start
    while origin < end:
        windows += 1
        complete = True
        for g in nodes:
            for k, source in sources.items():
                for h in range(-23, 4 if k == "weather" else 1):
                    try:
                        asof(db, g, source, origin + h * HOUR, origin, k == "weather")
                    except Missing:
                        complete = False
                        break
                else:
                    totals[k] += 1
                    by_grid[g][k] += 1
        if complete:
            build(
                db,
                grid,
                origin,
                aq_source=sources["aq"],
                weather_source=sources["weather"],
            )
            ready += 1
        origin += HOUR
    return {
        "start": stamp(start),
        "end_exclusive": stamp(end),
        "origins": windows,
        "grid_origins": len(nodes) * windows,
        "complete_by_source": totals,
        "complete_by_grid": by_grid,
        "all_grid_ready": ready,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    parser.add_argument("grid", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    with closing(
        sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        print(
            json.dumps(
                coverage(db, json.loads(args.grid.read_text()), args.start, args.end),
                indent=2,
            )
        )
