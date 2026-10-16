# Matched traffic ablation pilot

## Decision

The seven-day TomTom preflight does **not** provide positive evidence that the
registered traffic features improve PM2.5 forecasts. Traffic should not be
claimed as a predictive contribution from this pilot and should not be added to
the primary model yet.

## Design

- Dataset: `green-aqi-v3-traffic-v1`
- Traffic interval: `[2026-09-16T16:00:00Z, 2026-09-23T15:00:00Z)`
- Spatial subset: 22 provider-supported grids; G001-G003 remain excluded
- Matched origins: 3,674 grid-hours, each containing two 30-minute TomTom samples
- Model: deterministic XGBoost with identical seed, temporal split and tuning
- Control: AQ, weather, temporal, location and grid features
- Treatment: control plus current speed, free-flow speed, congestion ratio,
  confidence and road-closure status at the forecast origin
- Comparison: exact intersection of prediction keys
- Uncertainty: paired 95% percentile bootstrap over hourly target-time blocks,
  10,000 draws

## Results

Negative MAE delta favors traffic.

| Horizon | Paired test keys | Control MAE | Traffic MAE | MAE delta | 95% block-bootstrap CI | Grid wins | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| 1h | 1,056 | 1.5238 | 1.5223 | -0.0015 | [-0.0064, 0.0038] | 17/22 | Inconclusive |
| 2h | 1,078 | 2.6596 | 2.6596 | 0.0000 | [0.0000, 0.0000] | 0/22 | No change |
| 3h | 1,100 | 3.4286 | 3.4333 | +0.0047 | [-0.0202, 0.0289] | 8/22 | Worse point estimate |

At 1 hour, the tiny MAE improvement was accompanied by slightly worse RMSE and
R2, and its confidence interval included zero. At 2 hours, the treatment made
identical test predictions. At 3 hours, all pooled point metrics were worse.
No horizon satisfied the preregistered direction, uncertainty and spatial
consistency criteria.

## Interpretation and limits

The result is a null pilot, not evidence that traffic can never help. Seven days
provides weak coverage of weekday, weekend, weather and pollution regimes, and
the treatment uses provider flow measurements rather than vehicle composition
or emissions. Static road-context and wind-aligned upstream-traffic ablations
were not included in this matched A0-versus-dynamic-flow test.

The defensible next decision is to avoid further model tuning on this test
window. If traffic remains a research priority, collect a longer preregistered
period and evaluate A0-A3 on untouched future folds.

## Reproducibility

- Dataset builder and matched runner: commit `7fca208`
- Paired summarizer: commit `e92649d`
- Immutable summary: `experiments/traffic-pilot-matched-summary/traffic-ablation-summary.json`
- All six experiment checksums and exact paired prediction keys were validated
  before summary creation.
