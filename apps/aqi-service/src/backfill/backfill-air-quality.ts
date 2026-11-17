import axios, { AxiosError } from "axios";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { DataSource } from "typeorm";
import { AQGridPoint } from "../entities/aq-grid-point.entity";
import { AirQualityObservation } from "../entities/air-quality-observation.entity";
import { WeatherObservation } from "../entities/weather-observation.entity";
import {
  loadResearchGridConfig,
  ResearchGridConfig,
  ResearchGridPointConfig,
} from "../config/research-grid";

export type BackfillSource =
  | "air-quality"
  | "weather"
  | "open-meteo-weather"
  | "all";
type ConcreteBackfillSource = Exclude<BackfillSource, "all">;

export interface BackfillOptions {
  startDate: Date;
  endDate: Date;
  gridVersion: string;
  source: BackfillSource;
  batchSize: number;
  requestDelayMs: number;
  maxRetries: number;
  dryRun: boolean;
}

interface TimeWindow {
  start: Date;
  end: Date;
}

interface BackfillSummary {
  source: ConcreteBackfillSource;
  windowsCompleted: number;
  windowsSkipped: number;
  observationsReceived: number;
  observationsUpserted: number;
}

const DAY_MS = 24 * 60 * 60 * 1_000;
const DEFAULT_AIR_URL =
  "https://api.openweathermap.org/data/2.5/air_pollution/history";
const DEFAULT_WEATHER_URL =
  "https://history.openweathermap.org/data/2.5/history/city";
const DEFAULT_OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive";

/**
 * safe-selector v2 prospective confirmation (research/ml/protocols/
 * safe-selector-v2-prospective-lock.json): the live runner accepts a whole-hour
 * row as its PM2.5 input, and only this history backfill writes whole-hour rows
 * (revised values). Until the window has ended, no OpenWeather air-quality
 * backfill may write inside it (24 h input lead-in included), so live inputs
 * stay first-release.
 */
export const AQ_BACKFILL_FREEZE = {
  start: new Date("2026-11-16T00:00:00Z"),
  end: new Date("2026-12-15T00:00:00Z"),
} as const;

export function assertOutsideAqBackfillFreeze(
  source: BackfillSource,
  startDate: Date,
  endDate: Date,
  now: Date = new Date(),
): void {
  if (source !== "air-quality" && source !== "all") return;
  if (now >= AQ_BACKFILL_FREEZE.end) return;
  if (startDate < AQ_BACKFILL_FREEZE.end && endDate > AQ_BACKFILL_FREEZE.start) {
    throw new Error(
      `Air-quality backfill is frozen for ${AQ_BACKFILL_FREEZE.start.toISOString()} to ` +
        `${AQ_BACKFILL_FREEZE.end.toISOString()} until that window ends ` +
        "(safe-selector v2 prospective confirmation). Choose an --end-date on or before " +
        `${AQ_BACKFILL_FREEZE.start.toISOString()} or use --source open-meteo-weather.`,
    );
  }
}

export async function runBackfillCommand(argv: string[]): Promise<void> {
  const options = parseBackfillArgs(argv);
  const gridPath =
    process.env.RESEARCH_GRID_PATH || "config/research-grid.json";
  const grid = loadResearchGridConfig(gridPath);
  if (grid.version !== options.gridVersion) {
    throw new Error(
      `Grid version ${options.gridVersion} does not match ${grid.version} in ${gridPath}`,
    );
  }

  log("backfill_started", {
    start_time: options.startDate.toISOString(),
    end_time_exclusive: options.endDate.toISOString(),
    grid_version: options.gridVersion,
    source: options.source,
    batch_size: options.batchSize,
    dry_run: options.dryRun,
  });

  if (options.dryRun) {
    const windows = buildDailyWindows(options.startDate, options.endDate);
    log("backfill_plan", {
      grid_points: grid.points.length,
      windows_per_grid_point: windows.length,
      requests_per_source: grid.points.length * windows.length,
      sources: expandSources(options.source),
    });
    return;
  }

  const apiKey = requiredEnvironment("OWM_API_KEY");
  const dataSource = createDataSource();
  await dataSource.initialize();
  try {
    await ensureCheckpointTable(dataSource);
    const runner = new OpenWeatherBackfill(dataSource, grid, apiKey, options);
    await runner.seedGridPoints();
    const summaries: BackfillSummary[] = [];
    for (const source of expandSources(options.source))
      summaries.push(await runner.run(source));
    log("backfill_completed", { summaries });
  } finally {
    await dataSource.destroy();
  }
}

