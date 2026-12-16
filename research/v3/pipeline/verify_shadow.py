"""Check the last shadow window, retain the first complete one for replay."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .events import canonical, sha, stamp, utc
from .features import HOUR, build
from .shadow import clock, run_times, status


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(db, grid):
    db.row_factory = sqlite3.Row
    last = json.loads(
        db.execute(
            "SELECT report FROM checkpoints ORDER BY started DESC LIMIT 1"
        ).fetchone()[0]
    )
    require(not last["errors"] and last["aq"]["rows"] == 25, "collector error")
    origin = utc(last["coverage"]["origin"])
    require(status(db, grid, origin) == last["coverage"], "shadow feature drift")
    runs = db.execute(
        "SELECT * FROM runs WHERE fetched>=? ORDER BY init",
        (stamp(origin - 48 * HOUR),),
    ).fetchall()
    require(runs, "no recent model run")

    def raw(key):
        body = db.execute("SELECT body FROM payloads WHERE hash=?", (key,)).fetchone()[
            0
        ]
        require(sha(body) == key, "payload drift")
        return json.loads(body)

    raw(last["aq"]["hash"])
    for run in runs:
        init, issued = run_times(raw(run["metadata_hash"]), utc(run["checked"]))
        params = parse_qs(urlsplit(run["request"]).query)
        require(
            stamp(init) == run["init"]
            and stamp(issued) == run["issued"]
            and params["models"] == ["icon_global"]
            and params["run"] == [init.strftime("%Y-%m-%dT%H:%M")],
            "run mismatch",
        )
        require(
            issued <= utc(run["checked"]) <= utc(run["fetched"]), "invalid run order"
        )
        require(len(raw(run["response_hash"])) == 25, "wrong number of points")
        count = db.execute(
            "SELECT count(*),count(distinct grid_id) FROM events WHERE raw_payload_hash=? AND source_issued_at=? AND fetched_at=? AND source_valid_at>fetched_at AND ingested_at>=fetched_at AND quality_flags='[]'",
            (run["response_hash"], run["issued"], run["fetched"]),
        ).fetchone()
        require(tuple(count) == (600, 25), "incomplete run")
    ready = "feature_hash" in last["coverage"]
    if ready:
        result = build(
            db, grid, origin, aq_source="openweathermap", weather_source="open-meteo"
        )
        ids = {key for entry in result["provenance"] for key in entry["event_ids"]}
        require(len(ids) == 1275, "incomplete lineage")
        hashes = set()
        for key in ids:
            row = db.execute("SELECT * FROM events WHERE id=?", (key,)).fetchone()
            require(
                utc(row["fetched_at"]) <= utc(row["ingested_at"]) <= origin,
                "late event",
            )
            hashes.add(row["raw_payload_hash"])
        for key in hashes:
            raw(key)
    return {
        "checked": stamp(clock()),
        "last_cycle": last["started"],
        "coverage": last["coverage"],
        "window_verified": ready,
        "latest_run": {
            k: runs[-1][k]
            for k in (
                "init",
                "issued",
                "checked",
                "fetched",
                "metadata_hash",
                "response_hash",
            )
        },
        "latest_aq": last["aq"],
        "grid_hash": sha(canonical(grid).encode()),
    }


def check(path, grid):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        report = verify(db, grid)
        first = path.with_name("first-complete.sqlite")
        if report["window_verified"] and not first.exists():
            tmp = first.with_suffix(".partial")
            with closing(sqlite3.connect(tmp)) as dest:
                db.backup(dest)
                require(
                    dest.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
                    "bad backup",
                )
                require(
                    verify(dest, grid)["coverage"] == report["coverage"],
                    "backup replay failed",
                )
            os.link(tmp, first)
            tmp.unlink()
    target = path.with_name("readiness.json")
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2) + "\n")
    temp.replace(target)
    print(canonical(report))


if __name__ == "__main__":
    check(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text()))
