# Safe selector v1 — one-shot prospective evaluation

Registered before `evaluation_opens` (`2026-11-16T03:00:00Z`). The evaluator
(`research/ml/evaluate_safe_selector.py`) and this procedure are committed before
any future-window outcome is fetched, joined or inspected. The frozen protocol
(`research/ml/protocols/safe-selector-v1.json`, SHA256 `79f89529…b7a7`) is not
modified.

## Pre-evaluation state (read-only, no outcomes)

Checked `2026-11-15T20:45Z` with the evaluator's integrity functions only:

- protocol, selector manifest, model manifest, model artifacts and selector source
  checksums: pass;
- 717 of 720 origins written at that time (the remaining three are scheduled for
  21:00–23:00 UTC); 716 `ok`, 1 `degraded` (`2026-11-02T15:00Z`);
- no outcome fields in artifacts and no feature timestamp after its origin;
- replaying the frozen selector on all 53,775 stored predictions: 0 mismatches;
- all 17,925 h1 hybrid predictions are byte-equal to persistence.

## Interpretation fixed before evaluation

These choices resolve details the spec leaves implicit. They are fixed here and
must not change after outcomes are seen.

| Item | Rule |
|---|---|
| Outcome | `pm2_5` of the whole-hour row in `green-aqi-v4-future/air_quality.parquet` at `target_timestamp`; rows with `is_missing=true` have no outcome. Same definition as `green-aqi-v3`, which produced the Q95 thresholds. |
| Valid keys | Per horizon, the exact intersection where persistence, dynamic and hybrid are all finite and the outcome exists. The degraded origin (no dynamic prediction) is therefore excluded for all comparators; it is still counted in reason counts. |
| Missing origins | Reported in `integrity.missing_origins`; they contribute no keys. Not a gate failure by themselves. |
| Weekly blocks | Assigned by forecast origin, using the four blocks in the protocol. The final two days count only in pooled metrics. |
| Grid majority | Wins counted over all 25 grids; a grid with no valid keys is not a win. |
| High-PM2.5 slice | Origin PM2.5 = persistence prediction ≥ 35 µg/m³, evaluated at h2 and h3. If the slice is empty the gate fails (safety not demonstrated). |
| Bootstrap | Mean per-target-timestamp difference of absolute errors (hybrid − persistence), 10,000 percentile draws, seed `42 + horizon`, same function as the traffic pilot (`summarize_traffic_ablation.bootstrap_mean_ci`). |
| Gate 7 | Fails on any checksum mismatch, outcome field in an artifact, origin/blinding mismatch, feature after origin, artifact outside the window, or any selector-replay mismatch. |

Known limitation, recorded and not corrected: the live persistence input is the
latest OpenWeather *current* observation at most 45 minutes before the origin,
whereas outcomes are OpenWeather *history* whole-hour values. Both comparators
that use persistence share this offset; it is reported, not tuned.

## Procedure (run once, after `2026-11-16T03:00:00Z`)

```bash
cd /opt/green-aqi/src/UMT.FreeFireFlies
C="docker compose --env-file deploy/.env -f deploy/compose.research.yml --profile tools"

# 1. Fetch whole-hour AQ outcomes for the targets (history endpoint, idempotent).
$C run --rm backfill --start-date 2026-10-17 --end-date 2026-11-17 \
  --grid-version hcmc-grid-v1 --source air-quality --batch-size 2

# 2. Freeze the outcome snapshot (immutable; exits if it already exists with other bytes).
$C run --rm dataset-builder --dataset-id green-aqi-v4-future \
  --grid-version hcmc-grid-v1 \
  --start-time 2026-10-17T00:00:00Z --end-time 2026-11-16T03:00:00Z \
  --aq-source openweathermap --weather-source open-meteo \
  --git-commit "$(git rev-parse HEAD)"

# 3. Evaluate once. Refuses before the embargo and if the output already exists.
R=$PWD
docker run --rm --network none --entrypoint python \
  -v "$R/research/ml:/app:ro" -v "$R/experiments:/experiments" \
  -v "$R/datasets:/datasets:ro" \
  -v green-aqi-research_prospective_forecasts:/forecasts:ro \
  -w /app green-aqi-research-prospective-forecast:latest \
  /app/evaluate_safe_selector.py \
  --selector-dir /experiments/safe-selector-v1 \
  --dataset-dir /datasets/green-aqi-v4-future \
  --output-dir /experiments/safe-selector-v1-future-evaluation \
  --git-commit "$(git rev-parse HEAD)"
```