export function parseBackfillArgs(argv: string[]): BackfillOptions {
  const values = new Map<string, string>();
  let dryRun = false;
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === "--dry-run") {
      dryRun = true;
      continue;
    }
    if (!token.startsWith("--"))
      throw new Error(`Unexpected argument: ${token}\n${usage()}`);
    const value = argv[index + 1];
    if (!value || value.startsWith("--"))
      throw new Error(`Missing value for ${token}`);
    values.set(token.slice(2), value);
    index += 1;
  }

  const startDate = parseUtcBoundary(
    requiredArgument(values, "start-date"),
    "start-date",
  );
  const endDate = parseUtcBoundary(
    requiredArgument(values, "end-date"),
    "end-date",
  );
  if (endDate <= startDate)
    throw new Error("--end-date must be after --start-date");
  if (endDate > new Date())
    throw new Error("--end-date cannot be in the future");

  const source = (values.get("source") || "air-quality") as BackfillSource;
  if (
    !["air-quality", "weather", "open-meteo-weather", "all"].includes(source)
  ) {
    throw new Error(
      "--source must be air-quality, weather, open-meteo-weather, or all",
    );
  }

  assertOutsideAqBackfillFreeze(source, startDate, endDate);

  return {
    startDate,
    endDate,
    gridVersion: requiredArgument(values, "grid-version"),
    source,
    batchSize: integerArgument(values, "batch-size", 2, 1, 10),
    requestDelayMs: integerArgument(
      values,
      "request-delay-ms",
      1_000,
      0,
      60_000,
    ),
    maxRetries: integerArgument(values, "max-retries", 3, 0, 8),
    dryRun,
  };
}

export function buildDailyWindows(start: Date, end: Date): TimeWindow[] {
  const windows: TimeWindow[] = [];
  for (let cursor = start.getTime(); cursor < end.getTime(); cursor += DAY_MS) {
    windows.push({
      start: new Date(cursor),
      end: new Date(Math.min(cursor + DAY_MS, end.getTime())),
    });
  }
  return windows;
}

class OpenWeatherBackfill {
  private readonly pointIds = new Map<string, string>();

  constructor(
    private readonly dataSource: DataSource,
    private readonly grid: ResearchGridConfig,
    private readonly apiKey: string,
    private readonly options: BackfillOptions,
  ) {}

  async seedGridPoints(): Promise<void> {
    const repository = this.dataSource.getRepository(AQGridPoint);
    await repository.upsert(
      this.grid.points.map((point) => ({
        code: point.id,
        name: point.name,
        latitude: point.lat,
        longitude: point.lon,
        source: this.grid.source,
        gridVersion: this.grid.version,
        active: true,
      })),
      ["code"],
    );
    const rows = await repository.findBy({ gridVersion: this.grid.version });
    for (const row of rows) this.pointIds.set(row.code, row.id);
    if (this.pointIds.size !== this.grid.points.length) {
      throw new Error(
        "Not all configured grid points were found after seeding",
      );
    }
  }

  async run(source: ConcreteBackfillSource): Promise<BackfillSummary> {
    const summary: BackfillSummary = {
      source,
      windowsCompleted: 0,
      windowsSkipped: 0,
      observationsReceived: 0,
      observationsUpserted: 0,
    };
    const windows = buildDailyWindows(
      this.options.startDate,
      this.options.endDate,
    );
    for (
      let offset = 0;
      offset < this.grid.points.length;
      offset += this.options.batchSize
    ) {
      const points = this.grid.points.slice(
        offset,
        offset + this.options.batchSize,
      );
      await Promise.all(
        points.map((point) => this.runPoint(source, point, windows, summary)),
      );
    }
    return summary;
  }

