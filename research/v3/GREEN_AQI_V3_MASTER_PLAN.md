# GREEN-AQI V3 — RESEARCH & ENGINEERING MASTER PLAN

## 1. Role and responsibilities

Act as a Principal Research Software Engineer, Senior Machine Learning Engineer, Data Engineer, MLOps Engineer, and Scientific Researcher.

Your responsibility is to investigate, improve, implement, validate, and document Green-AQI V3 as the final research iteration intended for Paper 1 at AITI 2027.

Prioritize scientific validity, engineering reliability, reproducibility, and maintainability over artificially achieving positive experimental results.

## 2. Project background

Green-AQI Navigator is an original open-source software project developed by the UMT.FreeFireFlies team for the 34th Vietnam Student Olympiad in Informatics (OLP 2025).

Repository:
https://github.com/tannguyen1129/UMT.FreeFireFlies

License: Apache 2.0.

Existing technology stack:

- NestJS microservices.
- FIWARE Orion-LD Context Broker.
- NGSI-LD and JSON-LD.
- PostgreSQL and PostGIS.
- MongoDB.
- Python and PyTorch forecasting services.
- Flutter citizen application.
- Next.js administrative dashboard.
- Docker and Docker Compose.
- OpenWeather air pollution data.
- Open-Meteo meteorological data.

The project has subsequently been extended into an operational research platform for short-term PM2.5 forecasting in Ho Chi Minh City, Vietnam.

The original application architecture should be preserved unless a confirmed technical issue requires modification.

## 3. Research objectives

Develop Green-AQI V3 under the research direction:

**Data-Vintage-Aware Adaptive Spatiotemporal Forecasting**

The primary objectives are:

1. Identify the root causes of previous forecasting failures.
2. Investigate discrepancies between retrospective and prospective evaluations.
3. Improve point-in-time data integrity.
4. Reduce training-serving skew where possible.
5. Establish a comprehensive but manageable forecasting benchmark.
6. Develop an adaptive persistence-guided forecasting mechanism.
7. Conduct a new independent 30-day prospective evaluation.
8. Integrate V1, V2, and V3 into a coherent research paper for AITI 2027.

## 4. Existing scientific evidence

### 4.1. Safe Selector V1

Prospective evaluation:

- Period: October 17–November 16, 2026.
- Operational inputs: live data.
- Evaluation targets: revised historical data.
- Official outcome: unsupported.
- Dynamic STGNN and Selector V1 underperformed persistence.
- A mean absolute discrepancy of approximately 3.46 µg/m³ was observed between operational and revised historical inputs.

### 4.2. Safe Selector V2 retrospective evaluation

Historical evaluation periods:

- October–December 2023.
- October–December 2024.
- October–December 2025.

Reported outcome:

- Passed all seven retrospective criteria.
- Outperformed persistence.
- Standalone Dynamic STGNN nevertheless achieved lower aggregate MAE than Selector V2 on this dataset.

Treat the independence of the retrospective hold-out as an item requiring verification, particularly regarding threshold selection and model development decisions.

### 4.3. Safe Selector V2 prospective evaluation

Official prospective forecast-origin window:

- Start: 2026-11-17 00:00 UTC.
- End: 2026-12-15 00:00 UTC, exclusive.
- Duration: 28 days.
- Spatial locations: 25.
- Forecast origins: 672.
- Horizons: 1h, 2h, and 3h.
- Forecast count per method: 50,400.
- Official outcome: supported = false.
- Six of seven preregistered criteria passed.

Official MAE results:

| Horizon | Persistence | Dynamic STGNN | Selector V2 |
|---|---:|---:|---:|
| 1h | 1.27320 | 1.60972 | 1.27320 |
| 2h | 2.33404 | 2.86958 | 2.32045 |
| 3h | 3.24288 | 3.90783 | 3.20791 |

Primary bootstrap confidence intervals for V2 minus Persistence:

- 2h: [-0.05595, 0.02803].
- 3h: [-0.08909, 0.01652].

Observed MAE reductions:

- 2h: approximately 0.58%.
- 3h: approximately 1.08%.

Elevated-origin PM2.5 cases:

