"""Read-only import of legacy PM2.5 snapshots, with reproducible evidence."""

import argparse
import csv
import gzip
import hashlib
import json
from contextlib import closing
from pathlib import Path

import pyarrow.parquet as pq

from .events import AQ, FIELDS, WEATHER, append, canonical, connect, sha, stamp, utc
from .features import MAX_AQ, MAX_WEATHER

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[3]


def fingerprint(db):
    acc = hashlib.sha256()
    n = 0
    for row in db.execute("SELECT * FROM events ORDER BY id"):
        if sha(canonical(list(row)[1:]).encode()) != row["id"]:
            raise ValueError("corrupt event")
        acc.update(row["id"].encode())
        n += 1
    for row in db.execute("SELECT * FROM payloads"):
        if sha(row["body"]) != row["hash"]:
            raise ValueError("corrupt payload")
    return {"rows": n, "sha256": acc.hexdigest()}


def describe(db):
    return {
        "version": 1,
        "fields": FIELDS,
        "weather_units": WEATHER,
        "aq_units": AQ,
        "cutoff": "origin UTC inclusive",
        "max_aq_seconds": int(MAX_AQ.total_seconds()),
        "max_weather_seconds": int(MAX_WEATHER.total_seconds()),
        "eligible": db.execute(
            "SELECT count(*) FROM events WHERE quality_flags='[]' AND data_vintage!='R'"
        ).fetchone()[0],
        "events": fingerprint(db),
    }


def verify(db, manifest):
    if describe(db) != manifest:
        raise ValueError("database or schema drift")


def legacy(db):
    sources = {}
    for vintage, name in [
        ("F", "green-aqi-v6-first-release"),
        ("R", "green-aqi-v6-future"),
    ]:
        folder = ROOT / "src/UMT.FreeFireFlies/datasets" / name
        path = folder / "air_quality.parquet"
        raw_hash = sha(path.read_bytes())
        meta = json.loads((folder / "metadata.json").read_text())
        if (
            raw_hash != meta["checksums_sha256"][path.name]
            or meta["dataset_id"] != name
        ):
            raise ValueError(name)
        seen = set()
        missing = 0
        rows = pq.read_table(path).to_pylist()
        for row in rows:
            target = utc(row["timestamp"])
            grid = row["grid_point_code"]
            key = (target, grid)
            if key in seen or target.minute or target.second or target.microsecond:
                raise ValueError(key)
            seen.add(key)
            if row["is_missing"] != (row["pm2_5"] is None):
                raise ValueError("missing mask")
            if row["is_missing"]:
                missing += 1
                continue
            valid = utc(row.get("source_observed_at", target))
            if vintage == "F" and not target - MAX_AQ <= valid < target:
                raise ValueError("F slot")
            append(
                db,
                grid_id=grid,
                source="openweathermap",
                source_valid_at=valid,
                data_vintage=vintage,
                units=AQ,
                measurements={"pm2_5": row["pm2_5"]},
                raw_payload_hash=raw_hash,
                quality_flags=["parquet_only"],
            )
        sources[vintage] = {
            "dataset": name,
            "file_sha256": raw_hash,
            "rows": len(rows),
            "missing": missing,
            "start": stamp(min(seen)[0]),
            "last": stamp(max(seen)[0]),
            "grids": len({g for _, g in seen}),
        }
    return sources


def archives():
    index = {}
    for kind in ["owm-forecasts", "owm-revisions"]:
        hashes = {}
        errors = 0
        for p in sorted((ROOT / "research-data" / kind).glob("*.json.gz")):
            raw = p.read_bytes()
            obj = json.loads(gzip.decompress(raw))
            if kind == "owm-forecasts" and obj["endpoint"] != "air_pollution/forecast":
                raise ValueError("unexpected endpoint")
            utc(obj["fetched_at"])
            errors += len(obj["errors"])
            hashes[p.name] = sha(raw)
        if not hashes:
            raise ValueError(kind)
        index[kind] = {
            "files": len(hashes),
            "sha256": sha(canonical(hashes).encode()),
            "errors": errors,
            "first": min(hashes),
            "last": max(hashes),
            "weather": False,
        }
    return index


def audit_cutoff():
    with (HERE / "late.csv").open() as f:
        late = list(csv.DictReader(f))
    with (HERE / "exact.csv").open() as f:
        exact = list(csv.DictReader(f))
    rejected = {
        (r["grid"], utc(r["valid"]), utc(r["origin"]))
        for r in late
        if utc(r["snapshot_ingested"]) > utc(r["origin"])
    }
    exact_keys = {(r["grid"], utc(r["slot_valid"]), utc(r["origin"])) for r in exact}
    return {
        "after_origin": len(rejected),
        "origins": len({o for g, t, o in rejected}),
        "exact_positions": len(exact_keys),
        "exact_keys": len({(g, t) for g, t, o in exact_keys}),
        "exact_late": len(exact_keys & rejected),
    }


def run(path):
    path.mkdir(parents=True, exist_ok=True)
    with closing(connect(path / "legacy.sqlite")) as db:
        with db:
            inputs = legacy(db)
            manifest = describe(db)
            evidence = {
                "inputs": inputs,
                "archives": archives(),
                "cutoff_audit": audit_cutoff(),
            }
            for name, obj in [("legacy", manifest), ("sources", evidence)]:
                for base in (HERE / "manifests", path):
                    target = base / (name + ".json")
                    if target.exists() and json.loads(target.read_text()) != obj:
                        raise ValueError("manifest drift: " + name)
            verify(db, json.loads((HERE / "manifests/legacy.json").read_text()))
        for name, obj in [("legacy", manifest), ("sources", evidence)]:
            target = path / (name + ".json")
            if target.exists():
                if json.loads(target.read_text()) != obj:
                    raise ValueError("manifest drift: " + name)
            else:
                with target.open("x") as handle:
                    json.dump(obj, handle, indent=2, ensure_ascii=False)
                    handle.write("\n")
        print(manifest["events"], manifest["eligible"], evidence["cutoff_audit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
