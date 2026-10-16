# Spec: Prospectively validated safe hybrid PM2.5 forecast

## Status

Accepted and implemented on 2026-10-16. The machine-readable protocol was
frozen before the prospective window under commit `8383347`.

## Objective

Build and prospectively validate a horizon-aware forecasting policy for the 25
TP.HCM research grids. The policy must retain persistence where the learned
model is not trusted and use the residual dynamic ST-GNN only where it can add
useful 2-3 hour foresight.

The system output for every forecast is:

- PM2.5 prediction at 1h, 2h and 3h;
- selected model (`persistence` or `residual-dynamic-stgnn`);
- selection reason and reliability flags;
- input-validity state and an explicit unavailable outcome when no safe
  prediction can be produced;
- forecast origin, target timestamp and grid identifier.

The research question is not merely whether one model has lower average error.
It is whether a frozen selection policy improves 2-3 hour forecasts over
persistence while reducing the known high-pollution failure mode of the raw
dynamic model on completely untouched future data.

## Assumptions to approve

1. The untouched forecast-origin interval is
   `[2026-10-17T00:00:00Z, 2026-11-16T00:00:00Z)` (30 days).
2. Targets up to three hours after the final origin are collected; the earliest
   permissible evaluation time is `2026-11-16T03:00:00Z`.
3. No metric, prediction or slice from that interval may be inspected before
   the evaluation opens.
4. The currently locked `green-aqi-v3` and its pre-test train/validation data
   are the only sources allowed to fit models and guardrail thresholds.
5. Traffic is out of scope following the null seven-day pilot.

## Frozen selector

For each grid and forecast origin, compute persistence and residual dynamic
ST-GNN predictions using frozen training code and hyperparameters.

### Horizon 1

Always select persistence. This is a deliberate safety decision because M5.3
did not pass its required 1-hour promotion gate.

### Horizons 2 and 3

Select persistence when either condition is true:

1. the observed PM2.5 at the forecast origin is at least 35 µg/m³; or
2. `abs(dynamic_prediction - persistence_prediction)` exceeds `Q95_h`, the
   horizon-specific 95th percentile of absolute observed PM2.5 changes learned
   only from eligible historical train/validation timestamps.

Otherwise select the residual dynamic ST-GNN.

`Q95_h` must be computed and recorded before the future window is opened. It
must exclude all M5.2/M5.3 test timestamps and every timestamp on or after
`2026-10-17T00:00:00Z`. No per-grid threshold, manual override or tuning against
future results is permitted.

### Exhaustive decision order

The first matching rule selects the output. Later rules may still be emitted as
secondary flags, but they cannot silently override the primary reason.

| Priority | Condition | Output | Primary reason |
|---:|---|---|---|
| 1 | Horizon is not 1, 2 or 3 | No forecast | `unavailable_invalid_horizon` |
| 2 | Origin PM2.5 is missing, non-finite, negative or not timestamped at the origin | No forecast | `unavailable_origin_pm25` |
| 3 | Persistence prediction is missing, non-finite or not derived from the origin observation | No forecast | `unavailable_persistence` |
| 4 | Horizon is 1 | Persistence | `baseline_required_h1` |
| 5 | Dynamic prediction is missing, non-finite, has incomplete model inputs or failed inference | Persistence | `baseline_dynamic_unavailable` |
| 6 | H2/H3 threshold manifest is missing or fails checksum/provenance validation | No forecast | `unavailable_selector_manifest` |
| 7 | Origin PM2.5 is at least 35 µg/m³ | Persistence | `baseline_high_origin_pm25` |
| 8 | Absolute dynamic-persistence correction exceeds `Q95_h` | Persistence | `baseline_correction_out_of_range` |
| 9 | All guardrails pass | Dynamic ST-GNN | `dynamic_within_guardrails` |

This ordering handles overlapping conditions deterministically. For example, a
high-PM2.5 observation with a failed dynamic inference selects persistence due
to `baseline_dynamic_unavailable`; `high_origin_pm25` remains a secondary flag.
A missing origin observation does not fall back because persistence itself is
undefined.

The explanation payload must include:

- selected model or `null` when unavailable;
- primary reason code and human-readable Vietnamese explanation;
- all triggered secondary flags;
- origin PM2.5, both candidate predictions when available, correction magnitude
  and applicable Q95 threshold;
- timestamps, model revisions, dataset revision and selector-manifest checksum.

The reliability output is categorical, not a calibrated probability. Its
normal selection reasons are:

- `baseline_required_h1`;
- `baseline_high_origin_pm25`;
- `baseline_correction_out_of_range`;
- `dynamic_within_guardrails`.

Unavailable and degraded-input reasons from the decision table are equally
mandatory and must never be converted into a numeric forecast.

## Evaluation protocol

### Comparators

- persistence alone;
- residual dynamic ST-GNN alone;
- frozen hybrid selector.

All comparisons use the exact intersection of valid prediction keys. Metrics
are MAE (primary), RMSE and R2 (secondary), with paired resampling by target
timestamp rather than by individual grid row.

