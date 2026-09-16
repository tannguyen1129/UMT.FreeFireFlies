\set ON_ERROR_STOP on

-- Pass optional psql variables start_time and end_time. Both bounds are UTC and
-- end_time is exclusive.
\if :{?start_time}
\else
  \set start_time '2026-08-17 00:00:00+00'
\endif
\if :{?end_time}
\else
  \set end_time '2026-09-16 00:00:00+00'
\endif

SELECT source,
       count(*) AS records,
       count(DISTINCT grid_point_id) AS grid_points,
       min(source_observed_at) AS first_observation,
       max(source_observed_at) AS last_observation
FROM air_quality_observations
WHERE source_observed_at >= :'start_time'::timestamptz
  AND source_observed_at < :'end_time'::timestamptz
GROUP BY source;

WITH observed AS (
  SELECT grid_point_id, date_trunc('hour', source_observed_at) AS observed_hour
  FROM air_quality_observations
  WHERE source_observed_at >= :'start_time'::timestamptz
    AND source_observed_at < :'end_time'::timestamptz
  GROUP BY 1, 2
), expected AS (
  SELECT gp.id AS grid_point_id, series.observed_hour
  FROM aq_grid_points gp
  CROSS JOIN generate_series(
    :'start_time'::timestamptz,
    :'end_time'::timestamptz - interval '1 hour',
    interval '1 hour'
  ) AS series(observed_hour)
  WHERE gp.grid_version = 'hcmc-grid-v1'
)
SELECT count(*) AS expected_slots,
       count(observed.observed_hour) AS observed_slots,
       count(*) - count(observed.observed_hour) AS missing_slots,
       round(100.0 * count(observed.observed_hour) / count(*), 2) AS coverage_pct
FROM expected
LEFT JOIN observed USING (grid_point_id, observed_hour);

SELECT window_start::date AS utc_date,
       count(*) AS grid_points,
       sum(record_count) AS hourly_records,
       count(*) FILTER (WHERE status = 'completed') AS complete_grid_windows,
       count(*) FILTER (WHERE status = 'incomplete') AS incomplete_grid_windows
FROM backfill_checkpoints
WHERE data_type = 'air-quality'
  AND window_start >= :'start_time'::timestamptz
  AND window_end <= :'end_time'::timestamptz
GROUP BY 1
ORDER BY 1;

SELECT count(*) FILTER (WHERE pm2_5 IS NULL) AS pm25_null,
       count(*) FILTER (WHERE pm2_5 < 0) AS pm25_negative,
       min(pm2_5) AS pm25_min,
       max(pm2_5) AS pm25_max,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY pm2_5) AS pm25_median,
       percentile_cont(0.99) WITHIN GROUP (ORDER BY pm2_5) AS pm25_p99
FROM air_quality_observations
WHERE source_observed_at >= :'start_time'::timestamptz
  AND source_observed_at < :'end_time'::timestamptz;

SELECT count(*) - count(DISTINCT (source, grid_point_id, source_observed_at)) AS duplicates
FROM air_quality_observations;
