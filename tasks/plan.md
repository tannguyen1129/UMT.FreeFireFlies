# Implementation Plan: M5.3 Green-AQI v3 Evaluation

## Overview
Freeze the preregistered 90-day `green-aqi-v3` snapshot and execute the locked F5-F7 rolling-origin evaluation for horizons 1h, 2h and 3h across all five registered models.

## Architecture Decisions
- Reuse the immutable dataset builder and existing model containers.
- Parameterize the shared forecast horizon once; all model runners import it.
- Extend the rolling-origin summarizer through CLI arguments while preserving M5.2 defaults.
- Keep the database collector running; the exclusive dataset cutoff fixes snapshot contents.

## Task List

### Phase 1: Snapshot
- [x] Verify sources, hourly coverage and cutoff quality.
- [x] Build immutable `green-aqi-v3` and verify checksums/reproducibility.

### Phase 2: Evaluation support
- [x] Add tested 1h/2h/3h runner support.
- [x] Add tested configurable F5-F7 rolling-origin summaries.

### Phase 3: Experiments
- [x] Run five models for F5-F7 at each registered horizon.
- [x] Produce common-key summaries and promotion decision for each horizon.

### Checkpoint: Complete
- [x] All artifacts pass their checksums.
- [x] Required-horizon promotion gate is reported without test-guided tuning.

## Risks and Mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Missing hourly observations | Smaller common test set | Preserve missingness and compare only common prediction keys |
| Long CPU training | Delayed completion | Run existing deterministic CPU containers sequentially and retain artifacts per run |
| Existing dirty worktree | Accidental overwrite | Touch only M5.3 support files and generated dataset/experiment directories |

## Open Questions
- None; bounds, folds, models, metrics and promotion gate are locked in the protocol.
