#!/usr/bin/env bash
# Stream over SSH to the research host. No files, credentials or raw payloads returned.
set -euo pipefail
cd /opt/green-aqi/src/UMT.FreeFireFlies
collector=green-aqi-research-collector-1
docker exec "$collector" node -e '
fetch("http://127.0.0.1:3002/internal/health/research")
.then(r=>r.json()).then(({status,checkedAt,data:d})=>console.log(JSON.stringify({
status,checkedAt,grids:d.activeGridPoints,aq:d.latestAirQuality,weather:d.latestWeather,
aqInterval:Number(process.env.AQ_COLLECTION_INTERVAL_MINUTES||15),
weatherInterval:Number(process.env.WEATHER_COLLECTION_INTERVAL_MINUTES||15),
aqStale:d.staleGridPoints.airQuality,weatherStale:d.staleGridPoints.weather,
aqMissing:d.missingGridPoints.airQuality,weatherMissing:d.missingGridPoints.weather
})))'
docker exec -i green-aqi-research-postgres-1 sh -c 'psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL timezone = 'UTC';
WITH hours AS (
 SELECT generate_series(date_trunc('hour',now()) - interval '46h',date_trunc('hour',now()),interval '1h') AS slot
), observations AS (
 SELECT grid_point_id,source_observed_at,ingested_at FROM air_quality_observations
 WHERE source='openweathermap' AND source_observed_at >= date_trunc('hour',now())-interval '47h'
 AND pm2_5 BETWEEN 0 AND 'Infinity'::float8 AND pm2_5 < 'Infinity'::float8
 AND raw_payload::jsonb ? 'list'
), slots AS (
 SELECT DISTINCT grid_point_id,slot FROM hours JOIN observations
 ON source_observed_at BETWEEN slot-interval '45min' AND slot AND ingested_at<=slot
), windows AS (
 SELECT h.slot,grid_point_id FROM hours h JOIN slots s ON s.slot BETWEEN h.slot-interval '23h' AND h.slot
 WHERE h.slot>=date_trunc('hour',now())-interval '23h' GROUP BY h.slot,grid_point_id HAVING count(*)=24
)
SELECT json_build_object('end_origin',date_trunc('hour',now()),'origins',24,
'aq_complete_by_ingestion_only',(SELECT count(*) FROM windows),
'aq_all25_by_ingestion_only',(SELECT count(*) FROM (SELECT slot FROM windows GROUP BY slot HAVING count(*)=25) w),
'weather_sources',(SELECT json_agg(distinct source) FROM weather_observations WHERE ingested_at>now()-interval '24h'),
'forecast_tables',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name LIKE '%forecast%'));
ROLLBACK;
SQL
docker logs --since 55m "$collector" 2>&1 | grep -oE '\{"event":"collection_(completed|failed)"[^}]*\}'
