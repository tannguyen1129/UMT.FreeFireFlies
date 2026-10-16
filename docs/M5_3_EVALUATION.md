# M5.3 Green-AQI v3 Evaluation

## Outcome

The preregistered M5.3 evaluation completed all 45 experiments (three future
folds, three forecast horizons and five models). The required 1-hour promotion
gate did **not** pass, so the residual dynamic ST-GNN is not promoted.

The 2-hour and 3-hour secondary analyses passed their gates. They are useful
evidence that residual wind-dynamic spatial modelling becomes more valuable at
longer horizons, but the protocol does not allow those results to override the
required 1-hour decision.

## Frozen dataset

- Dataset: `green-aqi-v3`
- Interval: `[2026-07-18T00:00:00Z, 2026-10-16T00:00:00Z)`
- Grid: `hcmc-grid-v1`, 25 points, hourly cadence
- AQ source: OpenWeatherMap
- Weather source: Open-Meteo
- Expected rows per table: 54,000
- AQ missing: 2,400 (4.44%); weather missing: 0
- Duplicate keys: 0; interpolation: none; future leakage: false
- Snapshot rebuild result: byte-identical (`status: unchanged`)

## Pooled common-key test results

Each model is scored on 12,000 common test predictions per horizon.

| Horizon | Model | MAE | RMSE | R2 |
|---|---|---:|---:|---:|
| 1h | Persistence | 1.7339 | 3.2149 | 0.9669 |
| 1h | Residual dynamic ST-GNN | **1.7263** | 3.2177 | 0.9668 |
| 2h | Persistence | 3.3301 | 5.5887 | 0.9000 |
| 2h | Residual dynamic ST-GNN | **3.2305** | **5.3223** | **0.9093** |
| 3h | Persistence | 4.8143 | 7.6704 | 0.8116 |
| 3h | Residual dynamic ST-GNN | **4.3471** | **6.7058** | **0.8560** |

At 1 hour, the candidate improved pooled MAE and won 21/25 grids, but it lost
slightly on pooled RMSE and R2 and won only 1/3 fold MAEs. The gate required all
pooled metrics to improve and at least 2/3 fold wins.

At both 2 and 3 hours, the candidate improved all pooled metrics, won 2/3 fold
MAEs, and won 21/25 and 24/25 grids respectively.

## Reproducibility checks

- All experiment checksums were validated by the summarizer.
- All 45 prediction artifacts were checked in full; every input-to-target
  timestamp delta matched its configured 1h, 2h or 3h horizon.
- The M5.2 default summary was regenerated and remained byte-identical.
- Dataset snapshot revision: `3fb3fbe8795848cd5023c0cd317ffa0db90f89a1`
- Experiment runner revision: `a0f8565befa83c5911d5f21c8ee023fa1568d754`

## Scope limitation: traffic

M5.3 evaluates AQ, weather and the wind-adjusted dynamic graph. Traffic is not a
feature in `green-aqi-v3` or in these five registered models. Therefore this
evaluation cannot establish whether traffic data contributes predictive value.
That question requires the separately planned traffic dataset and matched
with/without-traffic ablation described in `TRAFFIC_EXTENSION_PLAN.md`.

The locked post-evaluation diagnostics are reported separately in
`M5_3_ERROR_SLICE_ANALYSIS.md`.
