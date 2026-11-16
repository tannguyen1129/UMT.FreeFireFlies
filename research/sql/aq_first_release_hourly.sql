-- First-release whole-hour PM2.5 from the live OpenWeather collector.
--
-- The OWM "current" value read at time T is the air_pollution/history value of
-- the next whole hour as first published (it switches ~30 min before the hour);
-- history is revised afterwards. For target hour H this view keeps the latest
-- live row in [H - 45 min, H), i.e. the same rule the prospective runner uses
-- for its input at slot H (MAX_AQ_AGE = 45 min). Whole-hour rows (written only
-- by the history backfill, i.e. revised values) are excluded.
--
-- Idempotent: psql -f research/sql/aq_first_release_hourly.sql
CREATE OR REPLACE VIEW aq_first_release_hourly AS
SELECT DISTINCT ON (o.grid_point_id, date_trunc('hour', o.source_observed_at) + interval '1 hour')
    p.code AS grid_point_code,
    date_trunc('hour', o.source_observed_at) + interval '1 hour' AS target_hour,
    o.pm2_5,
    o.source_observed_at
FROM air_quality_observations o
JOIN aq_grid_points p ON p.id = o.grid_point_id
WHERE o.source = 'openweathermap'
  AND o.source_observed_at <> date_trunc('hour', o.source_observed_at)
  AND o.source_observed_at >= date_trunc('hour', o.source_observed_at) + interval '15 minutes'
ORDER BY o.grid_point_id, date_trunc('hour', o.source_observed_at) + interval '1 hour', o.source_observed_at DESC;