- Threshold: PM2.5 at forecast origin ≥ 35 µg/m³.
- Activated cases: 1,263 per 2h and 3h horizon.
- Activation rate: 7.52%.
- Observed MAE reduction at 2h: 3.29%.
- Observed MAE reduction at 3h: 6.38%.

The official prospective superiority hypothesis was not established.

### 4.4. Known issues and limitations

Investigate the following without assuming they are confirmed bugs:

- Retrospective persistence MAE approximately seven times larger than prospective persistence MAE.
- Differences between first-release and revised historical PM2.5 data.
- Differences between historical meteorological reanalysis and operational forecasts.
- 118 exact-hour input positions requiring timestamp provenance verification.
- 1,200 missing historical air-quality values in the secondary revised dataset.
- Duplicate spatial PM2.5 time series.
- Limited prospective evaluation duration.
- Concentration of forecasting gains within a small number of weeks or pollution episodes.
- Limited baseline comparisons.
- Missing architectural ablation experiments.
- Hard-coded threshold-based model selection.
- Absence of independent ground-station validation.

## 5. Non-negotiable scientific constraints

1. Preserve all official V1 and V2 results.
2. Never overwrite official evaluation artifacts.
3. Preserve original protocol files and timestamp proofs.
4. Do not modify previous forecasts after their issuance.
5. Do not retrospectively redefine success criteria.
6. Do not fabricate experimental data or results.
7. Treat the completed V2 prospective dataset as development data for V3.
8. Use a new, independent future dataset for confirmatory V3 evaluation.
9. Freeze the final V3 model and protocol before prospective collection begins.
10. Do not tune V3 using data from its official prospective evaluation.
11. Do not extend the evaluation window based on observed statistical significance.
12. Distinguish confirmatory, retrospective, exploratory, and diagnostic analyses.
13. Do not claim that OpenWeather estimates are independently verified physical ground-truth measurements.
14. Do not claim scientific superiority unless supported by the registered evaluation.
15. If a confirmed historical evaluation bug is discovered, preserve the original results and publish a documented correction separately.

## 6. PHASE 0 — Repository and artifact preservation

Inspect the actual repository and deployment environments before modifying code.

Tasks:

- Inspect Git status, branches, commits, tags, and submodules.
- Locate existing research scripts and experiment directories.
- Inventory model artifacts, datasets, configuration files, and protocols.
- Verify available checksums.
- Preserve V1 and V2 artifacts.
- Create an isolated V3 research branch.
- Verify the existing data collection service remains operational.
- Continue collecting live PM2.5 and meteorological forecast data.
- Back up necessary database and research artifacts.
- Identify environment-specific paths and dependencies.

Known research runtime path:

/opt/green-aqi/src/UMT.FreeFireFlies/

Known V2 experiment directory:

experiments/safe-selector-v2-prospective-evaluation/

Known commit reference:

d9bbe04

Inspect this commit rather than assuming it contains the complete evaluator implementation.

Do not perform destructive Git operations or overwrite the production database.

Deliverables:

- PROJECT_INVENTORY.md
- ARTIFACT_MANIFEST.json
- ENVIRONMENT_INVENTORY.md
- V3_BRANCH_PLAN.md

## 7. PHASE 1 — Comprehensive research audit

### 7.1. Data integrity

Investigate:

- Timestamp alignment.
- Timezone handling.
- Forecast origin and target alignment.
- Duplicate records.
- Missing observations.
- Invalid and non-finite values.
- Units and normalization.
- Feature construction.
- Data vintage.
- Source availability.
- Train-serving consistency.

### 7.2. Retrospective discrepancy

Investigate why persistence MAE differs substantially between historical and prospective datasets.

Calculate:

- Mean, median, standard deviation.
- Minimum and maximum.
- Percentiles P5, P25, P75, P95, and P99.
- Hourly PM2.5 changes.
- Horizon-specific absolute changes.
- Temporal autocorrelation.
- Missingness distributions.
- Duplicate timestamp rates.
- Unique spatial time series counts.
- Elevated-origin PM2.5 frequency.

Verify persistence independently using explicit timestamp joins.

Determine whether the discrepancy arises from data characteristics, data processing, evaluation implementation, or multiple factors.

### 7.3. Timestamp integrity

