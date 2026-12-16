"""One strict feature contract for replay and serving."""

import json
import math
from datetime import timedelta

from .events import AQ, FIELDS, WEATHER, canonical, sha, stamp, utc, validate

HOUR = timedelta(hours=1)
MAX_AQ = timedelta(minutes=45)
MAX_WEATHER = 24 * HOUR


class Missing(ValueError):
    pass


def asof(db, grid, source, slot, cutoff, weather=False):
    slot, cutoff = utc(slot), utc(cutoff)
    if not weather and slot > cutoff:
        raise Missing("AQ slot after cutoff")
    lo = slot if weather else slot - MAX_AQ
    rows = db.execute(
        """SELECT * FROM events WHERE grid_id=? AND source=? AND data_vintage=?
    AND source_valid_at BETWEEN ? AND ? AND fetched_at<=? AND ingested_at<=?
    AND quality_flags='[]' AND (source_issued_at IS NULL OR source_issued_at<=?)
    ORDER BY source_valid_at DESC,source_issued_at DESC,fetched_at DESC,ingested_at DESC""",
        (
            grid,
            source,
            "weather_forecast" if weather else "F",
            stamp(lo),
            stamp(slot),
            stamp(cutoff),
            stamp(cutoff),
            stamp(cutoff),
        ),
    )
    for row in rows:
        if weather and (
            not row["source_issued_at"]
            or utc(row["source_issued_at"]) < min(slot, cutoff) - MAX_WEATHER
        ):
            continue
        if sha(canonical(list(row)[1:]).encode()) != row["id"]:
            raise ValueError("event hash mismatch")
        values = json.loads(row["measurements"])
        validate(values, json.loads(row["units"]), WEATHER if weather else AQ)
        return values, dict(row)
    raise Missing(f"{grid} {source} {stamp(slot)}")


def build(
    db,
    grid,
    origin,
    *,
    aq_source,
    weather_source,
    cutoff=None,
    horizons=(1, 2, 3),
    schema=FIELDS,
):
    origin = utc(origin)
    cutoff = origin if cutoff is None else utc(cutoff)
    if (
        cutoff > origin
        or origin.minute
        or origin.second
        or origin.microsecond
        or list(schema) != FIELDS
    ):
        raise ValueError("cutoff, hour or schema")
    if len(set(horizons)) != len(horizons) or any(
        type(h) != int or h not in (1, 2, 3) for h in horizons
    ):
        raise ValueError("invalid horizon")
    points = sorted(grid["points"], key=lambda x: x["id"])
    nodes = [p["id"] for p in points]
    if not nodes or len(set(nodes)) != len(nodes):
        raise ValueError("duplicate or missing grid")
    history, future, provenance = [], {}, []
    for h in [*range(-23, 1), *horizons]:
        slot = origin + h * HOUR
        graph = []
        for p in points:
            g = p["id"]
            w, wr = asof(db, g, weather_source, slot, cutoff, True)
            row = [w[k] for k in WEATHER]
            ids = [wr["id"]]
            if h <= 0:
                a, ar = asof(db, g, aq_source, slot, cutoff)
                ids.insert(0, ar["id"])
                t = 2 * math.pi * slot.hour / 24
                d = 2 * math.pi * slot.weekday() / 7
                if not (-90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180):
                    raise ValueError("grid coordinates")
                row = [
                    a["pm2_5"],
                    *row,
                    math.sin(t),
                    math.cos(t),
                    math.sin(d),
                    math.cos(d),
                    p["lat"],
                    p["lon"],
                ]
            graph.append(row)
            provenance.append({"grid_id": g, "slot": stamp(slot), "event_ids": ids})
        if h <= 0:
            history.append(graph)
        else:
            future[str(h)] = graph
    return {
        "origin": stamp(origin),
        "cutoff": stamp(cutoff),
        "nodes": nodes,
        "fields": list(FIELDS),
        "weather_fields": list(WEATHER),
        "grid_hash": sha(canonical(points).encode()),
        "history": history,
        "future_weather": future,
        "provenance": provenance,
    }
