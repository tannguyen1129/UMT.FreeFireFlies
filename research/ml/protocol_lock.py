"""Public lock for the safe-selector v2 prospective confirmation.

The registered protocol (protocols/safe-selector-v2-prospective.json) fixes the
gates, window and outcome definition, but not the code that computes them. The
lock addendum (protocols/safe-selector-v2-prospective-lock.json) pins the SHA256
of every file that determines the result: evaluator, gate/metric helpers,
bootstrap, selector, outcome freeze script and the first-release SQL.

The evaluator and the outcome freeze refuse to run unless every pinned file
matches. This stops accidental drift; deliberate edits would also have to change
the lock, whose SHA256 is recorded in every output and was published (pushed)
before the evaluation opened, so they would be visible.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

LOCK_ID = "safe-selector-v2-prospective-lock"
DEFAULT_LOCK = Path("research/ml/protocols/safe-selector-v2-prospective-lock.json")
FIRST_RELEASE_SQL = "research/sql/aq_first_release_hourly.sql"


def default_repo_root() -> Path:
    """research/ml/protocol_lock.py -> repository root."""
    return Path(__file__).resolve().parents[2]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_lock(lock_path: Path, repo_root: Path, protocol_sha256: str) -> dict[str, Any]:
    """Raise unless the lock is for this protocol and every pinned file matches."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("lock_id") != LOCK_ID:
        raise RuntimeError(f"not a {LOCK_ID} file: {lock_path}")
    if lock.get("protocol_sha256") != protocol_sha256:
        raise RuntimeError("lock was written for a different protocol checksum")
    pinned: dict[str, str] = lock.get("files_sha256") or {}
    if FIRST_RELEASE_SQL not in pinned:
        raise RuntimeError(f"lock does not pin {FIRST_RELEASE_SQL}")
    problems: dict[str, str] = {}
    for relative, expected in sorted(pinned.items()):
        path = repo_root / relative
        if not path.is_file():
            problems[relative] = "missing"
        elif file_sha256(path) != expected:
            problems[relative] = "changed"
    if problems:
        raise RuntimeError(f"locked files differ from {lock_path.name}: {problems}")
    return {"lock_id": LOCK_ID, "lock_sha256": file_sha256(lock_path), "files_sha256": dict(sorted(pinned.items()))}
