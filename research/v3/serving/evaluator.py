"""Official evaluator for the V3 prospective protocol (gates G1-G7).

Inputs: the append-only forecast store, the frozen target file and the window.
Persistence and targets both come from the frozen file (asof with cutoff = slot), so an
outage of the forecaster never removes keys. A missing or late V3 forecast is scored as
persistence (intention to forecast); a complete-case analysis is reported alongside.
"""

import argparse
import json
import math
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pipeline.events import canonical, sha, stamp, utc  # noqa: E402

OFFICIAL = "V3-B1-M3"
H = timedelta(hours=1)
# Earliest observation eligible as a 1h target is origin + 60 - 45 = 15 minutes.
DEADLINE = timedelta(minutes=15)
BLOCK, DRAWS, SEED = 24, 10000, 20270105
G3_PCT = 1.0
ELEVATED, MIN_PAIRS, MIN_ORIGINS = 35.0, 100, 12
EPISODE_GAP_H = 3  # elevated origins further apart than this start a new episode
COVERAGE, MODEL_PATH, MAX_GAP = 0.95, 0.90, 24
TRIGGERS = {"issues_frozen", "issues_kept", "forecasts_frozen", "forecasts_kept"}


def block_bootstrap(d, block=BLOCK, draws=DRAWS, seed=SEED):
    d = np.asarray(d, float)
    n = len(d)
    if n == 0:
        return [math.nan, math.nan]
    rng = np.random.default_rng(seed)
    k = (n + block - 1) // block
    starts = rng.integers(n, size=(draws, k))
    idx = ((starts[:, :, None] + np.arange(block)) % n).reshape(draws, -1)[:, :n]
    return [float(v) for v in np.percentile(d[idx].mean(1), [2.5, 97.5])]


def read_store(path):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    issues = {
        r[0]: {"issued_at": r[1], "status": r[2], "record_hash": r[4], "artifact_hash": r[5]}
        for r in db.execute("SELECT * FROM issues")
    }
    forecasts = {
        (r[0], r[1], r[2], r[3]): (r[4], r[6]) for r in db.execute("SELECT * FROM forecasts")
    }
    triggers = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    secondary = {}
    for model in ("M3-raw",):
        secondary[model] = {(o, g, h): v for (o, g, h, m), (v, _) in forecasts.items() if m == model}
    secondary_issues = {"M3-raw": {o: i["issued_at"] for o, i in issues.items()}}
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "comparator_forecasts" in tables:
        times = {r[0]: r[1] for r in db.execute("SELECT origin, issued_at FROM comparator_issues")}
        for o, g, h, m, v, _ in db.execute("SELECT * FROM comparator_forecasts"):
            secondary.setdefault(m, {})[(o, g, h)] = v
            secondary_issues[m] = times
    db.close()
    return issues, forecasts, triggers, (secondary, secondary_issues)


def exploratory(secondary, T, origins, points):
    """Complete-case comparison with persistence on keys each secondary model issued on time."""
    rows, times = secondary
    out = {}
    for model, values in rows.items():
        stats = {}
        for hs in ((1,), (2,), (3,), (2, 3)):
            a = b = 0.0
            n = 0
            for o in origins:
                ko = stamp(o)
                at = times[model].get(ko)
                if at is None or utc(at) - o > DEADLINE:
                    continue
                for g in points:
                    p = T.get((ko, g))
                    for h in hs:
                        y = T.get((stamp(o + h * H), g))
                        v = values.get((ko, g, h))
                        if p is None or y is None or v is None:
                            continue
                        a += abs(v - y)
                        b += abs(p - y)
                        n += 1
            stats["h" + "".join(map(str, hs))] = (
                {"n": n, "mae": a / n, "mae_persistence_same_keys": b / n} if n else {"n": 0}
            )
        out[model] = stats
    return out


def episodes(indices, gap=EPISODE_GAP_H):
    count, last = 0, None
    for i in sorted(set(int(x) for x in indices)):
        if last is None or i - last > gap:
            count += 1
        last = i
    return count


def longest_gap(flags):
    best = run = 0
    for ok in flags:
        run = 0 if ok else run + 1
        best = max(best, run)
    return best


