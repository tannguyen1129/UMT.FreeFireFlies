import gzip, csv, json, hashlib
from datetime import datetime as dt, timedelta
from inventory import vm, digest, official


def forecasts():
    paths = sorted(vm.glob("*forecasts/_data/origins-v2/*.json"))
    inventory = "\n".join(f"{p.name} {digest(p)}" for p in paths)
    assert (
        hashlib.sha256(inventory.encode()).hexdigest()
        == official("prospective")["integrity"]["forecast_inventory_sha256"]
    )
    for p in paths:
        yield json.loads(p.read_text())


def audit():
    exact = []
    allrows = []
    lag = []
    for rec in forecasts():
        o = dt.fromisoformat(rec["forecast_origin"])
        c = dt.fromisoformat(rec["created_at"])
        lag.append((c - o).total_seconds())
        assert len(rec["input_provenance"]) == 600
        for row in rec["input_provenance"]:
            s, a, w = [
                dt.fromisoformat(row[k])
                for k in ["slot", "aq_source_observed_at", "weather_source_observed_at"]
            ]
            assert s == w and s <= o and timedelta() <= s - a <= timedelta(minutes=45)
            allrows.append((row["grid_point_code"], a, o, c))
            if s == a:
                exact.append((row["grid_point_code"], s, o, c))
    min_time = min(a for g, a, o, c in allrows)
    times = {s for g, s, o, c in exact}
    types = {}
    grids = {}
    aq = {}
    latest = {}
    with gzip.open(vm / "postgres.sql.gz", "rt") as stream:
        table = ""
        for line in stream:
            if line.startswith("COPY "):
                table = line.split()[1]
            elif line.startswith("\\."):
                table = ""
            elif table == "public.aq_grid_points":
                gid, code, _ = line.split(chr(9), 2)
                grids[gid] = code
            elif table in (
                "public.air_quality_observations",
                "public.weather_observations",
            ):
                _, gid, source, t, i, _ = line.split("\t", 5)
                latest[table] = max(latest.get(table, ""), i)
                if (
                    table.startswith("public.air")
                    and t.startswith(("2026-11", "2026-12"))
                    and dt.fromisoformat(t) >= min_time
                ):
                    if dt.fromisoformat(t) in times:
                        types[gid, dt.fromisoformat(t)] = ",".join(
                            sorted(json.loads(line.split(chr(9))[14]))
                        )
                    aq.setdefault((gid, dt.fromisoformat(t)), []).append(
                        dt.fromisoformat(i)
                    )
    lookup = {(grids[g], s): v for (g, s), v in aq.items()}
    print(latest, len(exact), len(times), len(lookup), min(lag), max(lag))
    from collections import Counter

    print(
        Counter(
            (
                len(lookup.get((g, a), [])),
                lookup[g, a][0] <= o if (g, a) in lookup else None,
                lookup[g, a][0] <= c if (g, a) in lookup else None,
            )
            for g, a, o, c in allrows
        )
    )
    late = [
        (g, a, o, c, lookup[g, a][0]) for g, a, o, c in allrows if lookup[g, a][0] > o
    ]
    with open("late.csv", "w") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["grid", "valid", "origin", "created", "snapshot_ingested"])
        writer.writerows(late)
    shapes = {(grids[g], s): v for (g, s), v in types.items()}
    with open("exact.csv", "w") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(
            [
                "grid",
                "slot_valid",
                "origin",
                "created",
                "ingested_snapshot",
                "by_origin",
                "by_creation",
                "snapshot_payload_keys",
                "vintage_and_retrieval",
            ]
        )
        for g, s, o, c in exact:
            vals = lookup.get((g, s), [])
            i = vals[0] if len(vals) == 1 else None
            out.writerow(
                [
                    g,
                    s,
                    o,
                    c,
                    i,
                    i <= o if i else None,
                    i <= c if i else None,
                    shapes.get((g, s)),
                    "Unverifiable from available evidence",
                ]
            )


if __name__ == "__main__":
    audit()
