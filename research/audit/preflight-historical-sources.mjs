#!/usr/bin/env node
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve } from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).map((item) => {
  const split = item.indexOf('=');
  if (split < 0) throw new Error(`Expected --key=value, got ${item}`);
  return [item.slice(2, split), item.slice(split + 1)];
}));
const start = args.start || '2026-07-18';
const endExclusive = args.end || '2026-08-17';
const output = resolve(args.output || 'experiments/m5.2-source-audit/preflight.json');
const gridPath = resolve(args.grid || 'config/research-grid.json');
const owmKey = process.env.OWM_API_KEY;
if (!owmKey) throw new Error('OWM_API_KEY is required');
const startDate = new Date(`${start}T00:00:00Z`);
const endDate = new Date(`${endExclusive}T00:00:00Z`);
if (!(endDate > startDate)) throw new Error('--end must be after --start');
const expectedHours = (endDate - startDate) / 3_600_000;
const endInclusive = new Date(endDate - 86_400_000).toISOString().slice(0, 10);
const grid = JSON.parse(await readFile(gridPath, 'utf8'));

async function fetchJson(url, timeoutMs = 60000) {
  const response = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
  let body;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) throw Object.assign(new Error(`HTTP ${response.status}`), { status: response.status, body });
  return body;
}

async function mapLimited(items, concurrency, operation) {
  const results = new Array(items.length);
  let cursor = 0;
  async function worker() {
    while (cursor < items.length) {
      const index = cursor++;
      try { results[index] = await operation(items[index]); }
      catch (error) { results[index] = { gridPoint: items[index].id, ok: false, error: String(error.status || error.cause?.code || error.name || error.message) }; }
    }
  }
  await Promise.all(Array.from({ length: concurrency }, worker));
  return results;
}

function fieldCoverage(rows, fields) {
  return Object.fromEntries(fields.map((field) => [field, rows.filter((row) => row?.[field] != null).length]));
}

const owmFields = ['pm2_5', 'pm10', 'co', 'no', 'no2', 'o3', 'so2', 'nh3'];
const owm = await mapLimited(grid.points, 2, async (point) => {
  const url = new URL('https://api.openweathermap.org/data/2.5/air_pollution/history');
  url.searchParams.set('lat', point.lat);
  url.searchParams.set('lon', point.lon);
  url.searchParams.set('start', Math.floor(startDate.getTime() / 1000));
  url.searchParams.set('end', Math.floor(endDate.getTime() / 1000));
  url.searchParams.set('appid', owmKey);
  const body = await fetchJson(url);
  const rows = (Array.isArray(body.list) ? body.list : []).filter(
    (row) => row.dt * 1000 >= startDate.getTime() && row.dt * 1000 < endDate.getTime(),
  );
  const times = new Set(rows.map((row) => row.dt).filter((value) => Number.isInteger(value)));
  return { gridPoint: point.id, ok: true, records: rows.length, uniqueTimestamps: times.size, coveragePercent: Number((times.size / expectedHours * 100).toFixed(2)), pm25SeriesSha256: createHash('sha256').update(JSON.stringify(rows.map((row) => row.components?.pm2_5 ?? null))).digest('hex'), fields: fieldCoverage(rows.map((row) => row.components), owmFields) };
});

const meteoFields = ['pm2_5', 'pm10', 'carbon_monoxide', 'nitrogen_monoxide', 'nitrogen_dioxide', 'ozone', 'sulphur_dioxide'];
const openMeteo = await mapLimited(grid.points, 2, async (point) => {
  const url = new URL('https://air-quality-api.open-meteo.com/v1/air-quality');
  url.searchParams.set('latitude', point.lat);
  url.searchParams.set('longitude', point.lon);
  url.searchParams.set('start_date', start);
  url.searchParams.set('end_date', endInclusive);
  url.searchParams.set('hourly', meteoFields.join(','));
  url.searchParams.set('timezone', 'GMT');
  url.searchParams.set('domains', 'cams_global');
  const body = await fetchJson(url);
  const times = body.hourly?.time || [];
  const fields = Object.fromEntries(meteoFields.map((field) => [field, (body.hourly?.[field] || []).filter((value) => value != null).length]));
  return { gridPoint: point.id, ok: true, records: times.length, uniqueTimestamps: new Set(times).size, coveragePercent: Number((new Set(times).size / expectedHours * 100).toFixed(2)), modelLatitude: body.latitude, modelLongitude: body.longitude, pm25SeriesSha256: createHash('sha256').update(JSON.stringify(body.hourly?.pm2_5 || [])).digest('hex'), fields };
});

function summarize(results, requiredFields) {
  const successful = results.filter((item) => item.ok);
  const complete = successful.filter((item) => item.uniqueTimestamps === expectedHours && requiredFields.every((field) => item.fields[field] === expectedHours));
  return {
    gridPointsTested: results.length,
    gridPointsAccessible: successful.length,
    gridPointsComplete: complete.length,
    allGridPointsComplete: complete.length === grid.points.length,
    minimumTimestampCoveragePercent: successful.length ? Math.min(...successful.map((item) => item.coveragePercent)) : 0,
    distinctPm25Series: new Set(successful.map((item) => item.pm25SeriesSha256)).size,
    errors: results.filter((item) => !item.ok),
  };
}

const report = {
  auditId: 'm5.2-historical-source-preflight-v1',
  generatedAt: new Date().toISOString(),
  mode: 'read-only-no-database-writes',
  gridVersion: grid.version,
  gridSha256: createHash('sha256').update(await readFile(gridPath)).digest('hex'),
  interval: { startInclusive: startDate.toISOString(), endExclusive: endDate.toISOString(), expectedHoursPerGrid: expectedHours },
  sources: {
    openweatherAirPollutionHistory: {
      endpoint: 'https://api.openweathermap.org/data/2.5/air_pollution/history',
      provenance: 'OpenWeather historical air-pollution model/API',
      requiredFields: owmFields,
      summary: summarize(owm, owmFields),
      gridResults: owm,
    },
    openMeteoCamsGlobalAirQuality: {
      endpoint: 'https://air-quality-api.open-meteo.com/v1/air-quality',
      provenance: 'CAMS global atmospheric-composition model via Open-Meteo',
      requiredFields: meteoFields,
      summary: summarize(openMeteo, meteoFields),
      gridResults: openMeteo,
    },
  },
};
await mkdir(resolve(output, '..'), { recursive: true });
await writeFile(output, `${JSON.stringify(report, null, 2)}\n`);
console.log(JSON.stringify({ output, interval: report.interval, openweather: report.sources.openweatherAirPollutionHistory.summary, openMeteo: report.sources.openMeteoCamsGlobalAirQuality.summary }, null, 2));