Before step 3, confirm only completeness (row counts and `is_missing` rate in
`datasets/green-aqi-v4-future/metadata.json`); do not look at PM2.5 values.

The result is `experiments/safe-selector-v1-future-evaluation/evaluation.json`
with its checksum. `supported` is true only if all seven gates pass; otherwise
it is a valid null result and the protocol's failure policy applies.

## Tests

```bash
docker run --rm --network none --entrypoint python -v "$PWD/research/ml:/app:ro" -w /app \
  green-aqi-research-prospective-forecast:latest -m unittest test_evaluate_safe_selector
```

Synthetic fixtures cover: all gates passing, embargo refusal, tampered hybrid
(replay mismatch), feature after origin, missing origin, a worse selector (null
result) and a wrong protocol checksum.

## Result (run 2026-11-16T03:2xZ, evaluator commit 9336f48)

Run decision: evaluated on 2026-11-16 without waiting for the 2026-11-16 day
backfill. Outcomes for 2026-11-16 00:00-02:00 UTC (75 AQ rows) were therefore
missing and, per the rule above, 150 keys of the last three origins were
excluded (h1 17,950 / h2 17,925 / h3 17,900 valid keys). Weather rows are all
missing in v4 and are not used.

Output: `experiments/safe-selector-v1-future-evaluation/evaluation.json`
(SHA256 `f199e546...a0b8`). **supported = false (null result).**

| Gate | Result |
|---|---|
| h2_h3_pooled_better_than_persistence | fail |
| h2_h3_mae_bootstrap_ci_below_zero | fail |
| h2_h3_weekly_and_grid_majority | fail (0/4 weeks, 0/25 grids) |
| high_origin_pm25_safety | fail (hybrid = persistence, but worse than raw dynamic) |
| raw_dynamic_benefit_retention | fail |
| h1_byte_equal_persistence | pass |
| artifact_integrity_and_no_leakage | pass (720/720 origins, 0 replay mismatches) |

Pooled MAE (persistence / raw dynamic / hybrid): h2 4.152 / 4.916 / 5.018,
h3 4.589 / 5.576 / 5.743. Hybrid minus persistence MAE 95% CI: h2
[0.770, 0.964], h3 [1.031, 1.281].

Per the failure policy, the selector is not retuned on this window; any
revision requires a new preregistration and a later untouched window.
## Follow-up: safe-selector v2 temporal hold-out (registered 2026-11-16)

Exploratory, post-hoc analysis of the scored v1 window
(`research/ml/explore_selector_v2.py`) found the v1 guardrail inverted: raw
dynamic beats persistence only when origin PM2.5 >= 35. It also measured the
live-vs-history input offset (MAE 3.46 µg/m³ at the origin). These findings
chose a single candidate, v2: h1 persistence; h2/h3 dynamic when origin PM2.5
>= 35, otherwise persistence. The threshold 35 is kept from v1, not tuned.

v2 is NOT claimed on the v1 window. It is tested once on an untouched
temporal hold-out (Oct-Dec 2023, 2024, 2025; history AQ + Open-Meteo archive)
under `research/ml/protocols/safe-selector-v2-holdout.json`, whose SHA256 is
pinned in `research/ml/evaluate_selector_v2_holdout.py`. At registration the
database held no observation inside those periods. The offline inference path
reproduces the frozen M5.3 test predictions (max abs diff < 1e-3,
`test_evaluate_selector_v2_holdout.py`).

This is a retrospective external validation, not a prospective one, and is
reported as such alongside the v1 null result.

Procedure: backfill AQ and Open-Meteo weather for each period with a 1-day
lead-in, build `green-aqi-v5-holdout-{2023,2024,2025}` with
`dataset-builder` over `[start - 24h, end + 3h)`, then run
`evaluate_selector_v2_holdout.py --output-dir /experiments/safe-selector-v2-holdout-evaluation` once.

### Result (evaluated 2026-11-16, one run)

