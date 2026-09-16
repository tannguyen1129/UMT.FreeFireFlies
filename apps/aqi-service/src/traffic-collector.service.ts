import {
  Injectable,
  Logger,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { HttpService } from '@nestjs/axios';
import { ConfigService } from '@nestjs/config';
import { InjectRepository } from '@nestjs/typeorm';
import { Repository } from 'typeorm';
import { loadResearchGridConfig, ResearchGridPointConfig } from './config/research-grid';
import { AQGridPoint } from './entities/aq-grid-point.entity';
import { TrafficObservation } from './entities/traffic-observation.entity';

interface TrafficHealthState {
  enabled: boolean;
  running: boolean;
  intervalMinutes: number;
  gridPoints: number;
  excludedGridPoints: string[];
  preflightEndAt: string | null;
  completed: boolean;
  lastStartedAt: string | null;
  lastCompletedAt: string | null;
  lastSuccessfulAt: string | null;
  lastError: string | null;
  successfulGridPoints: number;
  failedGridPoints: number;
  totalFailures: number;
  consecutiveFailedCycles: number;
  rateLimitedCount: number;
  lastHttpStatus: number | null;
  lastCycleDurationMs: number | null;
}

@Injectable()
export class TrafficCollectorService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly logger = new Logger(TrafficCollectorService.name);
  private readonly enabled: boolean;
  private readonly apiKey: string | null;
  private readonly endpoint: string;
  private readonly intervalMinutes: number;
  private readonly intervalMs: number;
  private readonly timeoutMs: number;
  private readonly concurrency: number;
  private readonly batchDelayMs: number;
  private readonly maxRetries: number;
  private readonly grid;
  private readonly collectionPoints: ResearchGridPointConfig[];
  private readonly preflightEndAt: Date | null;
  private readonly shutdownController = new AbortController();
  private timer?: NodeJS.Timeout;
  private cycle?: Promise<void>;
  private shuttingDown = false;
  private readonly state: TrafficHealthState;

  constructor(
    @InjectRepository(AQGridPoint)
    private readonly gridPointRepository: Repository<AQGridPoint>,
    @InjectRepository(TrafficObservation)
    private readonly trafficRepository: Repository<TrafficObservation>,
    private readonly httpService: HttpService,
    private readonly configService: ConfigService,
  ) {
    this.enabled = this.configService.get<string>('TRAFFIC_COLLECTOR_ENABLED', 'false') === 'true';
    this.apiKey = this.configService.get<string>('TOMTOM_API_KEY') || null;
    if (this.enabled && !this.apiKey) throw new Error('TOMTOM_API_KEY is required when traffic collection is enabled');
    this.endpoint = this.configService.get<string>(
      'TOMTOM_FLOW_URL',
      'https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json',
    );
    this.intervalMinutes = this.integerConfig('TRAFFIC_COLLECTION_INTERVAL_MINUTES', 30, 10, 60);
    this.intervalMs = this.intervalMinutes * 60_000;
    this.timeoutMs = this.integerConfig('TRAFFIC_REQUEST_TIMEOUT_MS', 10_000, 1_000, 60_000);
    this.concurrency = this.integerConfig('TRAFFIC_CONCURRENCY', 2, 1, 5);
    this.batchDelayMs = this.integerConfig('TRAFFIC_BATCH_DELAY_MS', 1_000, 0, 30_000);
    this.maxRetries = this.integerConfig('TRAFFIC_MAX_RETRIES', 3, 0, 6);
    this.grid = loadResearchGridConfig(
      this.configService.get<string>('RESEARCH_GRID_PATH', 'config/research-grid.json'),
    );
    const excluded = new Set(
      (this.configService.get<string>('TRAFFIC_EXCLUDED_GRID_POINTS', '') || '')
        .split(',')
        .map((value) => value.trim())
        .filter(Boolean),
    );
    const unknown = [...excluded].filter(
      (code) => !this.grid.points.some((point) => point.id === code),
    );
    if (unknown.length) throw new Error(`Unknown TRAFFIC_EXCLUDED_GRID_POINTS: ${unknown.join(',')}`);
    this.collectionPoints = this.grid.points.filter((point) => !excluded.has(point.id));
    const endAt = this.configService.get<string>('TRAFFIC_PREFLIGHT_END_AT') || null;
    this.preflightEndAt = endAt ? new Date(endAt) : null;
    if (this.preflightEndAt && !Number.isFinite(this.preflightEndAt.getTime())) {
      throw new Error('TRAFFIC_PREFLIGHT_END_AT must be an ISO-8601 timestamp');
    }
    this.state = {
      enabled: this.enabled,
      running: false,
      intervalMinutes: this.intervalMinutes,
      gridPoints: this.collectionPoints.length,
      excludedGridPoints: [...excluded].sort(),
      preflightEndAt: this.preflightEndAt?.toISOString() ?? null,
      completed: false,
      lastStartedAt: null,
      lastCompletedAt: null,
      lastSuccessfulAt: null,
      lastError: null,
      successfulGridPoints: 0,
      failedGridPoints: 0,
      totalFailures: 0,
      consecutiveFailedCycles: 0,
      rateLimitedCount: 0,
      lastHttpStatus: null,
      lastCycleDurationMs: null,
    };
  }

  onApplicationBootstrap(): void {
    if (!this.enabled) return;
    this.timer = setInterval(() => this.startCycle(), this.intervalMs);
    this.timer.unref();
    this.startCycle();
    this.log('traffic_collector_started', {
      interval_minutes: this.intervalMinutes,
      grid_points: this.collectionPoints.length,
      excluded_grid_points: this.state.excludedGridPoints,
    });
  }

  async onApplicationShutdown(): Promise<void> {
    this.shuttingDown = true;
    if (this.timer) clearInterval(this.timer);
    this.shutdownController.abort();
    await Promise.allSettled(this.cycle ? [this.cycle] : []);
  }

  getHealthState(): TrafficHealthState & { shuttingDown: boolean } {
    return { ...this.state, shuttingDown: this.shuttingDown };
  }

  private startCycle(): void {
    if (this.shuttingDown || this.state.running) return;
    if (this.preflightEndAt && Date.now() >= this.preflightEndAt.getTime()) {
      this.state.completed = true;
      if (this.timer) clearInterval(this.timer);
      this.timer = undefined;
      this.log('traffic_preflight_completed', {
        preflight_end_at: this.preflightEndAt.toISOString(),
      });
      return;
    }
    this.cycle = this.runCycle().finally(() => {
      this.cycle = undefined;
    });
  }

  private async runCycle(): Promise<void> {
    const cycleStartedAt = Date.now();
    this.state.running = true;
    this.state.lastStartedAt = new Date().toISOString();
    this.state.lastError = null;
    let successful = 0;
    let failed = 0;
    try {
      const observedAt = this.roundToSlot(new Date());
      for (let offset = 0; offset < this.collectionPoints.length; offset += this.concurrency) {
        if (this.shuttingDown) break;
        const batch = this.collectionPoints.slice(offset, offset + this.concurrency);
        const settled = await Promise.allSettled(
          batch.map(async (point) => {
            try {
              await this.collectPoint(point, observedAt);
            } catch (error) {
              const status = this.httpStatus(error);
              this.state.lastHttpStatus = status;
              if (status === 429) this.state.rateLimitedCount += 1;
              this.log('traffic_grid_collection_failed', {
                grid_point: point.id,
                http_status: status,
                error_type: this.errorType(error),
              });
              throw error;
            }
          }),
        );
        successful += settled.filter((item) => item.status === 'fulfilled').length;
        failed += settled.filter((item) => item.status === 'rejected').length;
        if (offset + this.concurrency < this.collectionPoints.length && this.batchDelayMs > 0) {
          await this.wait(this.batchDelayMs);
        }
      }
      this.state.successfulGridPoints = successful;
      this.state.failedGridPoints = failed;
      this.state.totalFailures += failed;
      this.state.consecutiveFailedCycles = failed > 0
        ? this.state.consecutiveFailedCycles + 1
        : 0;
      if (failed === 0) this.state.lastHttpStatus = 200;
      this.state.lastCompletedAt = new Date().toISOString();
      if (successful > 0) this.state.lastSuccessfulAt = this.state.lastCompletedAt;
      if (failed > 0) this.state.lastError = `${failed} grid point(s) failed`;
      this.log('traffic_collection_completed', { successful_grid_points: successful, failed_grid_points: failed });
    } catch (error) {
      this.state.lastCompletedAt = new Date().toISOString();
      this.state.lastError = this.errorType(error);
      this.state.totalFailures += this.collectionPoints.length;
      this.state.consecutiveFailedCycles += 1;
      this.log('traffic_collection_failed', { error_type: this.errorType(error) });
    } finally {
      this.state.lastCycleDurationMs = Date.now() - cycleStartedAt;
      this.state.running = false;
    }
  }

  private async collectPoint(point: ResearchGridPointConfig, observedAt: Date): Promise<void> {
    const response = await this.requestWithRetry(point);
    const flow = response.data?.flowSegmentData;
    if (
      !flow ||
      !Number.isFinite(flow.currentSpeed) ||
      !Number.isFinite(flow.freeFlowSpeed) ||
      !Number.isFinite(flow.confidence)
    ) {
      throw new Error('invalid_tomtom_flow_payload');
    }
    const gridPoint = await this.gridPointRepository.findOneBy({ code: point.id });
    if (!gridPoint) throw new Error(`grid_point_not_seeded:${point.id}`);
    const congestionRatio = flow.freeFlowSpeed > 0
      ? Math.max(0, Math.min(1, 1 - flow.currentSpeed / flow.freeFlowSpeed))
      : null;
    await this.trafficRepository.upsert(
      {
        gridPointId: gridPoint.id,
        source: 'tomtom',
        sourceObservedAt: observedAt,
        functionalRoadClass: flow.frc ?? null,
        currentSpeedKph: flow.currentSpeed,
        freeFlowSpeedKph: flow.freeFlowSpeed,
        currentTravelTimeSeconds: flow.currentTravelTime ?? null,
        freeFlowTravelTimeSeconds: flow.freeFlowTravelTime ?? null,
        confidence: flow.confidence,
        congestionRatio,
        openlr: flow.openlr ?? null,
        roadClosure: flow.roadClosure ?? null,
        coordinates: flow.coordinates?.coordinate ?? [],
        rawPayload: response.data,
      },
      ['source', 'gridPointId', 'sourceObservedAt'],
    );
  }

  private async requestWithRetry(point: ResearchGridPointConfig): Promise<any> {
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await this.httpService.axiosRef.get(this.endpoint, {
          params: {
            point: `${point.lat},${point.lon}`,
            unit: 'KMPH',
            openLr: true,
            key: this.apiKey,
          },
          timeout: this.timeoutMs,
          signal: this.shutdownController.signal,
        });
      } catch (error) {
        const status = Number(error?.response?.status);
        const retryable = !Number.isInteger(status) || status === 429 || status >= 500;
        if (this.shuttingDown || !retryable || attempt >= this.maxRetries) throw error;
        const retryAfter = Number(error?.response?.headers?.['retry-after']);
        await this.wait(Number.isFinite(retryAfter) ? Math.max(1000, retryAfter * 1000) : Math.min(1000 * 2 ** attempt, 30000));
      }
    }
  }

  private roundToSlot(value: Date): Date {
    return new Date(Math.floor(value.getTime() / this.intervalMs) * this.intervalMs);
  }

  private integerConfig(key: string, fallback: number, minimum: number, maximum: number): number {
    const raw = this.configService.get<string>(key);
    const value = raw === undefined ? fallback : Number(raw);
    if (!Number.isInteger(value) || value < minimum || value > maximum) {
      throw new Error(`${key} must be an integer between ${minimum} and ${maximum}`);
    }
    return value;
  }

  private wait(milliseconds: number): Promise<void> {
    if (this.shutdownController.signal.aborted) return Promise.resolve();
    return new Promise((resolve) => {
      const finish = () => {
        clearTimeout(timer);
        this.shutdownController.signal.removeEventListener('abort', finish);
        resolve();
      };
      const timer = setTimeout(finish, milliseconds);
      this.shutdownController.signal.addEventListener('abort', finish, { once: true });
    });
  }

  private errorType(error: any): string {
    return String(error?.code || error?.name || error?.message || 'unknown_error');
  }

  private httpStatus(error: any): number | null {
    const status = Number(error?.response?.status);
    return Number.isInteger(status) ? status : null;
  }

  private log(event: string, context: Record<string, unknown>): void {
    this.logger.log(JSON.stringify({ event, timestamp: new Date().toISOString(), ...context }));
  }
}
