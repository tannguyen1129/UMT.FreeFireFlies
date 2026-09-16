\set ON_ERROR_STOP on

WITH bounds AS (
  SELECT
    MIN(source_observed_at) AS start_at,
    MAX(source_observed_at) AS end_at
  FROM traffic_observations
  WHERE source = 'tomtom'
),
expected AS (
  SELECT GREATEST(
    1,
    FLOOR(EXTRACT(EPOCH FROM (end_at - start_at)) / 1800)::int + 1
  ) AS slots
  FROM bounds
),
per_grid AS (
  SELECT
    p.code,
    COUNT(t.id) AS records,
    COUNT(DISTINCT t.source_observed_at) AS unique_slots,
    COUNT(DISTINCT t.openlr) AS distinct_openlr,
    COUNT(*) FILTER (
      WHERE t.current_speed_kph IS NULL
         OR t.free_flow_speed_kph IS NULL
         OR t.confidence IS NULL
         OR t.congestion_ratio IS NULL
    ) AS incomplete_records,
    ROUND(AVG(t.confidence)::numeric, 4) AS mean_confidence,
    ROUND(AVG(t.congestion_ratio)::numeric, 4) AS mean_congestion_ratio
  FROM aq_grid_points p
  JOIN traffic_observations t ON t.grid_point_id = p.id AND t.source = 'tomtom'
  GROUP BY p.code
)
SELECT
  code,
  records,
  unique_slots,
  expected.slots AS expected_slots,
  ROUND(100.0 * unique_slots / expected.slots, 2) AS completeness_percent,
  distinct_openlr,
  incomplete_records,
  mean_confidence,
  mean_congestion_ratio
FROM per_grid
CROSS JOIN expected
ORDER BY code;

SELECT
  COUNT(*) AS duplicate_groups
FROM (
  SELECT 1
  FROM traffic_observations
  GROUP BY source, grid_point_id, source_observed_at
  HAVING COUNT(*) > 1
) duplicates;
