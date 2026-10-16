#!/usr/bin/env python3
"""Freeze safe-selector Q95 thresholds from eligible historical observations."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq


FUTURE_START = datetime(2026, 10, 17, tzinfo=timezone.utc)
EXCLUDED_TEST_WINDOWS = tuple(
    (datetime.fromisoformat(start), datetime.fromisoformat(end))
    for start, end in (
        ("2026-08-07T00:00:00+00:00", "2026-08-14T00:00:00+00:00"),
        ("2026-08-18T00:00:00+00:00", "2026-08-25T00:00:00+00:00"),
        ("2026-08-29T00:00:00+00:00", "2026-09-05T00:00:00+00:00"),
        ("2026-09-09T00:00:00+00:00", "2026-09-16T00:00:00+00:00"),
        ("2026-09-20T00:00:00+00:00", "2026-09-27T00:00:00+00:00"),
        ("2026-10-01T00:00:00+00:00", "2026-10-08T00:00:00+00:00"),
        ("2026-10-10T00:00:00+00:00", "2026-10-16T00:00:00+00:00"),
    )
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--git-commit", required=True)
    parser.add_argument("--selector-source", required=True, type=Path)
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def in_excluded_test(timestamp: datetime) -> bool:
    return any(start <= timestamp < end for start, end in EXCLUDED_TEST_WINDOWS)


def eligible_pair(origin: datetime, target: datetime) -> bool:
    return (
        origin < target < FUTURE_START
        and not in_excluded_test(origin)
        and not in_excluded_test(target)
    )


def compute_q95(changes: list[float]) -> float:
    if not changes:
        raise RuntimeError("cannot compute Q95 from an empty change set")
    return float(np.percentile(np.abs(changes), 95, method="higher"))


def threshold_for_horizon(
    grouped: dict[str, dict[datetime, float]], horizon: int
) -> tuple[float, int]:
    delta = timedelta(hours=horizon)
    changes: list[float] = []
    for values in grouped.values():
        for origin, current in values.items():
            target = origin + delta
            if target in values and eligible_pair(origin, target):
                changes.append(values[target] - current)
    return compute_q95(changes), len(changes)


def main() -> int:
    args = parse_args()
    now = datetime.now(timezone.utc)
    if now >= FUTURE_START:
        raise RuntimeError("future window has started; move its dates before freezing")
    if args.output_dir.exists():
        raise RuntimeError(f"selector manifest already exists: {args.output_dir}")

    metadata_path = args.dataset_dir / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    for filename, expected in metadata["checksums_sha256"].items():
        if sha256(args.dataset_dir / filename) != expected:
            raise RuntimeError(f"dataset checksum mismatch: {filename}")

    rows = pq.read_table(
        args.dataset_dir / "air_quality.parquet",
        columns=["timestamp", "grid_point_code", "pm2_5", "is_missing"],
    ).to_pylist()
    grouped: dict[str, dict[datetime, float]] = defaultdict(dict)
    for row in rows:
        if not row["is_missing"]:
            grouped[row["grid_point_code"]][row["timestamp"]] = float(row["pm2_5"])

    thresholds: dict[str, Any] = {}
    for horizon in (2, 3):
        q95, count = threshold_for_horizon(grouped, horizon)
        thresholds[str(horizon)] = {"correction_q95": q95, "eligible_pair_count": count}

    args.output_dir.mkdir(parents=True)
    manifest = {
        "selector_id": "safe-selector-v1",
        "frozen_at": now.isoformat(),
        "future_start": FUTURE_START.isoformat(),
        "dataset_id": metadata["dataset_id"],
        "dataset_checksums_sha256": metadata["checksums_sha256"],
        "git_commit": args.git_commit,
        "selector_source_sha256": sha256(args.selector_source),
        "quantile": {"percentile": 95, "method": "higher", "absolute_change": True},
        "excluded_test_windows": [
            {"start": start.isoformat(), "end_exclusive": end.isoformat()}
            for start, end in EXCLUDED_TEST_WINDOWS
        ],
        "thresholds": thresholds,
    }
    canonical_json(args.output_dir / "selector-manifest.json", manifest)
    canonical_json(
        args.output_dir / "checksums.json",
        {"selector-manifest.json": sha256(args.output_dir / "selector-manifest.json")},
    )
    print(json.dumps({"event": "safe_selector_frozen", **manifest}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