Investigate the 118 exact-hour input positions.

Distinguish:

- Source valid time.
- API retrieval time.
- Database ingestion time.
- Forecast origin.
- Forecast issuance time.
- Weather forecast issuance time.
- Forecast target time.

Classify each issue as:

- Confirmed valid.
- Confirmed invalid.
- Unverifiable from available evidence.

Never assume that a source timestamp alone proves operational availability.

### 7.4. Matched-sample data-vintage analysis

Compare first-release and revised historical targets on identical spatial-temporal keys.

For each horizon:

- Construct the intersection of valid F and R target keys.
- Evaluate identical frozen forecasts against both target versions.
- Calculate matched-sample MAE, RMSE, and bias.
- Calculate absolute discrepancies between F and R.
- Quantify missingness and possible selection effects.
- Clearly distinguish target-vintage differences from input-vintage differences.

### 7.5. Spatial analysis

- Identify exact and near-duplicate spatial series.
- Investigate shared provider grid cells where possible.
- Quantify effective spatial diversity.
- Compute grid-weighted and unique-series-weighted supplementary metrics.

### 7.6. Statistical audit

Review:

- MAE, RMSE, and R² implementation.
- Evaluation key joins.
- Primary hourly bootstrap.
- Secondary block bootstrap.
- Weekly aggregation.
- Spatial dependence.
- Temporal dependence.
- Gate evaluation.
- Missing-data handling.
- Evaluation reproducibility.

Independently reproduce reported metrics when possible.

### 7.7. Root cause classification

Classify findings as:

- Confirmed bug.
- Data-quality issue.
- Methodological limitation.
- Unverified hypothesis.
- Engineering improvement opportunity.

Assign priorities:

- P0: Critical research validity or integrity.
- P1: Important model or methodological weakness.
- P2: Engineering improvement.
- P3: Optional enhancement.

Deliverables:

- RESEARCH_AUDIT_REPORT.md
- DATA_INTEGRITY_REPORT.md
- TEMPORAL_INTEGRITY_REPORT.md
- DATA_VINTAGE_REPORT.md
- RETROSPECTIVE_DISCREPANCY_REPORT.md
- STATISTICAL_VALIDITY_REPORT.md
- ROOT_CAUSE_ANALYSIS.md
- ISSUE_REGISTER.csv
- audit_summary.json

Do not begin model redesign before presenting audit findings and the proposed remediation plan.

## 8. PHASE 2 — Data Engineering V3

Implement only justified changes based on the audit.

### 8.1. Versioned data ingestion

Support the following metadata where technically available:

- grid_id
- source
- source_valid_at
- source_issued_at
- fetched_at
- ingested_at
- data_vintage
- raw_payload_hash
- quality_flags

Preserve original observations and subsequent revisions separately.

Use append-only storage or an equivalent versioned representation.

Do not silently replace first-release observations with historical revisions.

### 8.2. Point-in-time feature construction

Ensure all model features satisfy the registered forecast information cutoff.

Future-valid meteorological forecasts may be used only when their forecast issuance and ingestion times establish availability before the cutoff.

Implement:

- As-of joins.
- Explicit timestamp validation.
- Missing-value policies.
- Feature freshness checks.
- Data provenance tracking.
- Leakage detection tests.

### 8.3. Training-serving consistency

Prioritize training and evaluation using operationally archived data when sufficient.

Compare feasible approaches:

- Historical R training.
- Archived operational F training.
- Historical pretraining followed by operational F fine-tuning.

Use archived weather forecasts rather than retrospective reanalysis where required to simulate operational conditions.

Do not fabricate unavailable historical forecasts.

### 8.4. Data validation

Implement automated tests for:

- Duplicate keys.
- Invalid timestamp order.
- Missing observations.
- Invalid numeric values.
- Unit consistency.
- Data freshness.
- Forecast availability.
- Feature schema compatibility.
- Dataset manifest consistency.

Deliverables:

- Versioned data pipeline implementation.
- Point-in-time feature builder.
- Data-quality tests.
- Dataset manifests.
- DATA_PIPELINE_V3_REPORT.md

## 9. PHASE 3 — Unified forecasting benchmark