`experiments/safe-selector-v2-holdout-evaluation/evaluation.json`, SHA256
`82f49795a1fdc4a94a8a9cb96b222774351291da4e2d276d7c82d87698248c26`.
**All seven gates pass; `supported = true`** (retrospective temporal hold-out,
not prospective).

Coverage: 6,624 origins expected, 48 skipped for missing input (all in 2023);
AQ missing rate 2.1% / 0% / 0.09% (2023/2024/2025), weather 0%.
493,125 scored rows.

| h | persistence MAE | dynamic MAE | v2 MAE | v1 replay MAE | v2-pers 95% CI | months | grids |
|---|---|---|---|---|---|---|---|
| 2 | 17.07 | 16.46 | 16.54 | 17.00 | [-0.577, -0.494] | 9/9 | 25/25 |
| 3 | 24.02 | 22.94 | 23.09 | 23.87 | [-0.992, -0.861] | 9/9 | 25/25 |

High-PM slice (origin >= 35, n = 75,991): v2 = dynamic, MAE 29.55 vs
persistence 30.70 (h2) and 40.21 vs 42.21 (h3). Retention vs raw dynamic:
+0.49% (h2), +0.64% (h3).

Honest reading: on history inputs raw dynamic also beats persistence below
35 µg/m³ (h2 5.20 vs 5.35, h3 8.09 vs 8.37), so the "inverted" pattern seen
on the v1 window does not replicate; it is consistent with the live-vs-history
input offset hurting dynamic in live operation rather than with dynamic being
worse at low PM2.5. v2 is supported as a safe deployment rule (never worse than
persistence, keeps >99% of the dynamic gain); it is not shown to beat raw dynamic.

> **Correction (2026-11-17).** The parenthesis above overstates the result.
> "Never worse than persistence" should read: not worse than persistence pooled,
> in any of the 9 months, in any of the 25 grids, or on the high-PM slice (the
> aggregates that were tested; single forecasts can be worse). ">99% of the
> dynamic gain" confuses the retention gate with the share of the gain: the gate
> bounds v2's MAE within 1% of raw dynamic's MAE (+0.49% h2, +0.64% h3), which
> retains about 87% (h2: 0.53 of 0.61) and 86% (h3: 0.93 of 1.08) of dynamic's
> MAE improvement over persistence. "7/7 gates" should read "all six applicable
> gates": on retrospective data the selector-replay count is fixed at 0 and the
> input-after-origin check cannot fail (inputs are built only from slots at or
> before the origin), so only the checksum part of the integrity gate is a test.
> The numbers in the table are unchanged.

## safe-selector v2 prospective confirmation (registered 2026-11-16)

Protocol `research/ml/protocols/safe-selector-v2-prospective.json`
(SHA256 `d3294eaa124cb90702bd92cf1792aea826d43468c70a322efac0d21ce084cb9b`),
committed before the window opens. Live runner switched to v2 in 5e1ec33;
origins 2026-11-17T00:00Z to 2026-12-01T00:00Z, artifacts in `origins-v2/`,
evaluation opens 2026-12-01T03:00Z.

Source diagnosis (measured before registration): the OWM *current* value read
at T is the *history* value of the nearest whole hour as first published (it
switches about 30 min before the hour). History values are then revised
(re-fetched hours to days later, MAE 1-5 µg/m³, often <50% unchanged). The v1
offset is this revision and cannot be removed on the input side in real time.
The primary outcome is therefore the first-release value (same series and same
45-minute rule as the inputs); revised history is reported as a secondary,
non-gating outcome. The evaluator is written and committed before evaluation opens.

### Lock addendum (2026-11-17, before the evaluation opens)

The protocol fixes gates, window and outcome definition, but not the code that
computes them. `research/ml/protocols/safe-selector-v2-prospective-lock.json`
(SHA256 `66e32e0e577defc09d82810d0c710b0df874192cab46916444c196f3298fa25b`)
pins the SHA256 of the protocol (`43181a51…`, the 28-day amendment; the
`d3294eaa…` above is the superseded 14-day version), the evaluator, the shared
gate/metric/bootstrap helpers, the selector, `freeze_first_release.py` and
`research/sql/aq_first_release_hourly.sql`. It changes no gate, threshold,
window, block, metric, outcome definition, selector rule or model.

- `freeze_first_release.py` and `evaluate_selector_v2_prospective.py` refuse to
  run unless the protocol and every locked file match (`protocol_lock.py`).
