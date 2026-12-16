"""Build one deterministic V3 feature artifact or fail before writing."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .events import canonical, sha
from .features import build


def export(database, grid, origin, out):
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        result = build(
            db, grid, origin, aq_source="openweathermap", weather_source="open-meteo"
        )
    data = canonical(result)
    with out.open("x") as f:
        f.write(canonical({"features": result, "sha256": sha(data.encode())}) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    parser.add_argument("grid", type=Path)
    parser.add_argument("origin")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.database, json.loads(args.grid.read_text()), args.origin, args.output)