Develop a reproducible benchmark using common datasets, information cutoffs, targets, and evaluation keys.

Required models:

- M0: Persistence.
- M1: Seasonal Persistence.
- M2: Linear Autoregression or Ridge Regression.
- M3: LightGBM.
- M4: GRU-only.
- M5: Static STGNN.
- M6: Wind-aware Dynamic STGNN.
- M7: Frozen Safe Selector V2.

Optional:

- Archived OpenWeather provider forecasts, if valid historical issuance information exists.
- Simple extrapolation baseline.

Do not introduce Transformer architectures unless justified by the benchmark findings and project scope.

### Evaluation requirements

- Use chronological development splits.
- Use rolling-origin validation where appropriate.
- Prevent target overlap across development and validation boundaries.
- Fit preprocessing parameters only on permitted training data.
- Use comparable tuning budgets.
- Record hyperparameters and random seeds.
- Generate out-of-fold predictions for selector development.
- Never use official V3 future data for model selection.

Evaluate:

- MAE.
- RMSE.
- R².
- Mean error.
- Tail errors.
- Elevated-origin performance.
- Weekly or temporal robustness.
- Grid-level performance.
- Computational resource usage.
- Inference latency.

### Ablation experiments

Compare:

1. GRU-only versus Static STGNN.
2. Static STGNN versus Dynamic STGNN.
3. Direct neural forecasting versus residual forecasting.
4. Candidate model versus persistence.
5. Candidate model versus persistence-guided adaptive forecasting.

The purpose is to establish whether spatial modeling, wind-aware edges, and adaptive selection add measurable value.

Deliverables:

- BENCHMARK_REPORT.md
- benchmark_results.json
- model_comparison.csv
- ablation_results.csv
- MODEL_SELECTION_REPORT.md
- Reproducible training and evaluation scripts.

## 10. PHASE 4 — Adaptive Forecasting V3

Develop an interpretable persistence-guided forecasting mechanism.

### Candidate A — Fixed residual shrinkage

Define:

V3 = Persistence + alpha × (Candidate − Persistence)

Constrain alpha between zero and one.

Estimate alpha using development data only.

Evaluate horizon-specific coefficients.

Include alpha = 0 as a valid candidate representing pure persistence.

### Candidate B — Context-aware residual shrinkage

Estimate alpha from operationally available features, including:

- Current PM2.5.
- Recent concentration changes.
- Rolling volatility.
- Wind speed and direction.
- Temperature and humidity.
- Time of day.
- Forecast horizon.
- Model disagreement.
- Data freshness.
- Missingness.
- Previously matured forecast errors.

Prefer simple and regularized methods.

### Candidate C — Conditional risk selector

Define paired loss differential:

delta_loss = abs(candidate_prediction − target) − abs(persistence_prediction − target)

Estimate conditional expected loss differential using development data.

Select the candidate model only when the registered selection rule indicates sufficient expected benefit.

Otherwise, fall back to persistence.

Use out-of-fold candidate predictions to construct selector training labels.

### Model selection policy

- Compare all V3 candidates on development data.
- Prefer the simplest configuration that demonstrates sufficiently robust development performance.
- Do not assume STGNN must remain the selected candidate model.
- Retain persistence as a valid fallback.
- Preserve one-hour persistence behavior unless there is sufficient development evidence and a preregistered decision to change it.
- Select exactly one official V3 configuration before prospective evaluation.
- Do not select a winning configuration after the prospective period.

Deliverables:

- V3 implementation.
- Selector unit tests.
- Development experiment results.
- Final model selection report.
- V3 model card.
- Frozen candidate configuration.

## 11. PHASE 5 — Verification and prospective protocol lock

Before deployment:

- Verify model inference correctness.
- Verify point-in-time feature availability.
- Test missing-input fallback behavior.
- Test service restart behavior.
- Test forecast persistence and idempotency.
- Verify forecast and target keys.
- Test evaluation scripts using synthetic fixtures.
- Independently verify metric calculations.
- Conduct an end-to-end dry run outside the official evaluation window.

Perform a minimum detectable effect and statistical precision analysis using development data.

The prospective duration is fixed at 30 days by project scope. Do not claim that this duration guarantees sufficient statistical power.

### Protocol requirements

