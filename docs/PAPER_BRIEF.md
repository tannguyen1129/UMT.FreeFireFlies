# Brief: draft a research paper (Green AQI, safe forecast selector)

You are drafting a paper from verified results. Use ONLY the facts and numbers below.
Where something is marked [TO FILL], leave the placeholder in the draft; do not invent it.
Do not round numbers differently or compute new statistics. Write in English, academic tone.

## Working title (suggestions, pick or improve)
- "When the Ground Truth Moves: A Pre-registered Prospective Evaluation of Graph-Based PM2.5 Nowcasting"
- "A Safe Selector for Short-Horizon PM2.5 Forecasting: Prospective Null Result, Diagnosis, and Temporal Validation"

## One-paragraph story
We pre-registered a "safe selector" that chooses, per grid cell and horizon, between a
persistence forecast and a residual dynamic spatio-temporal GNN for 1-3 h PM2.5 in Ho Chi Minh City,
then ran it live for 30 days and evaluated once. It failed (null result). Post-hoc analysis showed
(a) the selector's guardrail was inverted and (b) most of the measured error came from the data
provider revising its historical values after first publication, so live inputs and later
"ground truth" were different series. A corrected selector (v2) was pre-registered and passed all
six gates applicable to retrospective data (the selector-replay check has no live artifacts to
replay and is not applicable) on an untouched temporal hold-out (Oct-Dec 2023, 2024, 2025). A second
pre-registered prospective run (28 days, 17 Nov - 15 Dec 2026) scored against the first-release
series is in progress; its result section is a placeholder.

## Contributions (claim exactly these)
1. A fully pre-registered, one-shot prospective evaluation protocol for an air-quality forecaster
   (frozen protocol checksum, embargo, immutable blinded forecast artifacts, selector replay), and an
   honest null result from it.
2. Evidence that OpenWeather air_pollution "history" values are revised after first publication,
   and that evaluating live forecasts against revised history inflates error: on the v1 window the
   live persistence input differed from the later history value at the same hour by MAE 3.46 ug/m3.
3. A simple selector (v2) that, on a retrospective hold-out of three autumn/winter seasons
   (493,125 scored forecasts), was not worse than persistence pooled, in any of 9 months, in any of
   25 grid cells, or on the high-PM slice, while staying within 1% of the raw GNN's MAE
   (+0.49% h2, +0.64% h3), i.e. retaining about 87% (h2) and 86% (h3) of the GNN's MAE
   improvement over persistence.
4. A recommended practice: score live forecasts against the first-release series that was actually
   available at forecast time, and report revised-history scores as secondary.

## Do NOT claim
- That v2 beats the raw dynamic GNN (it does not: v2 is within 1% of it, slightly worse).
- That v2 keeps ">99%" of the GNN's gain. The 1% gate bounds v2's MAE relative to the GNN's MAE,
  not the share of the improvement: v2 retains ~87% (h2: 0.53 of 0.61) and ~86% (h3: 0.93 of 1.08)
  of the GNN's MAE reduction versus persistence.
- That v2 is "never" worse than persistence. Only the pre-registered aggregates were tested
  (pooled, month blocks, grid cells, high-PM slice); individual forecasts can be worse.
- "7/7 gates" for the hold-out. Say "all six applicable gates"; the selector-replay part of the
  integrity gate is not applicable to retrospective data and its leakage check cannot fail by
  construction there (inputs are built only from slots at or before the origin).
- That v2 is prospectively validated (the 28-day run is not finished).
- That the "inverted guardrail" pattern generalises: on the hold-out, raw dynamic also beat
  persistence below 35 ug/m3 (h2 5.20 vs 5.35; h3 8.09 vs 8.37), so the v1-window pattern did not
  replicate; it is more consistent with the source-revision effect.
- Any causal reason for OWM's revisions (we only observe that values change).

## Setting [TO FILL where marked]
- Study area: Ho Chi Minh City, grid "hcmc-grid-v1", 25 grid points. [TO FILL: bounding box/spacing]
- Data: OpenWeather air_pollution (live "current" every 10 min [TO FILL: collection start date]; "history" whole-hour
  via backfill), Open-Meteo hourly weather (7 variables: temperature, humidity, pressure, wind speed,
  wind direction, cloud cover, rain).
- Inputs: 24 hourly slots ending at the forecast origin; PM2.5 + weather + hour/day sin-cos + lat/lon.
- Models: persistence (identity); residual dynamic ST-GNN, one model per horizon h = 1, 2, 3.
  [TO FILL: architecture, training period, training dataset green-aqi-v3 details]
- Training data are revised-history values (train/serve skew vs live first-release inputs; noted as a limitation).

