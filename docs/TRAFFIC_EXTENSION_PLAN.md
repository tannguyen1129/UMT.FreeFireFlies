# Traffic-aware extension within the main Green-AQI paper

## Decision

Traffic is a secondary confirmatory contribution to the main Green-AQI paper,
not a separate paper and not a retrospective modification of M5.3. The existing
M5.3 protocol remains the primary model evaluation. Traffic results will be
reported as an additional ablation using a separately versioned dataset.

## Why the scope is intentionally narrow

No single map provider supplies road structure, live flow, vehicle composition,
emission class, non-exhaust emissions, and research-friendly historical rights.
The first implementation therefore has two mandatory layers:

- static OpenStreetMap road context;
- observed speed/free-flow/congestion from one provider that passes the source
  gate.

Vehicle composition is optional and cannot be synthesized from congestion. If
authorized measured counts are unavailable, the paper must report that group as
not observed rather than substituting unsupported estimates.

## Paper contribution

The extension tests whether adding transport information improves PM2.5
forecasting beyond air quality, weather, temporal features and the existing
wind-aware graph. Its strongest proposed feature is wind-aligned upstream
traffic, which weights congestion or an emission proxy by distance and the
direction of pollutant transport toward each AQ grid point.

The paper should distinguish three claims:

1. association: traffic features improve out-of-sample prediction;
2. attribution: feature analysis associates errors or changes with traffic;
3. causality: not claimed without a causal design or intervention.

## Delivery gates

| Gate | Requirement |
|---|---|
| T1 road context | 25/25 grids, deterministic feature builder, provenance |
| T2 dynamic preflight | 25/25 grids, at least 80% hourly completeness |
| T3 legal/cost | retention and model-training rights confirmed; cost approved |
| T4 dataset | immutable `green-aqi-v3-traffic-v1`, metadata and checksum |
| T5 evaluation | rolling-origin ablation on common prediction keys |

The result is accepted as a positive paper contribution only if improvement is
consistent across folds and not explained by a few road-adjacent grids. A null
or negative result remains reportable and prevents unsupported claims about
traffic effects.

## T1 execution result — 16 September 2026

The first live OpenStreetMap preflight produced a feature record for all 25 grid
points. Roads were present inside 1 km for 24/25 grids and a major road was
present for 19/25. Explicit `lanes` tags covered a median of only 11.68% of road
length inside 1 km, with a minimum of 0%.

Consequently, road length, road class, density, orientation, intersection and
distance features remain eligible. Lane-derived values are diagnostic only and
must not be a primary paper feature unless coverage improves or an authorized
supplementary source is introduced. The generated audit remains under the
ignored `experiments/traffic-preflight/` directory and is not published.

T1 is accepted for schema and coverage. T2 remains pending selection of a
dynamic provider and confirmation that its agreement permits historical
retention and model training.

## T2 initial TomTom probe — 16 September 2026

TomTom authentication succeeded and the first live cycle returned complete
speed, free-flow, travel-time, confidence and OpenLR fields for 22/25 grid
points. `HCMC-G001`, `HCMC-G002` and `HCMC-G003` returned HTTP 400 with the
provider reason `Point too far from nearest existing segment`.

Those three points are explicitly excluded from the dynamic collector rather
than silently snapped to a distant road. The paper must describe the dynamic
traffic subset as 22 provider-supported grids; AQ, weather and static road
context remain defined on all 25 grids. Any future snapping requires a separate
distance threshold and sensitivity analysis.

The seven-day T2 preflight uses a 30-minute cadence: 22 grids × 48 cycles × 7
days = 7,392 expected requests. This remains below the current 20,000 monthly
free allowance with operational headroom. Sustained collection will switch to
hourly cadence unless a paid quota is approved.

## Seven-day matched pilot result — 16 October 2026

Collection completed with 7,392 observations and 3,674 fully matched hourly
origins across the 22 supported grids. The A0-versus-dynamic-flow XGBoost pilot
found no positive predictive evidence at 1h, 2h or 3h. The 1h MAE improvement
was only 0.0015 and its paired hourly-block bootstrap confidence interval
included zero; 2h predictions were unchanged and 3h point metrics were worse.

This is recorded as a null pilot rather than a negative causal claim. No further
feature selection or tuning may use this seven-day test window. See
`TRAFFIC_MATCHED_ABLATION.md` for the locked design, metrics and limitations.