  private async runPoint(
    source: ConcreteBackfillSource,
    point: ResearchGridPointConfig,
    windows: TimeWindow[],
    summary: BackfillSummary,
  ): Promise<void> {
    for (const window of windows) {
      if (await this.isCompleted(source, point, window)) {
        summary.windowsSkipped += 1;
        continue;
      }
      const payload = await this.request(source, point, window);
      const observations = Array.isArray(payload?.list) ? payload.list : [];
      summary.observationsReceived += observations.length;
      const upserted =
        source === "air-quality"
          ? await this.upsertAirQuality(point, observations, payload)
          : await this.upsertWeather(
              point,
              observations,
              payload,
              providerFor(source),
            );
      summary.observationsUpserted += upserted;
      await this.markCompleted(source, point, window, observations.length);
      summary.windowsCompleted += 1;
      log("backfill_window_completed", {
        source,
        grid_point: point.id,
        window_start: window.start.toISOString(),
        window_end: window.end.toISOString(),
        observations: observations.length,
      });
      await wait(this.options.requestDelayMs);
    }
  }

  private async request(
    source: ConcreteBackfillSource,
    point: ResearchGridPointConfig,
    window: TimeWindow,
  ): Promise<any> {
    if (source === "open-meteo-weather") {
      return this.requestOpenMeteo(point, window);
    }
    const url =
      source === "air-quality"
        ? process.env.OWM_AIR_HISTORY_URL || DEFAULT_AIR_URL
        : process.env.OWM_WEATHER_HISTORY_URL || DEFAULT_WEATHER_URL;
    const params: Record<string, string | number> = {
      lat: point.lat,
      lon: point.lon,
      start: Math.floor(window.start.getTime() / 1_000),
      end: Math.floor((window.end.getTime() - 1) / 1_000),
      appid: this.apiKey,
    };
    if (source === "weather") {
      params.type = "hour";
      params.units = "metric";
    }

    for (let attempt = 0; ; attempt += 1) {
      try {
        const response = await axios.get(url, {
          params,
          timeout: Number(process.env.BACKFILL_REQUEST_TIMEOUT_MS || 20_000),
        });
        return response.data;
      } catch (error) {
        const status =
          error instanceof AxiosError ? error.response?.status : undefined;
        const retryable =
          status === undefined || status === 429 || status >= 500;
        if (!retryable || attempt >= this.options.maxRetries) {
          const hint =
            source === "weather" && status === 401
              ? " OpenWeather Weather History requires a separate eligible subscription."
              : "";
          throw new Error(
            `${source} request failed for ${point.id} (${status || "network"}).${hint}`,
          );
        }
        const retryAfter =
          error instanceof AxiosError
            ? Number(error.response?.headers?.["retry-after"])
            : NaN;
        const delay = Number.isFinite(retryAfter)
          ? Math.max(retryAfter * 1_000, 1_000)
          : Math.min(1_000 * 2 ** attempt, 30_000);
        log("backfill_request_retry", {
          source,
          grid_point: point.id,
          status: status || null,
          retry: attempt + 1,
          delay_ms: delay,
        });
        await wait(delay);
      }
    }
  }

