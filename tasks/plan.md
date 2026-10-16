# Implementation Plan: Safe Hybrid Prospective Validation

## Overview
Implement the accepted explainable selector, freeze its historical thresholds and machine-readable protocol, then allow collection to run untouched until the one-shot future evaluation opens.

## Dependency order
`selector contract → threshold manifest → protocol freeze → collection audit → future dataset → one-shot evaluation`

## Architecture Decisions
- Keep selection as a pure function with nine exhaustive, ordered outcomes.
- Treat unavailable inputs as explicit no-forecast states; never invent or silently impute a safe forecast.
- Freeze Q95 thresholds, model revisions, dataset checksums and protocol hash before the future window.
- Separate collection-health monitoring from outcome evaluation so accuracy remains blinded.

## Task 1: Explainable selector core
**Acceptance criteria:** all nine decision rows, boundary values and overlapping flags return deterministic predictions/reasons; every output contains Vietnamese explanation and provenance fields.
**Verification:** focused unit tests in the baseline ML container.
**Dependencies:** none.
**Files:** `safe_selector.py`, `test_safe_selector.py`.

## Task 2: Historical threshold freezer
**Acceptance criteria:** Q95 H2/H3 uses only eligible train/validation timestamps; excluded test/future timestamps are asserted; immutable manifest contains checksums and revisions.
**Verification:** fixture tests plus a real freeze against `green-aqi-v3`.
**Dependencies:** Task 1.
**Files:** `freeze_safe_selector.py`, its focused test, generated ignored artifact.

## Checkpoint: Selector freeze readiness
- [x] Selector and freezer tests pass.
- [x] Every decision can be reproduced from its explanation payload.
- [x] No M5.2/M5.3 test or future timestamp contributes to Q95.

## Task 3: Machine-readable preregistration
**Acceptance criteria:** JSON exactly mirrors dates, selector order, comparators and all pass gates; protocol and selector-manifest hashes are recorded before the future start.
**Verification:** schema/consistency test against the accepted spec and current UTC cutoff.
**Dependencies:** Tasks 1-2.
**Files:** `research/ml/protocols/safe-selector-v1.json`, protocol test.

## Task 4: Blinded collection audit
**Acceptance criteria:** AQ/weather collection is healthy for all 25 grids; monitoring exposes completeness and staleness only, never future prediction errors or targets joined to predictions.
**Verification:** read-only database audit and documented health snapshot.
**Dependencies:** Task 3.
**Files:** audit artifact/documentation only unless an existing health command is insufficient.

## Checkpoint: Prospective window activated
- [x] Protocol, code and manifests are committed and hashed before the first allowed origin.
- [ ] If the deadline was missed, dates are moved forward before inspecting any outcomes.
- [x] Collector remains active; evaluation remains embargoed until 2026-11-16T03:00:00Z.

## Task 5: Future snapshot and comparator predictions
**Acceptance criteria:** after cutoff+3h, build immutable `green-aqi-v4-future`; produce exact common keys for persistence, raw dynamic and hybrid with leakage audit.
**Verification:** row counts, checksums, timestamp inequalities and H1 byte equality.
**Dependencies:** completed future window.
**Files:** future dataset/evaluation scripts and generated ignored artifacts.

## Task 6: One-shot gate evaluation
**Acceptance criteria:** pooled, weekly, grid, high-origin and reason-level metrics plus paired timestamp bootstrap are published; every preregistered gate is evaluated without threshold changes.
**Verification:** immutable summary checksum and machine-readable pass/fail report.
**Dependencies:** Task 5.
**Files:** evaluation script, tests and final research report.

## Risks and Mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Freeze misses 2026-10-17 start | Validation is no longer prospective | Move the start forward before reading outcomes |
| Missing origin PM2.5 | Neither model has a safe baseline | Explicit unavailable output |
| Dynamic/model input failure | Learned forecast unavailable | Explainable persistence fallback |
| Threshold/protocol corruption | Selector behavior cannot be reproduced | Fail closed and verify checksums |
| Collector failure | Insufficient future dataset | Monitor completeness only and extend via a new preregistration if required |

## Open Questions
- None; implementation begins only after this plan is approved.