- The outcome snapshot is computed by running the SELECT of the pinned SQL file
  directly, not whatever the database view contains; the SQL and lock checksums
  are written into the snapshot metadata and the evaluator requires them.
  Checked on 2026-11-17 on pre-window targets (2026-11-10 to 2026-11-16): the
  pinned SELECT and the live view return identical rows (3,600, same md5).
- Two **non-gating** reports are added to `evaluation.json` and are published
  whatever they show:
  - `secondary_block_bootstrap_non_gating`: circular moving block bootstrap CI of
    the same per-target-timestamp MAE delta as the CI gate, blocks of 24 h
    (primary sensitivity), 12 h and 48 h, 10,000 draws, seed 1042+h. The iid CI
    gate assumes independent hours; consecutive hours are autocorrelated.
  - `input_series_audit_non_gating`: number of live PM2.5 inputs taken from
    whole-hour rows (written only by the history backfill, i.e. revised values).
    Expected 0. On 2026-11-17 the newest whole-hour AQ row in the database was
    on 2026-11-15, before the first input slot (2026-11-16T01:00Z).
- Operational freeze: no OpenWeather air-quality backfill may write inside
  `[2026-11-16T00:00Z, 2026-12-15T00:00Z)` before 2026-12-15T00:00Z
  (`assertOutsideAqBackfillFreeze` in `backfill-air-quality.ts`, effective from
  the next collector image build; until then, by procedure). The secondary
  revised-history outcome is backfilled only after step 1 below.

Procedure (once, after `2026-12-15T03:00:00Z`; mount the whole checkout read-only
so the lock can be verified):

```bash
cd /opt/green-aqi/src/UMT.FreeFireFlies
R=$PWD; COMMIT="$(git rev-parse HEAD)"
C="docker compose --env-file deploy/.env -f deploy/compose.research.yml"

# 1. Freeze the primary first-release outcome (needs the database, writes datasets/).
$C run --rm --no-deps --entrypoint python -v "$R:/repo:ro" -v "$R/datasets:/datasets" \
  -w /repo/research/ml prospective-forecast freeze_first_release.py \
  --protocol /repo/research/ml/protocols/safe-selector-v2-prospective.json \
  --grid-path /repo/config/research-grid.json --repo-root /repo \
  --output-dir /datasets/green-aqi-v6-first-release --git-commit "$COMMIT"

# 2. (secondary, non-gating) backfill revised history for 2026-11-17..2026-12-16 and
#    build green-aqi-v6-future with dataset-builder, as for v1.

# 3. Evaluate once (no network).
docker run --rm --network none --entrypoint python -v "$R:/repo:ro" \
  -v "$R/experiments:/experiments" -v "$R/datasets:/datasets:ro" \
  -v green-aqi-research_prospective_forecasts:/forecasts:ro \
  -w /repo/research/ml green-aqi-research-prospective-forecast:latest \
  evaluate_selector_v2_prospective.py --repo-root /repo \
  --protocol /repo/research/ml/protocols/safe-selector-v2-prospective.json \
  --primary-dataset-dir /datasets/green-aqi-v6-first-release \
  --secondary-dataset-dir /datasets/green-aqi-v6-future \
  --output-dir /experiments/safe-selector-v2-prospective-evaluation --git-commit "$COMMIT"
```

Tests (`test_protocol_lock` also fails if any locked file is edited):

```bash
docker run --rm --network none --entrypoint python -v "$PWD:/repo:ro" -w /repo/research/ml \
  green-aqi-research-prospective-forecast:latest -m unittest \
  test_protocol_lock test_evaluate_selector_v2_prospective
```


Public timestamp (OpenTimestamps, 2026-11-17T06:38Z, four public calendars):
`research/ml/protocols/safe-selector-v2-prospective-lock-2026-11-17.txt` lists the
lock commit (`0f8c148`), the lock SHA256 and every pinned file hash; it and the
lock file itself are stamped (`*.ots` next to them). Only SHA256 digests were sent.
After the Bitcoin confirmation (a few hours), embed it and commit the upgraded proofs:

```bash
cd research/ml/protocols
ots upgrade safe-selector-v2-prospective-lock-2026-11-17.txt.ots safe-selector-v2-prospective-lock.json.ots
ots verify safe-selector-v2-prospective-lock.json.ots   # or https://opentimestamps.org
```