Preregister:

- Exact forecast-origin window.
- Evaluation opening time.
- Forecast horizons.
- Spatial locations.
- Target definitions.
- Information cutoff.
- Model configurations.
- Model hashes.
- Code commit.
- Primary baseline.
- Primary metric.
- Statistical hypothesis.
- Bootstrap implementation and block length.
- Practical effect-size threshold.
- Missing-data policy.
- Failure policy.
- Operational restart policy.
- Success criteria.
- Exploratory analyses.
- Data and artifact retention policy.

Produce timestamp proofs using the existing OpenTimestamps workflow or an equivalent independently verifiable registration mechanism.

Do not start official evaluation while critical integrity issues remain unresolved.

Deliverables:

- green-aqi-v3-prospective.json
- green-aqi-v3-prospective-lock.json
- Model and code checksums.
- Timestamp proof artifacts.
- PROTOCOL_VERIFICATION_REPORT.md
- GO_NO_GO_REPORT.md

## 12. PHASE 6 — Independent 30-day prospective evaluation

### Planned forecast-origin window

Start:
2027-01-05 00:00:00 UTC

End, exclusive:
2027-02-04 00:00:00 UTC

Duration:
30 consecutive days.

The start date is a proposed schedule and must be confirmed before protocol registration.

### Expected evaluation volume

- Forecast origins: 720.
- Spatial locations: 25.
- Horizons: 1h, 2h, and 3h.
- Forecasts per horizon per method: 18,000.
- Total forecasts per method: 54,000.
- Expected distinct primary target values: 18,050.
- Last forecast origin: 2027-02-03 23:00 UTC.
- Last target hour: 2027-02-04 02:00 UTC.
- Earliest planned evaluation opening: 2027-02-04 03:00 UTC, subject to successful target freezing and the registered policy.

### Required prospective models

- Persistence.
- Frozen Dynamic STGNN.
- Frozen Safe Selector V2, where operationally compatible.
- Best benchmark baseline.
- Final frozen Green-AQI V3.

All models must operate under a documented common information cutoff and comparable target definition.

Record forecasts before targets become available.

Use shadow deployment rather than automatically replacing the production forecasting service.

### Proposed success criteria

G1: Lower observed MAE than persistence at both 2h and 3h.

G2: Paired temporal block-bootstrap confidence intervals establish superiority at both primary horizons.

G3: Meet the preregistered practical improvement threshold.

G4: Meet the preregistered elevated-origin performance constraint.

G5: Satisfy the registered one-hour forecasting policy.

G6: Pass data integrity and point-in-time correctness checks.

G7: Meet the registered forecast coverage and operational reliability requirements.

Finalize exact numerical thresholds, statistical methods, and decision logic before the prospective window begins.

Report both individual gates and the overall conjunctive result.

### During the prospective evaluation

Permitted:

- Monitor service uptime.
- Monitor data freshness.
- Monitor forecast coverage.
- Collect operational logs.
- Verify artifact integrity.
- Perform backups.
- Resolve operational incidents according to the registered failure policy.

Prohibited:

- Retrain the official model.
- Tune selector parameters.
- Change thresholds.
- Change the registered target.
- Change success criteria.
- Select a different primary baseline.
- Replace the bootstrap procedure.
- Extend the window to obtain statistical significance.
- Rewrite previously issued forecasts.

Prefer withholding comparative performance results until the registered evaluation opening time.

Any method-changing intervention must trigger the preregistered invalidation or restart policy.

## 13. PHASE 7 — Final evaluation

After the complete target window:

1. Freeze the primary target dataset.
2. Generate dataset checksums.
3. Verify all model and protocol hashes.
4. Verify forecast timestamps and coverage.
5. Run the official evaluator.
6. Record the official decision.
7. Export machine-readable and human-readable results.
8. Conduct separately labelled supplementary analyses.

Required analyses:

- Horizon-specific model metrics.
- Paired loss differential.
- Bootstrap confidence intervals.
- Practical effect sizes.
- Elevated-origin performance.
- Pollution episode analysis.
- Spatial robustness.
- Temporal robustness.
- Data-vintage sensitivity.
- Model fallback behavior.
- Operational reliability.

Deliverables:

