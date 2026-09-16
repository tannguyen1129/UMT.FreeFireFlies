# M5.2 — Rolling-origin evaluation on green-aqi-v2

## Protocol

- Forecast target: PM2.5 at +1 hour
- Dataset: immutable `green-aqi-v2`
- Models: Persistence, XGBoost, LSTM, Static ST-GNN, Residual Dynamic ST-GNN
- Four expanding-window folds
- Validation immediately precedes each seven-day test window
- No shuffle; scalers fit on each fold's train partition only
- Final comparison uses the intersection of `(fold, grid, target timestamp)`
  predictions available from every model
- Common pooled sample count: 16,150

| Fold | Train end (exclusive) | Validation | Test | Common samples |
| --- | --- | --- | --- | ---: |
| F1 | 2026-08-03 | 2026-08-03 to 2026-08-07 | 2026-08-07 to 2026-08-14 | 4,200 |
| F2 | 2026-08-14 | 2026-08-14 to 2026-08-18 | 2026-08-18 to 2026-08-25 | 4,200 |
| F3 | 2026-08-25 | 2026-08-25 to 2026-08-29 | 2026-08-29 to 2026-09-05 | 3,575 |
| F4 | 2026-09-05 | 2026-09-05 to 2026-09-09 | 2026-09-09 to 2026-09-16 | 4,175 |

## Pooled common-test results

| Rank | Model | MAE | RMSE | R2 |
| ---: | --- | ---: | ---: | ---: |
| 1 | Persistence | 0.4752 | 0.9341 | 0.9723 |
| 2 | Residual Dynamic ST-GNN | 0.4877 | **0.8832** | **0.9752** |
| 3 | XGBoost | 0.8056 | 2.7697 | 0.7564 |
| 4 | LSTM | 0.8230 | 1.9705 | 0.8767 |
| 5 | Static ST-GNN | 1.0797 | 2.0044 | 0.8724 |

Residual Dynamic ST-GNN beat Persistence on fold MAE in F2, F3, and F4, but
lost F1 by enough to make pooled MAE worse. It improved pooled RMSE and R2,
indicating fewer/lower large errors, but won pooled per-grid MAE on only 3 of 25
grid points.

## Promotion decision

**Rejected for M6 production routing.** The candidate failed two required gates:

- pooled MAE must beat Persistence;
- pooled per-grid MAE must win on a majority of grid points.

Passing RMSE/R2 and three of four folds is promising but insufficient for a
forecast-aware routing dependency. Continue collecting data and repeat the
pre-registered evaluation on a longer dataset; do not tune against these test
windows.

Machine-readable results and checksums are in
`experiments/m5.2-rolling-origin-summary/`.