  private async requestOpenMeteo(
    point: ResearchGridPointConfig,
    window: TimeWindow,
  ): Promise<any> {
    const endInclusive = new Date(window.end.getTime() - 1);
    const params = {
      latitude: point.lat,
      longitude: point.lon,
      start_date: window.start.toISOString().slice(0, 10),
      end_date: endInclusive.toISOString().slice(0, 10),
      hourly: [
        "temperature_2m",
        "relative_humidity_2m",
        "surface_pressure",
        "wind_speed_10m",
        "wind_direction_10m",
        "cloud_cover",
        "rain",
      ].join(","),
      wind_speed_unit: "ms",
      timezone: "UTC",
    };

    for (let attempt = 0; ; attempt += 1) {
      try {
        const response = await axios.get(
          process.env.OPEN_METEO_ARCHIVE_URL || DEFAULT_OPEN_METEO_URL,
          {
            params,
            timeout: Number(process.env.BACKFILL_REQUEST_TIMEOUT_MS || 20_000),
          },
        );
        const hourly = response.data?.hourly;
        if (!Array.isArray(hourly?.time)) {
          throw new Error("invalid_open_meteo_payload");
        }
        return {
          location: {
            latitude: response.data.latitude,
            longitude: response.data.longitude,
            elevation: response.data.elevation,
          },
          list: hourly.time.map((time: string, index: number) => ({
            dt: Math.floor(new Date(`${time}Z`).getTime() / 1_000),
            main: {
              temp: hourly.temperature_2m?.[index] ?? null,
              humidity: hourly.relative_humidity_2m?.[index] ?? null,
              pressure: hourly.surface_pressure?.[index] ?? null,
            },
            wind: {
              speed: hourly.wind_speed_10m?.[index] ?? null,
              deg: hourly.wind_direction_10m?.[index] ?? null,
            },
            clouds: { all: hourly.cloud_cover?.[index] ?? null },
            rain: { "1h": hourly.rain?.[index] ?? null },
          })),
        };
      } catch (error) {
        const status =
          error instanceof AxiosError ? error.response?.status : undefined;
        const retryable =
          status === undefined || status === 429 || status >= 500;
        if (!retryable || attempt >= this.options.maxRetries) {
          throw new Error(
            `open-meteo-weather request failed for ${point.id} (${status || "network"}).`,
          );
        }
        await wait(Math.min(1_000 * 2 ** attempt, 30_000));
      }
    }
  }

  private async upsertAirQuality(
    point: ResearchGridPointConfig,
    observations: any[],
    payload: any,
  ): Promise<number> {
    if (observations.length === 0) return 0;
    const repository = this.dataSource.getRepository(AirQualityObservation);
    const gridPointId = this.pointIds.get(point.id)!;
    await repository.upsert(
      observations.map((observation) => ({
        gridPointId,
        source: this.grid.source,
        sourceObservedAt: new Date(Number(observation.dt) * 1_000),
        aqi: observation.main?.aqi ?? null,
        pm2_5: observation.components?.pm2_5 ?? null,
        pm10: observation.components?.pm10 ?? null,
        co: observation.components?.co ?? null,
        no: observation.components?.no ?? null,
        no2: observation.components?.no2 ?? null,
        o3: observation.components?.o3 ?? null,
        so2: observation.components?.so2 ?? null,
        nh3: observation.components?.nh3 ?? null,
        rawPayload: { coord: payload.coord, observation },
      })),
      ["source", "gridPointId", "sourceObservedAt"],
    );
    return observations.length;
  }

  private async upsertWeather(
    point: ResearchGridPointConfig,
    observations: any[],
    payload: any,
    provider: string,
  ): Promise<number> {
    if (observations.length === 0) return 0;
    const repository = this.dataSource.getRepository(WeatherObservation);
    const gridPointId = this.pointIds.get(point.id)!;
    await repository.upsert(
      observations.map((observation) => ({
        gridPointId,
        source: provider,
        sourceObservedAt: new Date(Number(observation.dt) * 1_000),
        temperature: observation.main?.temp ?? null,
        humidity: observation.main?.humidity ?? null,
        pressure: observation.main?.pressure ?? null,
        windSpeed: observation.wind?.speed ?? null,
        windDirection: observation.wind?.deg ?? null,
        clouds: observation.clouds?.all ?? null,
        rain: observation.rain?.["1h"] ?? observation.rain?.["3h"] ?? null,
        rawPayload: {
          city: payload.city,
          location: payload.location,
          observation,
        },
      })),
      ["source", "gridPointId", "sourceObservedAt"],
    );
    return observations.length;
  }

  private async isCompleted(
    source: ConcreteBackfillSource,
    point: ResearchGridPointConfig,
    window: TimeWindow,
  ): Promise<boolean> {
    const rows = await this.dataSource.query(
      `SELECT 1 FROM backfill_checkpoints
       WHERE provider = $1 AND data_type = $2 AND grid_version = $3
         AND grid_point_code = $4 AND window_start = $5 AND window_end = $6
         AND status = 'completed' LIMIT 1`,
      [
        providerFor(source),
        dataTypeFor(source),
        this.grid.version,
        point.id,
        window.start,
        window.end,
      ],
    );
    return rows.length > 0;
  }

