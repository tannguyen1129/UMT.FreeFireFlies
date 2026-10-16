#!/usr/bin/env python3
"""Create immutable, blinded safe-selector forecasts for future origins."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


FUTURE_START = datetime(2026, 10, 17, tzinfo=timezone.utc)
FUTURE_END = datetime(2026, 11, 16, tzinfo=timezone.utc)
SEQUENCE_HOURS = 24
FORBIDDEN_OUTCOME_FIELDS = {"y_true", "absolute_error", "squared_error", "mae", "rmse", "r2"}


def prospective_origin(now: datetime) -> datetime | None:
    now = now.astimezone(timezone.utc)
    origin = now.replace(minute=0, second=0, microsecond=0)
    return origin if FUTURE_START <= origin < FUTURE_END else None


def hourly_slots(origin: datetime) -> list[datetime]:
    return [origin - timedelta(hours=offset) for offset in reversed(range(SEQUENCE_HOURS))]


def validate_blinded_record(record: dict[str, Any]) -> None:
    def fields(value: Any) -> set[str]:
        if isinstance(value, dict):
            return set(value) | set().union(*(fields(item) for item in value.values()))
        if isinstance(value, list):
            return set().union(*(fields(item) for item in value))
        return set()

    if fields(record) & FORBIDDEN_OUTCOME_FIELDS:
        raise ValueError("prospective artifact must not contain outcome or error fields")


def immutable_write(path: Path, value: dict[str, Any]) -> None:
    validate_blinded_record(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, sort_keys=True, separators=(",", ":"))
        output.write("\n")
