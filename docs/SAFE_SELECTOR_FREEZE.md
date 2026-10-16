# Safe selector v1 freeze record

## Freeze identity

- Protocol committed before the future window: `8383347`
- Final pre-window protocol SHA256: `79f89529c724d5e11a9724417f6cb7317f3067f2f3e63b6c4a1fb8f80689b7a7`
- Selector manifest SHA256: `3d56917563f78efa3d47ca7811b16dfb3a7a6eaa68119df58e4291b574200d79`
- Selector implementation commit: `f73849b`
- Selector source SHA256: `a26e112f90735951df95aff8f95494ed278af5875d192d34c68eed5abdca8550`
- Frozen model manifest SHA256: `a4720114e57f4310e59f35d99239effa51a4f1d248ea3c0a7d834cceaaa431d9`
- Frozen Q95 H2: `5.509999999999998` µg/m³ from 22,400 eligible pairs
- Frozen Q95 H3: `7.580000000000001` µg/m³ from 22,200 eligible pairs

The manifest excludes all seven M5.2/M5.3 test windows and all timestamps at
or after `2026-10-17T00:00:00Z`.

## Prospective window

- Forecast origins: `[2026-10-17T00:00:00Z, 2026-11-16T00:00:00Z)`
- Evaluation embargo ends: `2026-11-16T03:00:00Z`
- Before the embargo ends, monitoring is limited to service health,
  completeness and staleness. Predictions must not be joined with outcomes and
  no error metric or outcome-conditioned slice may be inspected.

### Prospective forecast production

The hourly runner was added and health-checked before the window under commits
`082c493`, `55a8a16`, `0752263`, `208f5a9` and `13a828a`. For each whole-hour UTC origin it writes
one immutable artifact containing 75 predictions (25 grids × H1/H2/H3), the
two candidate predictions, the selector decision and 24-hour input provenance.

AQ input for each hourly slot is the latest OpenWeatherMap observation at or
before the slot, with a maximum age of 45 minutes. Weather is the Open-Meteo
hourly value retrieved when the forecast is created. The exact three F7 model
artifacts and every model/scaler/graph/config checksum are named in the model
manifest. Outcomes and error fields are rejected by the artifact writer.

An end-to-end dry-run at `2026-10-16T05:00:00Z` produced 75 predictions for
25 grids and three horizons, with 600 input-provenance records and no outcome
fields. The production service then entered healthy `waiting` state; its first
eligible immutable origin is `2026-10-17T00:00:00Z`.

If live weather or dynamic inference is unavailable, the same immutable origin
is retained with persistence predictions and the registered
`baseline_dynamic_unavailable` reason. The artifact and service health are
marked `degraded`; checksum/provenance failures still fail closed.

Transient AQ/weather failures do not immediately consume the immutable origin.
Each Open-Meteo request receives three attempts with 1- and 2-second backoff,
and the complete origin retries once per minute for 45 minutes. During this
period health reports `retrying`. Only an unresolved failure at the deadline
creates the registered degraded persistence artifact; integrity failures remain
errors. Operational response is documented in
`docs/runbooks/prospective-forecast-degraded.md`.

## Activation health snapshot

Read-only health inspection at `2026-10-16T04:52:08.633Z` returned HTTP 200:

- PostgreSQL, MongoDB and Orion-LD: `ok`;
- collector: healthy, 25 configured and 25 active grid points;
- latest AQ cycle: 25 successes, 0 failures, completed
  `2026-10-16T04:51:09.689Z`;
- latest weather cycle: 25 successes, 0 failures, completed
  `2026-10-16T04:51:09.676Z`;
- stale grid points: 0 AQ, 0 weather;
- missing grid points: 0 AQ, 0 weather;
- duplicate groups: 0.

Traffic is excluded from safe-selector v1. Its historical preflight is marked
complete and no traffic records were collected in the preceding 24 hours.

## Decision after collection

After the embargo, run the single preregistered evaluation. Every gate is
conjunctive: one failure means the proposed solution is not supported on this
window. Any revised selector requires a new preregistration and a later,
untouched future interval.