def evaluate(store, targets, grid, artifact_hash, first, end, pit_conflicts=0):
    first, end = utc(first), utc(end)
    issues, forecasts, triggers, secondary = read_store(store)
    if targets["first_origin"] != stamp(first) or targets["end_exclusive"] != stamp(end):
        raise ValueError("target file covers a different window")
    if targets["grid_hash"] != sha(canonical(grid).encode()):
        raise ValueError("target file uses a different grid")
    T = {(s, g): v for s, g, v, _ in targets["targets"]}
    points = sorted(p["id"] for p in grid["points"])
    origins = []
    t = first
    while t < end:
        origins.append(t)
        t += H

    keys = []  # (origin index, h, y, persistence, v3 ITT, complete-case flag, path, point)
    issued_flags, issued_pairs = [], 0
    late = [o for o, i in issues.items() if utc(i["issued_at"]) - utc(o) > DEADLINE]
    for i, o in enumerate(origins):
        ko = stamp(o)
        issue = issues.get(ko)
        on_time = bool(issue) and utc(issue["issued_at"]) - o <= DEADLINE
        issued_flags.append(on_time)
        for g in points:
            rows = [forecasts.get((ko, g, h, OFFICIAL)) for h in (1, 2, 3)]
            have = on_time and all(rows)
            issued_pairs += have
            p = T.get((ko, g))
            for h in (1, 2, 3):
                y = T.get((stamp(o + h * H), g))
                if p is None or y is None:
                    continue
                v, path = rows[h - 1] if have else (p, "itt_persistence")
                keys.append((i, h, y, p, v, have, path, g))

    k = {
        name: np.array([r[j] for r in keys])
        for j, name in enumerate(["i", "h", "y", "p", "v", "cc", "path", "g"])
    }
    ev = np.abs(k["v"] - k["y"])
    ep = np.abs(k["p"] - k["y"])

    def mae(mask):
        return float(ev[mask].mean()), float(ep[mask].mean())

    def series(mask):
        d = ev - ep
        out = []
        for i in np.unique(k["i"][mask]):
            sel = mask & (k["i"] == i)
            out.append(d[sel].mean())
        return np.array(out)

    primary = np.isin(k["h"], (2, 3))
    by_h = {h: k["h"] == h for h in (1, 2, 3)}
    mv, mp = mae(primary)
    gain = 100 * (1 - mv / mp)
    ci = block_bootstrap(series(primary))
    ci_h = {h: block_bootstrap(series(by_h[h])) for h in (2, 3)}

    elevated = primary & (k["p"] >= ELEVATED)
    pair_count = len({(r[0], r[7]) for r in keys if r[1] > 1 and r[3] >= ELEVATED})
    elev_origins = len(np.unique(k["i"][elevated]))
    elev_eval = pair_count >= MIN_PAIRS and elev_origins >= MIN_ORIGINS
    elev = mae(elevated) if elevated.any() else (math.nan, math.nan)
    if not elev_eval:
        g4 = "NOT_EVALUABLE"
    else:
        g4 = "PASS" if elev[0] <= elev[1] else "FAIL"
    minutes = sorted(
        (utc(i["issued_at"]) - utc(o)).total_seconds() / 60 for o, i in issues.items()
        if first <= utc(o) < end
    )

    g5_bad = 0
    for (o, g, h, model), (value, _) in forecasts.items():
        if model == OFFICIAL and h == 1:
            p_row = forecasts.get((o, g, 1, "Persistence"))
            frozen = T.get((o, g))
            if p_row is None or value != p_row[0] or (frozen is not None and value != frozen):
                g5_bad += 1

    v3_rows = [(r[1], r[6]) for r in keys if r[5] and r[1] > 1]  # (h, path)
    model_share = (
        sum(path == "model" for _, path in v3_rows) / len(v3_rows) if v3_rows else 0.0
    )
    coverage = issued_pairs / (len(origins) * len(points))
    missing_origins = sum(not f for f in issued_flags)
    gap = longest_gap(issued_flags)
    artifact_bad = sum(i["artifact_hash"] != artifact_hash for i in issues.values())
    unhashed = sum(i["status"] == "ok" and not i["record_hash"] for i in issues.values())

    gates = {
        "G1": {h: mae(by_h[h]) for h in (2, 3)},
        "G2": {"pooled": ci, **ci_h},
        "G3": gain,
        "G4": {
            "status": g4,
            "pairs": pair_count,
            "origins": elev_origins,
            "episodes": episodes(k["i"][elevated]),
            "mae_v3_p": elev,
            "reason": None if elev_eval else f"needs >= {MIN_PAIRS} pairs over >= {MIN_ORIGINS} origins",
        },
        "G5": {"violations": g5_bad},
        "G6": {
            "late_issues": len(late),
            "artifact_mismatch": artifact_bad,
            "ok_without_record_hash": unhashed,
            "missing_triggers": sorted(TRIGGERS - triggers),
            "pit_conflicts": pit_conflicts,
        },
        "G7": {"coverage": coverage, "model_path_share": model_share, "longest_gap_h": gap},
    }
    passed = {
        "G1": all(v < p for v, p in gates["G1"].values()),
        "G2": ci[1] < 0 and all(c[1] < 0 for c in ci_h.values()),
        "G3": gain >= G3_PCT,
        "G4": g4,
        "G5": g5_bad == 0,
        "G6": not (late or artifact_bad or unhashed or (TRIGGERS - triggers) or pit_conflicts),
        "G7": coverage >= COVERAGE and model_share >= MODEL_PATH and gap <= MAX_GAP,
    }
    limit = math.ceil(0.10 * len(origins))
    others = all(v is True for g, v in passed.items() if g != "G4")
    if missing_origins > limit:
        overall = "INVALIDATED"
    elif others and g4 == "PASS":
        overall = "SUPPORTED"
    elif others and g4 == "NOT_EVALUABLE":
        # Registered conditional gate: the claim is limited to the observed concentration range.
        overall = "SUPPORTED_WITHIN_OBSERVED_RANGE"
    else:
        overall = "NOT_ESTABLISHED"

    cc = primary & k["cc"].astype(bool)
    return {
        "window": [stamp(first), stamp(end)],
        "origins": len(origins),
        "keys": len(keys),
        "missing_origins": missing_origins,
        "invalidation_limit": limit,
        "primary": {"mae_v3": mv, "mae_persistence": mp, "gain_pct": gain, "delta_ci95": ci},
        "per_horizon": {h: dict(zip(("mae_v3", "mae_persistence"), mae(by_h[h]), strict=True)) for h in (1, 2, 3)},
        "gates": gates,
        "passed": passed,
        "overall": overall,
        "overall_supported": overall in ("SUPPORTED", "SUPPORTED_WITHIN_OBSERVED_RANGE"),
        "high_pollution_validated": g4 == "PASS",
        "issuance": {
            "issued_origins": len(minutes),
            "minutes_after_origin_median": float(np.median(minutes)) if minutes else None,
            "minutes_after_origin_max": minutes[-1] if minutes else None,
            "min_effective_lead_1h_minutes": 60 - minutes[-1] if minutes else None,
            "model_path_share_2_3h": model_share,
            "fallback_share_2_3h": 1 - model_share if v3_rows else None,
        },
        "sensitivity_complete_case": dict(zip(("mae_v3", "mae_persistence"), mae(cc), strict=True)) if cc.any() else None,
        "exploratory_block48": block_bootstrap(series(primary), block=48),
        "exploratory_secondary_models": exploratory(secondary, T, origins, points),
        "settings": {
            "block": BLOCK, "draws": DRAWS, "seed": SEED, "g3_pct": G3_PCT,
            "elevated": ELEVATED, "min_pairs": MIN_PAIRS, "min_origins": MIN_ORIGINS,
            "episode_gap_h": EPISODE_GAP_H, "deadline_minutes": DEADLINE.total_seconds() / 60,
            "coverage": COVERAGE, "model_path": MODEL_PATH, "max_gap_h": MAX_GAP,
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--store", required=True)
    ap.add_argument("--targets", required=True)
    ap.add_argument("--grid", required=True)
    ap.add_argument("--artifact-hash", required=True)
    ap.add_argument("--first", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--pit-conflicts", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    result = evaluate(
        a.store,
        json.loads(Path(a.targets).read_text()),
        json.loads(Path(a.grid).read_text()),
        a.artifact_hash,
        a.first,
        a.end,
        a.pit_conflicts,
    )
    Path(a.out).write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(json.dumps({"overall": result["overall"], "passed": result["passed"]}, default=str))


if __name__ == "__main__":
    main()
