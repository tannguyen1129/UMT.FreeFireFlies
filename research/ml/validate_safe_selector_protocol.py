#!/usr/bin/env python3
"""Validate the immutable safe-selector prospective protocol."""

from __future__ import annotations

from datetime import datetime
from typing import Any


EXPECTED_REASONS = [
    "unavailable_invalid_horizon",
    "unavailable_origin_pm25",
    "unavailable_persistence",
    "baseline_required_h1",
    "baseline_dynamic_unavailable",
    "unavailable_selector_manifest",
    "baseline_high_origin_pm25",
    "baseline_correction_out_of_range",
    "dynamic_within_guardrails",
]
EXPECTED_COMPARATORS = ["persistence", "residual-dynamic-stgnn", "safe-selector-v1"]
EXPECTED_GATES = {
    "h2_h3_pooled_better_than_persistence",
    "h2_h3_mae_bootstrap_ci_below_zero",
    "h2_h3_weekly_and_grid_majority",
    "high_origin_pm25_safety",
    "raw_dynamic_benefit_retention",
    "h1_byte_equal_persistence",
    "artifact_integrity_and_no_leakage",
}


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate_protocol(protocol: dict[str, Any], frozen_at: datetime) -> None:
    start = parse_timestamp(protocol["future_window"]["origin_start_inclusive"])
    end = parse_timestamp(protocol["future_window"]["origin_end_exclusive"])
    evaluation_opens = parse_timestamp(protocol["future_window"]["evaluation_opens"])
    if frozen_at >= start:
        raise ValueError("protocol must be frozen before future start")
    if not protocol["registration_history"] or any(
        parse_timestamp(item["registered_at"]) >= start
        for item in protocol["registration_history"]
    ):
        raise ValueError("every protocol registration must precede the future start")
    if (end - start).days != 30 or evaluation_opens != end.replace(hour=3):
        raise ValueError("future window must be 30 days with a three-hour target embargo")
    if [rule["primary_reason"] for rule in protocol["selector_rules"]] != EXPECTED_REASONS:
        raise ValueError("selector rule order differs from the accepted specification")
    if protocol["comparators"] != EXPECTED_COMPARATORS:
        raise ValueError("comparators differ from the accepted specification")
    gate_ids = {gate["id"] for gate in protocol["success_gates"]}
    if gate_ids != EXPECTED_GATES or len(protocol["success_gates"]) != len(EXPECTED_GATES):
        raise ValueError("success gates differ from the accepted specification")
    if protocol["selector_manifest"]["sha256"] != (
        "3d56917563f78efa3d47ca7811b16dfb3a7a6eaa68119df58e4291b574200d79"
    ):
        raise ValueError("unexpected selector manifest checksum")
    if protocol["selector_manifest"]["thresholds"] != {
        "2": 5.509999999999998,
        "3": 7.580000000000001,
    }:
        raise ValueError("unexpected frozen thresholds")
    inference = protocol["prospective_inference"]
    if set(inference["models"]) != {"1", "2", "3"}:
        raise ValueError("all three frozen horizon models are required")
    if not inference["append_only"] or not inference["outcomes_and_error_metrics_embargoed"]:
        raise ValueError("prospective inference must remain append-only and blinded")
    if (
        inference["provider_attempts_per_run"] != 3
        or inference["provider_backoff_seconds"] != [1, 2]
        or inference["retry_window_minutes"] != 45
    ):
        raise ValueError("prospective retry policy differs from the frozen policy")