## Selector v1 (pre-registered 2026-10-16)
- h1: always persistence.
- h2/h3: persistence if origin PM2.5 >= 35 ug/m3 or |dynamic - persistence| > Q95 correction
  (h2 5.51, h3 7.58); otherwise dynamic.

## v1 prospective evaluation (null result)
Window: origins 2026-10-17 00:00 to 2026-11-16 00:00 UTC, hourly; 720/720 origins written
(719 ok, 1 degraded). Outcome: OWM history whole-hour PM2.5 (revised). Evaluated once, 2026-11-16.

| h | n | persistence MAE / RMSE / R2 | dynamic MAE / RMSE / R2 | v1 selector MAE / RMSE / R2 | v1 - persistence MAE, 95% CI |
|---|---|---|---|---|---|
| 1 | 17,950 | 3.766 / 6.986 / 0.759 | 4.187 / 6.996 / 0.758 | = persistence | [0, 0] |
| 2 | 17,925 | 4.152 / 7.631 / 0.713 | 4.916 / 7.574 / 0.717 | 5.018 / 7.949 / 0.688 | [0.770, 0.964] |
| 3 | 17,900 | 4.589 / 8.278 / 0.662 | 5.576 / 8.088 / 0.678 | 5.743 / 8.699 / 0.627 | [1.031, 1.281] |

High-PM slice (origin >= 35): h2 n=2,145, MAE persistence 13.63, dynamic 12.78, v1 13.63;
h3 n=2,133, 14.98 / 13.59 / 14.98. Weekly wins 0/4, grid wins 0/25 at h2 and h3.
Gates: integrity PASS, h1 = persistence PASS; pooled, CI, weekly/grid, high-PM safety, retention FAIL (5/7 failed).
Note: even live, dynamic beat persistence on the high-PM slice, but v1 forced persistence there.

## Diagnosis (exploratory, post-hoc, label it so)
- Live input vs later history at the same origin hour: MAE 3.46 ug/m3. With history values at the
  origin, h1 persistence MAE would be 1.13 instead of 3.77.
- Mechanism measured on 2026-11-16: the OWM "current" value read at time T equals the history value
  of the nearest whole hour as first published (it switches ~30 min before the hour); re-fetching
  history hours to days later returns revised values (typical revision MAE 1-5 ug/m3; often fewer than
  half of hours unchanged). The offset is therefore a property of the ground truth, not a clock or
  endpoint error, and cannot be removed on the input side in real time.
- Candidate selectors compared on the scored v1 window (exploratory only, used to choose one
  candidate): "dynamic only when origin >= 35, else persistence" gave h2 MAE 4.050 vs 4.152 and
  h3 4.423 vs 4.589, winning 4/4 weeks and 25/25 grids. Threshold 35 kept from v1, not tuned
  (25 looked marginally better and was deliberately not chosen).

## Selector v2 (pre-registered 2026-11-16 before any hold-out data was downloaded)
- h1: persistence. h2/h3: dynamic if origin PM2.5 >= 35, else persistence. No other guardrail.
- Same frozen models, no retraining; offline inference reproduces the frozen test predictions (max abs diff < 1e-3).

## v2 temporal hold-out (retrospective, NOT prospective): supported, all 6 applicable gates passed
(The evaluator reports 7/7, but its selector-replay count is fixed at 0 and its leakage check cannot
fire on retrospective inputs; only the checksum part of the integrity gate is a real test here.)
Periods: Oct-Dec of 2023, 2024, 2025 (history AQ + Open-Meteo archive). 6,624 origins, 48 skipped for
missing input (all 2023); 493,125 scored rows. Blocks: 9 calendar months.

| h | persistence MAE | dynamic MAE | v2 MAE | v1 replay MAE | v2 - persistence 95% CI | months won | grids won |
|---|---|---|---|---|---|---|---|
| 2 | 17.07 | 16.46 | 16.54 | 17.00 | [-0.577, -0.494] | 9/9 | 25/25 |
| 3 | 24.02 | 22.94 | 23.09 | 23.87 | [-0.992, -0.861] | 9/9 | 25/25 |

High-PM slice (n = 75,991): h2 v2 29.55 vs persistence 30.70; h3 40.21 vs 42.21.
Retention vs raw dynamic: +0.49% (h2), +0.64% (h3), within the 1% gate. h1 identical to persistence.
Share of the GNN's MAE improvement over persistence kept by v2 (derived from the table above):
h2 (17.07-16.54)/(17.07-16.46) = 0.53/0.61 ~ 87%; h3 (24.02-23.09)/(24.02-22.94) = 0.93/1.08 ~ 86%.
(Absolute errors are higher than in the v1 window because Oct-Dec in these years had much higher PM2.5.)