  private async markCompleted(
    source: ConcreteBackfillSource,
    point: ResearchGridPointConfig,
    window: TimeWindow,
    recordCount: number,
  ): Promise<void> {
    const expectedRecords = Math.ceil(
      (window.end.getTime() - window.start.getTime()) / (60 * 60 * 1_000),
    );
    const status = recordCount >= expectedRecords ? "completed" : "incomplete";
    await this.dataSource.query(
      `INSERT INTO backfill_checkpoints
         (provider, data_type, grid_version, grid_point_code, window_start, window_end,
          status, record_count, completed_at, updated_at)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
       ON CONFLICT (provider, data_type, grid_version, grid_point_code, window_start, window_end)
       DO UPDATE SET status = EXCLUDED.status, record_count = EXCLUDED.record_count,
         completed_at = EXCLUDED.completed_at, updated_at = CURRENT_TIMESTAMP`,
      [
        providerFor(source),
        dataTypeFor(source),
        this.grid.version,
        point.id,
        window.start,
        window.end,
        status,
        recordCount,
      ],
    );
  }
}

function createDataSource(): DataSource {
  return new DataSource({
    type: "postgres",
    host: requiredEnvironment("DB_HOST"),
    port: Number(process.env.DB_PORT || 5432),
    username: requiredEnvironment("DB_USER"),
    password: requiredEnvironment("DB_PASS"),
    database: requiredEnvironment("DB_NAME"),
    entities: [AQGridPoint, AirQualityObservation, WeatherObservation],
    synchronize: false,
  });
}

async function ensureCheckpointTable(dataSource: DataSource): Promise<void> {
  const sqlPath = resolve(
    process.env.BACKFILL_CHECKPOINT_SCHEMA_PATH ||
      "deploy/postgres/init/002-backfill-checkpoints.sql",
  );
  await dataSource.query(readFileSync(sqlPath, "utf8"));
}

function expandSources(source: BackfillSource): ConcreteBackfillSource[] {
  return source === "all" ? ["air-quality", "open-meteo-weather"] : [source];
}

function providerFor(source: ConcreteBackfillSource): string {
  return source === "open-meteo-weather" ? "open-meteo" : "openweathermap";
}

function dataTypeFor(
  source: ConcreteBackfillSource,
): "air-quality" | "weather" {
  return source === "air-quality" ? "air-quality" : "weather";
}

function parseUtcBoundary(value: string, name: string): Date {
  const normalized = /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? `${value}T00:00:00.000Z`
    : value;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime()))
    throw new Error(`--${name} is not a valid ISO-8601 date`);
  return date;
}

function requiredArgument(values: Map<string, string>, name: string): string {
  const value = values.get(name);
  if (!value) throw new Error(`--${name} is required\n${usage()}`);
  return value;
}

function integerArgument(
  values: Map<string, string>,
  name: string,
  fallback: number,
  minimum: number,
  maximum: number,
): number {
  const value = values.has(name) ? Number(values.get(name)) : fallback;
  if (!Number.isInteger(value) || value < minimum || value > maximum) {
    throw new Error(
      `--${name} must be an integer between ${minimum} and ${maximum}`,
    );
  }
  return value;
}

function requiredEnvironment(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is required`);
  return value;
}

function wait(milliseconds: number): Promise<void> {
  return milliseconds > 0
    ? new Promise((resolvePromise) => setTimeout(resolvePromise, milliseconds))
    : Promise.resolve();
}

function log(event: string, context: Record<string, unknown>): void {
  console.log(
    JSON.stringify({ event, timestamp: new Date().toISOString(), ...context }),
  );
}

function usage(): string {
  return [
    "Usage: backfill-air-quality --start-date <ISO> --end-date <ISO> --grid-version <version> [options]",
    "",
    "The interval is start-inclusive and end-exclusive. Date-only values are UTC midnight.",
    "Options:",
    "  --source air-quality|weather|open-meteo-weather|all  (default: air-quality)",
    "  --batch-size 1..10                (default: 2 grid points)",
    "  --request-delay-ms 0..60000       (default: 1000)",
    "  --max-retries 0..8                (default: 3)",
    "  --dry-run                         validate and print request plan only",
  ].join("\n");
}
