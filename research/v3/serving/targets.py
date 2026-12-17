"""Freeze targets once, at evaluation opening.

Target for (slot, point) = pipeline.features.asof(aq) with cutoff = slot: the value that
was knowable at the target hour. The same rule at slot = origin is the persistence input.
"""

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pipeline.events import canonical, sha, stamp, utc  # noqa: E402
from pipeline.features import Missing, asof  # noqa: E402

H = timedelta(hours=1)


def freeze(shadow, grid, first_origin, end_exclusive):
    first, end = utc(first_origin), utc(end_exclusive)
    if first >= end or first.minute or end.minute:
        raise ValueError("window")
    rows, missing = [], 0
    slot = first
    while slot < end + 3 * H:
        for point in sorted(grid["points"], key=lambda p: p["id"]):
            try:
                values, row = asof(shadow, point["id"], "openweathermap", slot, slot)
            except Missing:
                missing += 1
                continue
            rows.append([stamp(slot), point["id"], float(values["pm2_5"]), row["id"]])
        slot += H
    body = {
        "rule": "asof(aq, slot, cutoff=slot)",
        "first_origin": stamp(first),
        "end_exclusive": stamp(end),
        "grid_hash": sha(canonical(grid).encode()),
        "missing": missing,
        "targets": rows,
    }
    return body


def main(argv=None):
    from forecaster import open_shadow

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shadow", required=True)
    ap.add_argument("--grid", required=True)
    ap.add_argument("--first", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        raise FileExistsError(out)
    body = freeze(open_shadow(a.shadow), json.loads(Path(a.grid).read_text()), a.first, a.end)
    raw = (canonical(body) + "\n").encode()
    out.write_bytes(raw)
    print(json.dumps({"out": str(out), "sha256": sha(raw), "targets": len(body["targets"]), "missing": body["missing"]}))


if __name__ == "__main__":
    main()
