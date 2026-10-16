# Safe selector v1 freeze record

## Freeze identity

- Protocol committed before the future window: `8383347`
- Protocol SHA256: `1aff25a28233f21cbba9e6f4ce97e709380efd119082581f895bbc88b66d72cf`
- Selector manifest SHA256: `3d56917563f78efa3d47ca7811b16dfb3a7a6eaa68119df58e4291b574200d79`
- Selector implementation commit: `f73849b`
- Selector source SHA256: `a26e112f90735951df95aff8f95494ed278af5875d192d34c68eed5abdca8550`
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