### Monitoring during the window (counts only)

`research/ml/v2_completeness_report.py` runs daily at 01:30 UTC
(`green-aqi-v2-completeness.timer`, until 2026-12-15) and never reads a PM2.5
value: due/ok/degraded/missing origins, live inputs from whole-hour rows, first-
release outcome coverage per day (grid code and hour only, from the pinned SQL),
whole-hour AQ rows inside the backfill freeze, collector freshness and revision-
snapshot file health. It emails on any problem and sends an OK summary on
Mondays (`deploy/scripts/v2-completeness-report.sh`, reports in
`/opt/green-aqi/research-data/v2-completeness/`).

### OWM revision study (plan registered 2026-11-17)

`research/ml/protocols/owm-revision-study-plan.json` pre-specifies a descriptive
analysis of the hourly history snapshots (revision size by age, settling time,
PM level, timing, effect on measured MAE). Because first-release and revised
values in the window are the v2 outcomes, nothing in the snapshots is read
before the v2 evaluation; earliest run 2026-12-22T12:00Z.

Amendment 1 (2026-11-17, before any value was read;
`owm-revision-study-plan-amendment-1.json`): the plan's v_168 is unobservable
(snapshots at minute 07 with a 168 h lookback contain H only up to ~167.1 h),
so v_final is the last snapshot containing (g, H) with age in [166, 168] h;
settling age, missing-data reasons, Q5 pairing and Q3 quintile edges are made
operational. The analysis `research/ml/analyze_owm_revisions.py` was written
and tested on synthetic data only and is pinned with the plan and amendment in
`owm-revision-study-implementation-lock.json` (timestamped). It refuses to run
before 2026-12-22T12:00Z, without a valid v2 `evaluation.json`, or with a
first-release snapshot other than the one that evaluation used. Run once:

```bash
R=$PWD
docker run --rm --network none --entrypoint python -v "$R:/repo:ro" \
  -v "$R/datasets:/datasets:ro" -v "$R/experiments:/experiments" \
  -v /opt/green-aqi/research-data/owm-revisions:/revisions:ro \
  -v green-aqi-research_prospective_forecasts:/forecasts:ro \
  -w /repo/research/ml green-aqi-research-prospective-forecast:latest \
  analyze_owm_revisions.py --first-release-dir /datasets/green-aqi-v6-first-release \
  --v2-evaluation-dir /experiments/safe-selector-v2-prospective-evaluation \
  --output-dir /experiments/owm-revision-study --git-commit "$(git rev-parse HEAD)"
```

### Practical significance (secondary, registered 2026-11-17)

`research/ml/protocols/practical-significance-plan.json` pre-specifies how the
v2 result is translated into what people would be told, on the v2 primary
valid keys: category accuracy (exact and within one) under VN_AQI
(Quyet dinh 1459/QD-TCMT, Bang 2) and the US EPA 2024 PM2.5 breakpoints, and
alert skill (POD, FAR, CSI) for EPA >= USG / >= Unhealthy and VN_AQI >= Kem /
>= Xau, with v2 - persistence and dynamic - persistence differences and 24 h
block-bootstrap CIs. Hourly values are categorised directly (both indices
officially use NowCast or 24 h means); this is a stated simplification. Non-
gating; reported whatever it shows. `analyze_practical_significance.py` was
tested on synthetic data only and is pinned in
`practical-significance-implementation-lock.json` (timestamped). It refuses to
run before 2026-12-15T03:00Z or without the v2 `evaluation.json`. Run once,
after the evaluation:

```bash
R=$PWD
docker run --rm --network none --entrypoint python -v "$R:/repo:ro" \
  -v "$R/datasets:/datasets:ro" -v "$R/experiments:/experiments" \
  -v green-aqi-research_prospective_forecasts:/forecasts:ro \
  -w /repo/research/ml green-aqi-research-prospective-forecast:latest \
  analyze_practical_significance.py --first-release-dir /datasets/green-aqi-v6-first-release \
  --v2-evaluation-dir /experiments/safe-selector-v2-prospective-evaluation \
  --output-dir /experiments/v2-practical-significance --git-commit "$(git rev-parse HEAD)"
```

