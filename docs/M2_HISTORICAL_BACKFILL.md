# M2 — Historical Backfill

## M2.1 source audit (2026-09-16)

The research grid and normalized PostgreSQL schema are suitable for backfill without
changing the live collector. Both observation tables enforce uniqueness on
`(source, grid_point_id, source_observed_at)` and store source time separately from
ingestion time.

| Source | Historical endpoint | Access result | Decision |
|---|---|---|---|
| OpenWeather Air Pollution | `/data/2.5/air_pollution/history` | HTTP 200 with the deployed key | Backfill now |
| OpenWeather Weather History | `/data/2.5/history/city` | HTTP 401 with the deployed key | Blocked until an eligible subscription or replacement source is selected |
| Open-Meteo Historical Weather | `/v1/archive` | Public endpoint; hourly global reanalysis | Selected replacement for weather backfill |

Official references:

- <https://openweathermap.org/api/air-pollution>
- <https://openweathermap.org/api/history>
- <https://open-meteo.com/en/docs/historical-weather-api>

The live database audit found 25 `hcmc-grid-v1` points, UTC timestamps, and no
duplicates. Do not use the current-weather endpoint for historical weather: it does
not return an archive.

## M2.2 command

The dedicated command is isolated from the collector process. It:

- reads the same grid config and writes the same normalized observation tables;
- splits requests into one-day windows;
- upserts using the live deduplication constraint;
- retries network, HTTP 429, and HTTP 5xx failures with exponential backoff;
- rate-limits requests and limits concurrent grid points;
- records complete and incomplete windows in `backfill_checkpoints`, so reruns resume
  safely and incomplete upstream windows remain retryable;
- never writes historical observations to Orion-LD.

Dates are UTC. The range is start-inclusive and end-exclusive.

Dry-run a 30-day AQ plan:

```bash
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm backfill \
  --start-date 2026-08-01 --end-date 2026-08-31 \
  --grid-version hcmc-grid-v1 --source air-quality --batch-size 2 --dry-run
```

Run it by removing `--dry-run`. A repeated invocation skips checkpointed windows;
the database unique constraint is a second idempotency guard.

Weather is intentionally explicit and will fail with a subscription hint while the
current OpenWeather key lacks Weather History access.

Use the audited Open-Meteo replacement to backfill hourly weather in UTC:

```bash
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm backfill \
  --start-date 2026-08-17 --end-date 2026-09-16 \
  --grid-version hcmc-grid-v1 --source open-meteo-weather --batch-size 2
```

## M2.3 validation queries

```sql
SELECT source, count(*) AS records,
       count(DISTINCT grid_point_id) AS grid_points,
       min(source_observed_at), max(source_observed_at)
FROM air_quality_observations
GROUP BY source;

SELECT source, grid_point_id, source_observed_at, count(*)
FROM air_quality_observations
GROUP BY source, grid_point_id, source_observed_at
HAVING count(*) > 1;

SELECT data_type, status, count(*) AS windows, sum(record_count) AS records
FROM backfill_checkpoints
GROUP BY data_type, status;
```

Before freezing Dataset v1, generate coverage by UTC day/grid point and inspect
missing hourly intervals and pollutant outliers. Open-Meteo supplies the weather
archive under `source=open-meteo`; it must remain source-labelled because it is a
reanalysis product and is not interchangeable with live OpenWeather observations.

### First 30-day run (2026-08-17 to 2026-09-16)

- 750 grid/day windows requested; 575 complete and 175 incomplete.
- 15,600 of 18,000 expected hourly grid slots were returned: 86.67% coverage.
- PM2.5 range was 0.87–45.82 µg/m³; no null or negative PM2.5 values.
- Duplicate count remained zero after rerunning the same completed interval.
- Missing intervals were synchronized across grid points, indicating upstream archive
  coverage gaps rather than database insertion loss.
- Open-Meteo weather returned all 18,000 expected hourly grid slots (100% coverage)
  for the same interval, with zero duplicates.
