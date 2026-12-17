"""P4-02 live check on VM2 exports: the ICON wind that features.asof() would serve vs OpenWeather.

ICON pick mirrors pipeline.features.asof(weather=True) at cutoff = origin.
OpenWeather pick mirrors benchmark.data.observed(): latest t <= slot <= t + 2h, ingested <= slot.
"""

import gzip
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

H = timedelta(hours=1)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def circ(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


def main(path):
    icon, owm, runs = defaultdict(list), defaultdict(list), []
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            if r["k"] == "icon":
                icon[r["g"], ts(r["valid"])].append((ts(r["issued"]), ts(r["fetched"]), r["ws"], r["wd"]))
            elif r["k"] == "owm":
                owm[r["g"]].append((ts(r["t"]), ts(r["ing"]), r["ws"], r["wd"]))
            else:
                runs.append({k: r[k] for k in ("init", "issued", "fetched")})
    inits = {ts(r["issued"]): ts(r["init"]) for r in runs}
    grids = sorted(owm)
    first = min(k[1] for k in icon)
    last = max(t for g in grids for t, *_ in owm[g]).replace(minute=0, second=0, microsecond=0)
    rows, missing = [], 0
    s = first
    while s <= last:
        for g in grids:
            cand = [c for c in icon.get((g, s), []) if c[0] <= s and c[1] <= s and c[0] >= s - 24 * H]
            obs = [o for o in owm[g] if o[0] <= s <= o[0] + 2 * H and o[1] <= s]
            if not cand or not obs:
                missing += 1
                continue
            i = max(cand, key=lambda c: (c[0], c[1]))
            o = max(obs, key=lambda o: o[0])
            rows.append(
                {
                    "lead_h": (s - inits[i[0]]) / H,
                    "age_h": (s - i[0]) / H,
                    "ds": i[2] - o[2],
                    "dd": circ(i[3], o[3]),
                    "ws_icon": i[2],
                    "ws_owm": o[2],
                }
            )
        s += H
    a = {k: np.array([r[k] for r in rows]) for k in rows[0]}
    out = {
        "slots": [str(first), str(last)],
        "pairs": len(rows),
        "unpaired": missing,
        "runs": runs,
        "run_latency_h": [round((ts(r["issued"]) - ts(r["init"])) / H, 2) for r in runs],
        "lead_h": {"min": a["lead_h"].min(), "median": float(np.median(a["lead_h"])), "max": a["lead_h"].max()},
        "age_since_issue_h": {"min": a["age_h"].min(), "median": float(np.median(a["age_h"])), "max": a["age_h"].max()},
        "speed_bias_ms": a["ds"].mean(),
        "speed_mae_ms": np.abs(a["ds"]).mean(),
        "speed_mean_owm_ms": a["ws_owm"].mean(),
        "speed_mean_icon_ms": a["ws_icon"].mean(),
        "speed_corr": float(np.corrcoef(a["ws_icon"], a["ws_owm"])[0, 1]),
        "direction_mean_abs_deg": a["dd"].mean(),
        "direction_share_over_45deg": (a["dd"] > 45).mean(),
    }
    out = json.loads(json.dumps(out, default=float))
    dest = Path(__file__).resolve().parent / "results" / "live.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
