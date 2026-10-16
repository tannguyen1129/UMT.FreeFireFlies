# M5.3 error and slice analysis

## Purpose and decision status

This diagnostic analysis explains where the residual dynamic ST-GNN improves
or degrades relative to persistence. It uses the locked M5.3 F5-F7 test
predictions and does not retrain, select or promote a model. The original M5.3
decision remains unchanged: no promotion at the required 1-hour horizon.

All results use exact paired prediction keys. Each horizon contains 12,000 test
pairs across 25 grids and three non-overlapping future folds.

## Predefined slices

- Local time zone: Asia/Ho_Chi_Minh
- Hour bands: 00-05, 06-09, 10-15, 16-19 and 20-23
- Day type: weekday versus weekend
- Rain: zero versus greater than zero
- Wind: below 2 m/s versus at least 2 m/s
- Target PM2.5: below 15, 15-35 and at least 35 µg/m³
- PM2.5 change from forecast origin: falling by at least 5, stable within 5,
  or rising by at least 5 µg/m³

Negative MAE deltas below favor the residual dynamic ST-GNN.

## Overall and fold stability

| Horizon | Overall MAE delta | Candidate error win rate | Fold MAE deltas (F5, F6, F7) |
|---|---:|---:|---|
| 1h | -0.0076 | 51.9% | +0.0379, +0.0969, -0.1826 |
| 2h | -0.0996 | 51.1% | +0.2984, -0.2880, -0.3441 |
| 3h | -0.4672 | 54.4% | +0.3144, -1.2110, -0.5113 |

The longer-horizon gain is real in the pooled test set but remains regime
dependent. F5 is worse at every horizon, while the large h2/h3 gains come from
later folds. This supports monitoring temporal drift rather than claiming a
uniform improvement.

## Strongest regimes

| Horizon | Slice | Pairs | MAE delta | Candidate win rate |
|---|---|---:|---:|---:|
| 1h | PM2.5 falling by at least 5 | 360 | -2.2261 | 82.5% |
| 1h | Local time 20-23 | 2,000 | -0.5627 | 66.7% |
| 2h | PM2.5 falling by at least 5 | 1,066 | -3.4076 | 77.1% |
| 2h | Local time 20-23 | 2,000 | -0.9484 | 65.9% |
| 3h | PM2.5 falling by at least 5 | 1,850 | -5.4663 | 88.1% |
| 3h | Local time 10-15 | 3,000 | -1.8332 | 65.8% |

The dominant benefit is correction of persistence during falling-pollution
episodes. Persistence necessarily lags a rapid decline; the residual model is
able to predict a negative change. This effect grows with forecast horizon.

## Weakest regimes

| Horizon | Slice | Pairs | MAE delta | Candidate win rate |
|---|---|---:|---:|---:|
| 1h | Target PM2.5 at least 35 | 1,968 | +0.4560 | 41.2% |
| 1h | Local time 10-15 | 3,000 | +0.2678 | 53.8% |
| 2h | Target PM2.5 at least 35 | 1,968 | +0.7147 | 47.7% |
| 2h | Wind at least 2 m/s | 4,042 | +0.4678 | 42.1% |
| 3h | Local time 16-19 | 2,000 | +1.0406 | 37.2% |
| 3h | Stable PM2.5 | 8,088 | +0.6010 | 43.4% |

High-pollution targets are worse at every horizon. The model therefore should
not replace persistence for alert-sensitive high-PM2.5 operation. At h3 it also
over-corrects stable periods and performs poorly during the 16-19 local-time
band.

## Environmental and spatial findings

- Low-wind conditions favor the candidate at every horizon; high-wind
  conditions are worse at h1/h2 and nearly neutral at h3. The wind-dynamic
  graph therefore does not yet demonstrate a uniform high-wind advantage.
- No-rain periods favor the candidate at all horizons. Rain periods are worse
  at h1/h2 and improve only modestly at h3.
- The candidate wins grid-level MAE on 21/25, 21/25 and 24/25 grids at h1, h2
  and h3 respectively.
- HCMC-G001 is the worst grid at all horizons, with MAE deltas +0.4332,
  +0.7837 and +0.7293. This repeated spatial failure deserves data/context
  review before any deployment decision.

## Research interpretation

The residual dynamic model's main contribution is not uniformly lower error.
It is better at anticipating changes that persistence cannot represent,
especially downward transitions at longer horizons. Its main risks are severe
pollution, some high-wind regimes, and h3 evening/stable conditions.

The next model-development hypothesis should therefore be registered against
new future data: constrain residual corrections or add a regime-aware fallback
to persistence for high-PM2.5 and stable/evening conditions. The current test
windows must not be reused to tune that rule.

## Artifacts

- `experiments/m5.3-error-slice-analysis/slice-analysis.json`
- `experiments/m5.3-error-slice-analysis/slice-metrics.csv`
- `experiments/m5.3-error-slice-analysis/checksums.json`
- Analysis implementation revision: `2bcf7dc`
