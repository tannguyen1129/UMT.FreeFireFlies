# Implementation Plan: M5.3 Error and Slice Analysis

## Overview
Analyze the locked F5-F7 common test predictions without retraining or selecting models. Produce immutable, checksum-verified slice metrics and a paper-ready interpretation.

## Architecture Decisions
- Compare residual dynamic ST-GNN directly with persistence on exact common prediction keys.
- Join weather and AQ context at the target timestamp from immutable `green-aqi-v3`.
- Predefine slices: grid, local hour bands, weekday/weekend, rain/no-rain, low/high wind, and observed PM2.5 bands.
- Treat slice results as diagnostic; do not change the M5.3 promotion decision.

## Task List

### Phase 1: Analysis contract
- [ ] Lock slice definitions and validate exact paired keys.
- [ ] Add focused tests for slice assignment and paired metrics.

### Phase 2: Analysis
- [ ] Run all three horizons across F5-F7.
- [ ] Produce immutable JSON/CSV artifacts with checksums.

### Phase 3: Reporting
- [ ] Document strongest and weakest slices without post-hoc model tuning.
- [ ] Verify artifacts and update the code graph.

## Risks and Mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Small slice counts | Unstable conclusions | Report counts and avoid significance claims for sparse slices |
| Multiple comparisons | Cherry-picking | Predefine all slices and publish the complete table |
| Time-zone ambiguity | Wrong peak-hour labels | Use Asia/Ho_Chi_Minh for hour-of-day slices |
| Missing context | Biased intersections | Require identical model keys, then report context exclusions |

## Open Questions
- None; this is diagnostic analysis of already locked experiments.