## v2 prospective confirmation (in progress) — leave as placeholder
- Pre-registered 2026-11-16, window 2026-11-17 to 2026-12-15 (28 days, 4 weekly blocks, >= 3/4 weeks
  and >= 13/25 grids), evaluation opens 2026-12-15 03:00 UTC, one shot.
- Primary outcome: first-release value (same series and same 45-minute rule as the inputs).
  Secondary, non-gating: revised history (v1 definition).
- [TO FILL after 2026-12-15: results table, gates, interpretation; block-bootstrap CIs next to the
  gated iid CI; whole-hour input audit count; lock SHA256 recorded in evaluation.json]
- Practical significance (secondary, pre-specified 2026-11-17, non-gating): category accuracy under
  VN_AQI (QD 1459/QD-TCMT) and US EPA 2024 breakpoints, and alert POD/FAR/CSI (EPA >= USG, >= Unhealthy;
  VN_AQI >= Kem, >= Xau) for persistence, dynamic and v2, with block-bootstrap CIs. Hourly values are
  categorised directly (official indices use NowCast/24 h means): state as a simplification.
  [TO FILL after 2026-12-15]

## Evaluation protocol details (methods section)
- Seven gates (all must pass): pooled better than persistence (MAE, RMSE lower, R2 higher) at h2 and h3;
  bootstrap 95% CI of mean per-target-timestamp MAE difference entirely below zero (10,000 draws, seed 42+h);
  block and grid majority; high-PM safety (slice non-empty, selector not worse than persistence);
  retention within 1% of raw dynamic; h1 byte-equal to persistence; integrity and no leakage
  (checksums, no outcome fields in artifacts, no input after origin, zero selector-replay mismatches).
  On retrospective hold-out data the selector-replay and input-after-origin parts are not applicable
  (no live artifacts exist; inputs are taken only from slots at or before the origin), so report the
  hold-out as passing all six applicable gates.
- Valid keys: exact intersection where all comparators are finite and the outcome exists.
- Forecast artifacts are immutable, blinded (no outcome fields) and written hourly by the live runner.
- Any failed gate = null result; no retuning on an evaluated window.
- Lock addendum (2026-11-17, before evaluation opened, published with its commit): SHA256 of the
  evaluator, gate/metric/bootstrap helpers, selector, outcome-freeze script and first-release SQL
  are pinned; the evaluator and freeze refuse to run if any differ, and the outcome is computed from
  the pinned SQL. No gate or definition changed. Adds two NON-GATING reports: a moving block
  bootstrap CI (24 h blocks; 12 h and 48 h as sensitivity) for temporal autocorrelation, and a count
  of live inputs taken from revised whole-hour rows (expected 0). Report both whatever they show.

## Limitations to state
- Single provider (OWM) and single city; OWM values are model products, not station measurements.
- Train/serve skew: models trained on revised history, run on first-release inputs.
- Weather train/serve skew: training and hold-out weather come from the Open-Meteo archive
  (reanalysis, which assimilates observations around each hour), whereas the live runner uses the
  Open-Meteo forecast API (past_days=2). The hold-out therefore gives the GNN better weather inputs
  than deployment does, which may overstate its advantage over persistence (which uses no weather).
- Hold-out is retrospective; only the prospective run tests real deployment. It also uses revised
  history for both inputs and outcome, so it validates v2 on the revised series, not on the
  first-release series that the prospective run and recommendation 4 are about.
- Short prospective windows; few high-PM hours in Nov-Dec could make the safety gate fail by design.
- Revision magnitude was measured over a limited period; an hourly revision study is ongoing. Its
  analysis plan was pre-specified and timestamped on 2026-11-17 before any snapshot value was read
  (research/ml/protocols/owm-revision-study-plan.json: revision size by age, settling time, PM level,
  timing, and how much scoring against revised values changes measured MAE). It runs only after the
  v2 evaluation. Amendment 1 (same day, before any value was read) fixed an unobservable age-168 h
  definition; the analysis code was pinned and timestamped before unblinding.
  [TO FILL after 2026-12-22: Q1-Q6 tables]

## Suggested structure
1. Introduction (operational nowcasting, why prospective evaluation and pre-registration matter)
2. Related work [TO FILL: GNN air-quality forecasting; pre-registration in ML; data revisions/vintages
   in forecasting, e.g. real-time vs revised data in macroeconomics]
3. Data and models (M5 baselines: cite gates_by_model from the rolling-origin summaries; only the
   residual dynamic ST-GNN passes at h2/h3 and no model passes at h1, so choosing the best model on the
   test folds does not change the conclusion)
4. Pre-registered protocol
5. v1 prospective result (null)
6. Diagnosis: ground-truth revision
7. v2 and the temporal hold-out
8. v2 prospective confirmation [placeholder]
9. Discussion: evaluating against first-release data; lessons for operational ML
10. Limitations and conclusion
