import {
  Injectable,
  Logger,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { HttpService } from '@nestjs/axios';
import { ConfigService } from '@nestjs/config';
import nodemailer, { Transporter } from 'nodemailer';
import { ResearchHealthService } from './research-health.service';

type AlertFormat = 'generic' | 'slack' | 'discord';

@Injectable()
export class ResearchAlertService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly logger = new Logger(ResearchAlertService.name);
  private readonly enabled: boolean;
  private readonly webhookUrl: string | null;
  private readonly emailTo: string | null;
  private readonly emailFrom: string | null;
  private readonly mailer: Transporter | null;
  private readonly format: AlertFormat;
  private readonly intervalMs: number;
  private readonly reminderMs: number;
  private readonly requestTimeoutMs: number;
  private timer?: NodeJS.Timeout;
  private running = false;
  private degraded = false;
  private accumulationReady: boolean | null = null;
  private lastAlertAt = 0;

  constructor(
    private readonly healthService: ResearchHealthService,
    private readonly httpService: HttpService,
    private readonly configService: ConfigService,
  ) {
    this.enabled =
      this.configService.get<string>('RESEARCH_ALERT_ENABLED', 'false') ===
      'true';
    this.webhookUrl =
      this.configService.get<string>('RESEARCH_ALERT_WEBHOOK_URL') || null;
    this.emailTo =
      this.configService.get<string>('RESEARCH_ALERT_EMAIL_TO') || null;
    this.emailFrom =
      this.configService.get<string>('RESEARCH_ALERT_EMAIL_FROM') || null;
    this.format = this.enumConfig('RESEARCH_ALERT_WEBHOOK_FORMAT', 'generic', [
      'generic',
      'slack',
      'discord',
    ]);
    this.intervalMs =
      this.integerConfig('RESEARCH_ALERT_INTERVAL_SECONDS', 60, 30, 3600) *
      1000;
    this.reminderMs =
      this.integerConfig('RESEARCH_ALERT_REMINDER_MINUTES', 60, 5, 1440) *
      60_000;
    this.requestTimeoutMs = this.integerConfig(
      'RESEARCH_ALERT_REQUEST_TIMEOUT_MS',
      10_000,
      1000,
      60_000,
    );
    this.mailer = this.createMailer();
    if (this.enabled && !this.webhookUrl && !this.mailer)
      throw new Error(
        'A webhook or complete SMTP configuration is required when alerts are enabled',
      );
  }

  onApplicationBootstrap(): void {
    if (!this.enabled) {
      this.log('log', 'research_alerts_disabled', {});
      return;
    }
    this.timer = setInterval(() => void this.check(), this.intervalMs);
    this.timer.unref();
    this.log('log', 'research_alerts_started', {
      interval_seconds: this.intervalMs / 1000,
      reminder_minutes: this.reminderMs / 60_000,
      webhook_format: this.format,
      email_enabled: Boolean(this.mailer),
    });
  }

  onApplicationShutdown(): void {
    if (this.timer) clearInterval(this.timer);
  }

  async check(): Promise<void> {
    if (!this.enabled || this.running) return;
    this.running = true;
    try {
      const health = await this.healthService.inspect();
      const now = Date.now();
      const ready = Boolean(health.data?.accumulation?.readyForTargetDataset);
      if (this.accumulationReady === false && ready && health.status === 'ok') {
        await this.send('accumulation_ready', health);
      }
      this.accumulationReady = ready;
      if (health.status === 'degraded') {
        if (!this.degraded || now - this.lastAlertAt >= this.reminderMs) {
          await this.send('degraded', health);
          this.lastAlertAt = now;
        }
        this.degraded = true;
      } else if (this.degraded) {
        await this.send('recovered', health);
        this.degraded = false;
        this.lastAlertAt = 0;
      }
    } catch (error) {
      this.log('error', 'research_alert_check_failed', {
        error_type: this.errorType(error),
      });
    } finally {
      this.running = false;
    }
  }

  private async send(
    event: 'degraded' | 'recovered' | 'accumulation_ready',
    health: any,
  ): Promise<void> {
    const reasons = this.reasons(health);
    const title =
      event === 'degraded'
        ? 'Green-AQI research DEGRADED'
        : event === 'recovered'
          ? 'Green-AQI research RECOVERED'
          : 'Green-AQI M5.3 DATASET READY';
    const text = [
      title,
      `Checked: ${health.checkedAt}`,
      `Reasons: ${reasons.length ? reasons.join(', ') : 'all checks healthy'}`,
      'Runbook: ./deploy/scripts/healthcheck.sh && docker compose --env-file deploy/.env -f deploy/compose.research.yml logs --tail=200 collector',
    ].join('\n');
    const generic = {
      event: `research_${event}`,
      severity: event === 'degraded' ? 'critical' : 'info',
      title,
      text,
      checked_at: health.checkedAt,
      reasons,
      health,
    };
    const payload =
      this.format === 'slack'
        ? { text }
        : this.format === 'discord'
          ? { content: text.slice(0, 2000) }
          : generic;
    try {
      const deliveries: Promise<unknown>[] = [];
      if (this.webhookUrl) {
        deliveries.push(
          this.httpService.axiosRef.post(this.webhookUrl, payload, {
            timeout: this.requestTimeoutMs,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      if (this.mailer) deliveries.push(this.sendEmail(event, health, reasons));
      await Promise.all(deliveries);
      this.log('log', 'research_alert_sent', { alert_event: event, reasons });
    } catch (error) {
      this.log('error', 'research_alert_delivery_failed', {
        alert_event: event,
        error_type: this.errorType(error),
        http_status: this.httpStatus(error),
      });
      throw error;
    }
  }

  private createMailer(): Transporter | null {
    const host = this.configService.get<string>('RESEARCH_ALERT_SMTP_HOST');
    const user = this.configService.get<string>('RESEARCH_ALERT_SMTP_USER');
    const password = this.configService.get<string>(
      'RESEARCH_ALERT_SMTP_PASSWORD',
    );
    if (!this.emailTo && !host && !user && !password && !this.emailFrom)
      return null;
    if (!this.emailTo || !this.emailFrom || !host || !user || !password) {
      if (this.enabled)
        throw new Error(
          'Email alerts require EMAIL_TO, EMAIL_FROM and complete SMTP configuration',
        );
      return null;
    }
    const port = this.integerConfig('RESEARCH_ALERT_SMTP_PORT', 465, 1, 65535);
    const secure =
      this.configService.get<string>('RESEARCH_ALERT_SMTP_SECURE', 'true') ===
      'true';
    return nodemailer.createTransport({
      host,
      port,
      secure,
      auth: { user, pass: password },
      connectionTimeout: this.requestTimeoutMs,
      socketTimeout: this.requestTimeoutMs,
    });
  }

  private async sendEmail(
    event: 'degraded' | 'recovered' | 'accumulation_ready',
    health: any,
    reasons: string[],
  ): Promise<void> {
    const degraded = event === 'degraded';
    const milestone = event === 'accumulation_ready';
    const subject = degraded
      ? '[KHẨN CẤP] Green-AQI đang gặp sự cố thu thập dữ liệu'
      : milestone
        ? '[M5.3 HOÀN TẤT] Green-AQI đã tích lũy đủ dữ liệu mục tiêu'
        : '[ĐÃ PHỤC HỒI] Green-AQI đã hoạt động bình thường';
    const issueLines = this.describeReasons(reasons);
    const accumulation = health.data?.accumulation;
    const plain = [
      degraded
        ? 'Hệ thống Green-AQI cần được kiểm tra.'
        : milestone
          ? 'Green-AQI đã tích lũy đủ dữ liệu cho mốc M5.3.'
          : 'Hệ thống Green-AQI đã phục hồi.',
      '',
      `Thời điểm kiểm tra: ${health.checkedAt}`,
      `Trạng thái: ${degraded ? 'DEGRADED - Có sự cố' : milestone ? 'READY - Đủ dữ liệu mục tiêu' : 'OK - Hoạt động bình thường'}`,
      '',
      'Vấn đề ghi nhận:',
      ...(issueLines.length
        ? issueLines.map((line) => `- ${line}`)
        : ['- Không còn lỗi đang hoạt động.']),
      '',
      `Tiến độ dữ liệu M5.2: ${accumulation?.commonCoverageDays ?? 'N/A'}/${accumulation?.targetDays ?? 60} ngày (${accumulation?.progressPercent ?? 'N/A'}%)`,
      '',
      'Cách kiểm tra trên máy chủ:',
      '1. Chạy: ./deploy/scripts/healthcheck.sh',
      '2. Xem log: docker compose --env-file deploy/.env -f deploy/compose.research.yml logs --tail=200 collector',
      milestone
        ? 'Bước tiếp theo: đóng băng green-aqi-v3 và chạy rolling-origin evaluation đã đăng ký trước.'
        : degraded
          ? '3. Sau khi xử lý, chờ email ĐÃ PHỤC HỒI để xác nhận.'
          : 'Hệ thống sẽ tiếp tục được giám sát tự động.',
    ].join('\n');
    const list = (
      issueLines.length ? issueLines : ['Không còn lỗi đang hoạt động.']
    )
      .map((line) => `<li>${this.escapeHtml(line)}</li>`)
      .join('');
    const color = degraded ? '#b42318' : milestone ? '#175cd3' : '#067647';
    const html = `<!doctype html><html><body style="font-family:Arial,sans-serif;color:#172b4d;line-height:1.5"><div style="max-width:680px;margin:auto;border:1px solid #d0d5dd;border-radius:8px;overflow:hidden"><div style="background:${color};color:white;padding:18px 24px"><h2 style="margin:0">${this.escapeHtml(subject.replace(/^\[[^\]]+\]\s*/, ''))}</h2></div><div style="padding:24px"><p><strong>Trạng thái:</strong> ${degraded ? 'Có sự cố cần xử lý' : milestone ? 'Đã đủ dữ liệu mục tiêu' : 'Đã hoạt động bình thường'}</p><p><strong>Thời điểm kiểm tra:</strong> ${this.escapeHtml(health.checkedAt)}</p><h3>Thông tin ghi nhận</h3><ul>${list}</ul><p><strong>Tiến độ dữ liệu:</strong> ${accumulation?.commonCoverageDays ?? 'N/A'}/${accumulation?.targetDays ?? 90} ngày (${accumulation?.progressPercent ?? 'N/A'}%)</p><h3>Cách kiểm tra</h3><ol><li>Chạy <code>./deploy/scripts/healthcheck.sh</code></li><li>Xem log collector bằng Docker Compose với <code>--tail=200</code>.</li>${degraded ? '<li>Xử lý nguyên nhân và chờ email xác nhận phục hồi.</li>' : milestone ? '<li>Đóng băng green-aqi-v3 và chạy evaluation đã đăng ký trước.</li>' : ''}</ol><p style="color:#667085">Email tự động từ hệ thống giám sát Green-AQI.</p></div></div></body></html>`;
    await this.mailer!.sendMail({
      from: this.emailFrom!,
      to: this.emailTo!,
      subject,
      text: plain,
      html,
    });
  }

  private describeReasons(reasons: string[]): string[] {
    return reasons.map((reason) => {
      if (reason.startsWith('postgresql:'))
        return `Không kết nối được PostgreSQL (${reason.split(':')[1]}).`;
      if (reason.startsWith('mongodb:'))
        return `Không kết nối được MongoDB (${reason.split(':')[1]}).`;
      if (reason.startsWith('orionLd:'))
        return `Không kết nối được Orion-LD (${reason.split(':')[1]}).`;
      if (reason === 'collector:disabled') return 'Collector đang bị tắt.';
      if (reason === 'collector:shutting_down') return 'Collector đang dừng.';
      if (reason.includes(':never_succeeded'))
        return `${reason.split(':')[0]} chưa có lần thu thập thành công nào.`;
      if (reason.includes(':failed_grid_points=')) {
        const [source, count] = reason.split(':failed_grid_points=');
        return `${source} thất bại tại ${count} điểm lưới trong chu kỳ gần nhất.`;
      }
      if (reason.includes(':stale_grid_points=')) {
        const [source, count] = reason.split(':stale_grid_points=');
        return `${count} điểm lưới ${source} không có dữ liệu mới đúng hạn.`;
      }
      if (reason.includes(':missing_grid_points=')) {
        const [source, count] = reason.split(':missing_grid_points=');
        return `${count} điểm lưới ${source} chưa từng có dữ liệu.`;
      }
      if (reason.startsWith('data:duplicate_groups='))
        return `Phát hiện ${reason.split('=')[1]} nhóm dữ liệu trùng lặp.`;
      if (reason === 'data:unavailable')
        return 'Không đọc được chỉ số chất lượng dữ liệu.';
      return reason;
    });
  }

  private escapeHtml(value: unknown): string {
    return String(value)
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  private reasons(health: any): string[] {
    const reasons: string[] = [];
    for (const [name, dependency] of Object.entries<any>(
      health.dependencies || {},
    )) {
      if (dependency?.status !== 'ok')
        reasons.push(`${name}:${dependency?.error || 'error'}`);
    }
    const data = health.data;
    if (!health.collector?.enabled) reasons.push('collector:disabled');
    if (health.collector?.shuttingDown) reasons.push('collector:shutting_down');
    for (const source of ['airQuality', 'weather']) {
      const state = health.collector?.[source];
      if (!state?.lastSuccessfulAt) reasons.push(`${source}:never_succeeded`);
      if (state?.failedGridPoints > 0)
        reasons.push(`${source}:failed_grid_points=${state.failedGridPoints}`);
    }
    if (health.trafficCollector?.enabled) {
      if (!health.trafficCollector.lastSuccessfulAt)
        reasons.push('traffic:never_succeeded');
      if (health.trafficCollector.failedGridPoints > 0)
        reasons.push(
          `traffic:failed_grid_points=${health.trafficCollector.failedGridPoints}`,
        );
      if (health.trafficCollector.lastHttpStatus === 429)
        reasons.push('traffic:tomtom_quota_or_rate_limit_429');
      if (health.trafficCollector.consecutiveFailedCycles > 0)
        reasons.push(
          `traffic:consecutive_failed_cycles=${health.trafficCollector.consecutiveFailedCycles}`,
        );
      if (health.trafficCollector.shuttingDown)
        reasons.push('traffic:shutting_down');
    }
    if (!data) reasons.push('data:unavailable');
    if (data?.staleGridPoints?.airQuality > 0)
      reasons.push(
        `air_quality:stale_grid_points=${data.staleGridPoints.airQuality}`,
      );
    if (data?.staleGridPoints?.weather > 0)
      reasons.push(`weather:stale_grid_points=${data.staleGridPoints.weather}`);
    if (
      health.trafficCollector?.enabled &&
      data?.staleGridPoints?.traffic > 0
    )
      reasons.push(`traffic:stale_grid_points=${data.staleGridPoints.traffic}`);
    if (data?.missingGridPoints?.airQuality > 0)
      reasons.push(
        `air_quality:missing_grid_points=${data.missingGridPoints.airQuality}`,
      );
    if (data?.missingGridPoints?.weather > 0)
      reasons.push(
        `weather:missing_grid_points=${data.missingGridPoints.weather}`,
      );
    if (
      health.trafficCollector?.enabled &&
      data?.missingGridPoints?.traffic > 0
    )
      reasons.push(
        `traffic:missing_grid_points=${data.missingGridPoints.traffic}`,
      );
    if (
      health.trafficCollector?.enabled &&
      data?.trafficQuality?.lowConfidenceGridPoints > 0
    )
      reasons.push(
        `traffic:low_confidence_grid_points=${data.trafficQuality.lowConfidenceGridPoints}`,
      );
    if (
      health.trafficCollector?.enabled &&
      data?.trafficQuality?.incompleteGridPoints > 0
    )
      reasons.push(
        `traffic:incomplete_grid_points=${data.trafficQuality.incompleteGridPoints}`,
      );
    if (data?.duplicateGroups > 0)
      reasons.push(`data:duplicate_groups=${data.duplicateGroups}`);
    return reasons;
  }

  private enumConfig<T extends string>(
    key: string,
    fallback: T,
    allowed: readonly T[],
  ): T {
    const value = this.configService.get<string>(key, fallback) as T;
    if (!allowed.includes(value))
      throw new Error(`${key} must be one of: ${allowed.join(', ')}`);
    return value;
  }

  private integerConfig(
    key: string,
    fallback: number,
    minimum: number,
    maximum: number,
  ): number {
    const raw = this.configService.get<string>(key);
    const value = raw === undefined ? fallback : Number(raw);
    if (!Number.isInteger(value) || value < minimum || value > maximum) {
      throw new Error(
        `${key} must be an integer between ${minimum} and ${maximum}`,
      );
    }
    return value;
  }

  private httpStatus(error: any): number | null {
    const status = Number(error?.response?.status);
    return Number.isInteger(status) ? status : null;
  }

  private errorType(error: any): string {
    return String(
      error?.code || error?.name || error?.message || 'unknown_error',
    );
  }

  private log(
    level: 'log' | 'error',
    event: string,
    context: Record<string, any>,
  ): void {
    this.logger[level](
      JSON.stringify({
        event,
        timestamp: new Date().toISOString(),
        ...context,
      }),
    );
  }
}