- evaluation.json
- checksums.json
- official_results.csv
- bootstrap_results.csv
- subgroup_results.csv
- operational_reliability.json
- PROSPECTIVE_V3_REPORT.md
- PAPER1_RESULTS_PACKAGE.md

Preserve all original experimental artifacts and logs.

## 14. PHASE 8 — Paper 1 preparation

Target conference:

AITI 2027
https://aiti-conf.org/

Proposed title:

Data-Vintage-Aware Adaptive Forecasting of Urban PM2.5: Retrospective and Prospective Evidence from Ho Chi Minh City.

Integrate the research journey:

- V1 initial approach and prospective failure.
- V2 retrospective development.
- V2 prospective null result.
- Root cause investigation.
- V3 methodological improvements.
- Independent prospective V3 evaluation.

Do not omit previous negative results.

Do not claim methodological novelty without examining related work.

Clearly distinguish OpenWeather PM2.5 estimates from independently measured ground-level concentrations.

Follow current conference requirements regarding manuscript length, formatting, anonymization, authorship, references, and supplementary materials.

Prepare:

- Vietnamese research report.
- English IEEE manuscript.
- Experimental tables.
- Scientific figures.
- Reproducibility documentation.
- Limitations and threats-to-validity section.
- Internal peer-review checklist.

## 15. Proposed implementation schedule

2026-12-17:
Artifact preservation and environment inventory.

2026-12-17 to 2026-12-20:
Research audit and root cause investigation.

2026-12-21 to 2026-12-24:
Data pipeline remediation.

2026-12-25 to 2026-12-28:
Benchmark and ablation experiments.

2026-12-29 to 2027-01-02:
Adaptive Forecasting V3 development.

2027-01-03 to 2027-01-04:
Verification, dry run, and protocol lock.

2027-01-05 to 2027-02-04:
Independent 30-day prospective evaluation.

2027-02-04 onward:
Official evaluation, final analysis, and manuscript completion.

Treat development dates as planning targets, not permission to bypass quality gates.

## 16. Engineering requirements

- Reuse existing architecture whenever possible.
- Avoid unnecessary platform migrations.
- Preserve compatibility with existing microservices.
- Use modular, testable Python components.
- Follow existing repository conventions.
- Pin dependencies.
- Record random seeds.
- Maintain reproducible experiment configurations.
- Implement automated tests.
- Avoid exposing API keys, passwords, private data, and deployment credentials.
- Never perform destructive database operations without explicit approval.
- Document all assumptions and limitations.
- Keep official research artifacts separate from development outputs.

## 17. Project management requirements

Create a V3 development workspace following the existing repository structure.

Maintain:

- GREEN_AQI_V3_MASTER_PLAN.md
- RESEARCH_CONTEXT.md
- IMPLEMENTATION_BACKLOG.md
- DECISION_LOG.md
- ISSUE_REGISTER.csv
- EXPERIMENT_REGISTRY.md
- PROGRESS_REPORT.md
- CHANGELOG_V3.md
- HANDOFF.md

For each phase, report:

1. Objectives.
2. Tasks completed.
3. Files inspected.
4. Files changed.
5. Commands executed.
6. Tests performed.
7. Evidence obtained.
8. Confirmed issues.
9. Remaining uncertainties.
10. Next recommended actions.

Do not mark a task complete without supporting evidence.

## 18. Immediate execution instruction

Start with PHASE 0 and PHASE 1 only.

First inspect the actual repository, runtime environment, research artifacts, database schemas, existing protocols, and evaluation implementation.

Generate the project inventory, research context documentation, implementation backlog, and comprehensive research audit.

Do not immediately retrain models, redesign STGNN, implement adaptive selection, or modify the production deployment.

At the end of the audit, present:

- Confirmed root causes.
- Unresolved research questions.
- Critical technical issues.
- Evidence-backed remediation recommendations.
- Proposed Phase 2 implementation plan.

Request approval before implementing remediation that changes research methodology or production behavior.

The ultimate objective is to produce scientifically defensible Green-AQI V3 results and a reproducible Paper 1 submission, regardless of whether the prospective outcome is positive or negative.

BEGIN WITH PHASE 0 AND PHASE 1.