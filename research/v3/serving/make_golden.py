"""Golden records: outputs of the Phase 4 reference adaptive/bundle.py Candidate.

Run once in the full Phase 4 environment. test_serving.py checks the minimal loader
against these values on any machine, including the VM2 container.
"""

import gzip
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "adaptive"), str(HERE.parent)]
from bundle import Candidate  # noqa: E402

from pipeline.events import FIELDS, stamp  # noqa: E402


def records(spec, n=12, seed=20261217):
    rng = np.random.default_rng(seed)
    nodes, coords = spec["nodes"], np.array(spec["coords"])
    out = []
    for r in range(n):
        origin = datetime(2026, 12, 20, tzinfo=timezone.utc) + timedelta(hours=7 * r)
        hist = np.zeros((24, len(nodes), len(FIELDS)))
        base = rng.uniform(1, 60, len(nodes))
        hist[:, :, 0] = np.clip(base + rng.normal(0, 4, (24, len(nodes))).cumsum(0) * 0.3, 0, None)
        hist[:, :, 1] = rng.uniform(22, 34, (24, len(nodes)))
        hist[:, :, 2] = rng.uniform(50, 95, (24, len(nodes)))
        hist[:, :, 3] = rng.uniform(1005, 1015, (24, len(nodes)))
        hist[:, :, 4] = rng.uniform(0, 7, (24, len(nodes)))
        hist[:, :, 5] = rng.uniform(0, 360, (24, len(nodes)))
        hist[:, :, 6] = rng.uniform(0, 100, (24, len(nodes)))
        hist[:, :, 7] = rng.exponential(0.2, (24, len(nodes)))
        for j, h in enumerate(range(-23, 1)):
            t = origin + timedelta(hours=h)
            a, d = 2 * np.pi * t.hour / 24, 2 * np.pi * t.weekday() / 7
            hist[j, :, 8:12] = [np.sin(a), np.cos(a), np.sin(d), np.cos(d)]
        hist[:, :, 12:14] = coords
        if r % 3 == 1:  # invalid model channels at two points: fallback expected
            hist[-1, 3, 4] = -1.0
            hist[-1, 7, 5] = 400.0
        out.append(
            {
                "origin": stamp(origin),
                "cutoff": stamp(origin),
                "nodes": nodes,
                "fields": list(FIELDS),
                "history": hist.tolist(),
            }
        )
    return out


def main():
    model = Candidate(HERE.parent / "adaptive/results")
    cases = []
    for rec in records(model.spec):
        value, alpha = model.forecast(rec)
        cases.append({"record": rec, "v3": value.tolist(), "alpha": alpha.tolist()})
    body = json.dumps({"reference": "adaptive/bundle.py Candidate", "cases": cases}) + "\n"
    (HERE / "golden.json.gz").write_bytes(gzip.compress(body.encode(), mtime=0))
    print(len(cases), "golden cases")


if __name__ == "__main__":
    main()
