# M5.2 — Historical AQ source preflight

Audit date: 2026-09-16 UTC

This was a read-only API audit. It did not write observations or checkpoints to
PostgreSQL.

## Scope

- Grid: `hcmc-grid-v1`, all 25 points
- Interval: `[2026-07-18T00:00:00Z, 2026-08-17T00:00:00Z)`
- Expected coverage: 720 hourly timestamps per point
- Candidate 1: OpenWeather Air Pollution History
- Candidate 2: Open-Meteo Air Quality with the CAMS Global domain

## Results

| Source | API access | Complete grids | Hour coverage | Complete pollutant fields | Distinct PM2.5 series |
| --- | ---: | ---: | ---: | ---: | ---: |
| OpenWeather Air Pollution History | 25/25 | 25/25 | 100% | 8/8 | 6 |
| Open-Meteo CAMS Global | 25/25 | 25/25 | 100% | 7/7 | 5 |

OpenWeather supplied 720/720 values at every grid for PM2.5, PM10, CO, NO, NO2,
O3, SO2, and NH3. Its endpoint treats `end` as inclusive, so the audit filters
responses back to the project's standard half-open interval before calculating
coverage.

Open-Meteo supplied 720/720 values at every grid for PM2.5, PM10, CO, NO, NO2,
O3, and SO2. The 25 requested coordinates resolved to 16 model coordinates and
only five distinct PM2.5 series, consistent with the coarse CAMS Global domain.
It does not provide global NH3 for this interval.

## Decision

Use **OpenWeather Air Pollution History** for the accelerated M5.2 backfill.
It is fully accessible with the deployed key, covers every grid and required
pollutant, and preserves source consistency with the existing AQ observations.

Keep Open-Meteo CAMS Global as a documented fallback, not as an automatic merge.
Combining two modeled AQ products in one training series would introduce a source
shift and must be handled as a separately versioned dataset/ablation.

The machine-readable evidence is stored at
`experiments/m5.2-source-audit/preflight.json`. The reproducible audit command is
implemented in `research/audit/preflight-historical-sources.mjs`.

## Recommended execution

Backfill OpenWeather AQ for the audited interval, rerun the existing coverage and
duplicate checks, and backfill matching Open-Meteo historical weather. Freeze a
new immutable dataset only after both tables cover the same 60-day interval.