### Temporal and spatial checks

- Four consecutive seven-day blocks beginning 2026-10-17; the final two days
  remain included in pooled metrics but are not treated as a fifth fold.
- Per-grid results for all 25 grids.
- Predefined safety slice: origin PM2.5 at least 35 µg/m³.
- Selector reason counts and error metrics by reason.

### Success criteria

The solution is supported only if every condition below passes:

1. At both h2 and h3, hybrid pooled MAE and RMSE are lower and R2 is higher than
   persistence.
2. At both h2 and h3, the paired timestamp-block bootstrap 95% CI for hybrid
   minus persistence MAE lies entirely below zero.
3. At both h2 and h3, hybrid MAE beats persistence in at least 3/4 weekly
   blocks and at least 13/25 grids.
4. In the high-origin-PM2.5 slice, hybrid MAE is no worse than persistence by
   more than 5% and is lower than raw dynamic ST-GNN MAE.
5. Hybrid pooled MAE is not more than 1% worse than raw dynamic ST-GNN at h2 or
   h3, preventing a safety policy that discards most predictive benefit.
6. At h1, hybrid predictions are byte-equivalent to persistence predictions.
7. Dataset, model, selector and evaluation artifacts pass their checksums and
   contain no forecast-origin feature observed after the origin timestamp.

Failure of any condition is a valid null result. It blocks claims that the
selector is a completed solution and triggers a new preregistration on a later
future window rather than tuning on this one.

## Commands

The implementation must provide these repository commands before the protocol
is activated:

```bash
# Unit tests
docker run --rm --entrypoint python -v "$PWD/research/ml:/app:ro" \
  green-aqi-research-ml-baseline:latest -m unittest /app/test_safe_selector.py

# Freeze selector thresholds and manifest
python /app/freeze_safe_selector.py --dataset-dir /datasets/green-aqi-v3 \
  --output-dir /experiments/safe-selector-v1

# Evaluate only after 2026-11-16T03:00:00Z
python /app/evaluate_safe_selector.py --selector-dir /experiments/safe-selector-v1 \
  --dataset-dir /datasets/green-aqi-v4-future \
  --output-dir /experiments/safe-selector-v1-future-evaluation
```

Exact container wrappers may change during planning, but the three operations
and their immutable inputs/outputs may not.

## Project structure

- `research/ml/`: selector, threshold-freezing and evaluation code plus tests.
- `research/ml/protocols/`: immutable machine-readable preregistration.
- `datasets/green-aqi-v4-future/`: future snapshot created only after cutoff.
- `experiments/safe-selector-v1/`: frozen thresholds and model provenance.
- `experiments/safe-selector-v1-future-evaluation/`: one-shot future result.
- `docs/`: research decision and final interpretation.

## Code style

Selector logic must remain a small pure function with explicit reasons. Input
validation and degraded-mode rules execute before this normal path:

```python
if horizon_hours == 1:
    return persistence, "baseline_required_h1"
if origin_pm25 >= 35:
    return persistence, "baseline_high_origin_pm25"
if abs(dynamic - persistence) > correction_q95[horizon_hours]:
    return persistence, "baseline_correction_out_of_range"
return dynamic, "dynamic_within_guardrails"
```

No learned meta-classifier, hidden override or test-dependent threshold is in
scope for v1.

## Testing strategy

- Unit tests: every selector branch, exact threshold boundaries and missing or
  invalid inputs; the nine decision-table rows are mandatory cases.
- Explanation tests: every outcome has a stable reason code, Vietnamese text,
  provenance and the numeric values needed to reproduce the decision.
- Artifact tests: immutable manifests, checksums, cutoff timestamps and source
  provenance.
- Integration test: identical prediction keys across all three comparators and
  exact h1 equality with persistence.
- Leakage test: every feature timestamp is no later than forecast origin.
- One-shot prospective evaluation after the cutoff; no exploratory reruns with
  changed thresholds.

## Boundaries

### Always

- Record git revision, dataset checksums, model checksums and threshold values.
- Keep collection running independently of evaluation.
- Report null and negative results alongside positive results.
- Use only information available at forecast origin for selection.

### Ask first

- Change the 30-day future interval or success thresholds.
- Add a new selector input, model, grid subset or external data source.
- Retrain models during the frozen future interval.

### Never

- Read future-window outcomes before selector and protocol hashes are frozen.
- Tune against the future interval after any result is observed.
- Use target PM2.5, future weather or later traffic to choose a model.
- Describe categorical reliability flags as calibrated probabilities.

## Success criteria for implementation readiness

- This specification is explicitly approved.
- A machine-readable protocol exactly matching it is committed and hashed
  before any future outcome is inspected.
- Selector and threshold-freezing tests pass.
- The frozen selector manifest exists before `2026-10-17T00:00:00Z`, or the
  future interval is moved forward before data inspection.
- The existing collector is verified healthy through the future cutoff.

## Open questions

None. The interval, 35 µg/m³ guardrail, 5% high-PM non-inferiority margin,
strict all-criteria gate and exhaustive explanation contract are approved.
