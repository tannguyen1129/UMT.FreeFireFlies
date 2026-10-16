import {
  Injectable,
  Logger,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from "@nestjs/common";
import { ConfigService } from "@nestjs/config";
import { readFileSync } from "fs";
import nodemailer, { Transporter } from "nodemailer";

const FUTURE_START_MS = Date.parse("2026-10-17T00:00:00Z");
const STARTUP_GRACE_MS = 10 * 60_000;
const STALE_AFTER_MS = 3 * 60_000;

export type ProspectiveIssue =
  | "missing"
  | "stale"
  | "retrying"
  | "degraded"
  | "error"
  | "waiting_after_start";

export interface ProspectiveHealth {
  status?: string;
  checked_at?: string;
  latest_origin?: string;
  origin?: string;
  attempts?: number;
  deadline?: string;
  error_type?: string;
}

export function classifyProspectiveHealth(
  health: ProspectiveHealth | null,
  now = Date.now(),
): ProspectiveIssue | null {
  if (now < FUTURE_START_MS) return null;
  if (!health)
    return now >= FUTURE_START_MS + STARTUP_GRACE_MS ? "missing" : null;
  const checkedAt = Date.parse(health.checked_at || "");
  if (!Number.isFinite(checkedAt) || now - checkedAt > STALE_AFTER_MS)
    return "stale";
  if (health.status === "retrying")
    return Number(health.attempts || 0) >= 5 ? "retrying" : null;
  if (health.status === "degraded") return "degraded";
  if (health.status === "error") return "error";
  if (health.status === "waiting" && now >= FUTURE_START_MS + STARTUP_GRACE_MS)
    return "waiting_after_start";
  return null;
}

export function shouldNotifyProspectiveIssue(
  issue: ProspectiveIssue,
  activeIssue: ProspectiveIssue | null,
  lastAlertAt: number,
  now: number,
  reminderMs: number,
): boolean {
  return issue !== activeIssue || now - lastAlertAt >= reminderMs;
}

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function buildProspectiveEmail(
  issue: ProspectiveIssue | null,
  recovered: boolean,
  health: ProspectiveHealth,
): { subject: string; text: string; html: string } {
  const subject = recovered
    ? "[ĐÃ PHỤC HỒI] Green-AQI prospective forecast hoạt động bình thường"
    : `[DỰ BÁO ${String(issue).toUpperCase()}] Green-AQI cần kiểm tra`;
  const origin = health.latest_origin || health.origin || "N/A";
  const text = [
    recovered
      ? "Pipeline dự báo prospective đã phục hồi."
      : "Pipeline dự báo prospective đang gặp sự cố.",
    `Trạng thái: ${health.status || issue || "ok"}`,
    `Forecast origin: ${origin}`,
    `Lần thử: ${health.attempts ?? "N/A"}`,
    `Hạn retry: ${health.deadline || "N/A"}`,
    `Loại lỗi: ${health.error_type || "N/A"}`,
    "Kiểm tra: docker compose --env-file deploy/.env -f deploy/compose.research.yml logs --tail=200 prospective-forecast",
    "Runbook: docs/runbooks/prospective-forecast-degraded.md",
  ].join("\n");
  const color = recovered ? "#067647" : "#b42318";
  const html = `<html><body style="font-family:Arial,sans-serif"><h2 style="color:${color}">${escapeHtml(subject)}</h2><pre style="white-space:pre-wrap">${escapeHtml(text)}</pre></body></html>`;
  return { subject, text, html };
}

@Injectable()
export class ProspectiveAlertService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly logger = new Logger(ProspectiveAlertService.name);
  private readonly enabled: boolean;
  private readonly healthPath: string;
  private readonly intervalMs: number;
  private readonly reminderMs: number;
  private readonly emailTo: string | null;
  private readonly emailFrom: string | null;
  private readonly mailer: Transporter | null;
  private timer?: NodeJS.Timeout;
  private running = false;
  private activeIssue: ProspectiveIssue | null = null;
  private lastAlertAt = 0;

  constructor(private readonly configService: ConfigService) {
    this.enabled =
      this.configService.get<string>("RESEARCH_ALERT_ENABLED", "false") ===
      "true";
    this.healthPath = this.configService.get<string>(
      "PROSPECTIVE_ALERT_HEALTH_PATH",
      "/forecasts/health.json",
    );
    this.intervalMs =
      Number(
        this.configService.get<string>("RESEARCH_ALERT_INTERVAL_SECONDS", "60"),
      ) * 1000;
    this.reminderMs =
      Number(
        this.configService.get<string>("RESEARCH_ALERT_REMINDER_MINUTES", "60"),
      ) * 60_000;
    this.emailTo =
      this.configService.get<string>("RESEARCH_ALERT_EMAIL_TO") || null;
    this.emailFrom =
      this.configService.get<string>("RESEARCH_ALERT_EMAIL_FROM") || null;
    const host = this.configService.get<string>("RESEARCH_ALERT_SMTP_HOST");
    const user = this.configService.get<string>("RESEARCH_ALERT_SMTP_USER");
    const password = this.configService.get<string>(
      "RESEARCH_ALERT_SMTP_PASSWORD",
    );
    this.mailer =
      this.enabled && this.emailTo && this.emailFrom && host && user && password
        ? nodemailer.createTransport({
            host,
            port: Number(
              this.configService.get<string>("RESEARCH_ALERT_SMTP_PORT", "465"),
            ),
            secure:
              this.configService.get<string>(
                "RESEARCH_ALERT_SMTP_SECURE",
                "true",
              ) === "true",
            auth: { user, pass: password },
          })
        : null;
  }

  onApplicationBootstrap(): void {
    if (!this.enabled || !this.mailer) {
      this.log('log', 'prospective_email_alerts_disabled', {});
      return;
    }
    void this.check();
    this.timer = setInterval(() => void this.check(), this.intervalMs);
    this.timer.unref();
    this.log('log', 'prospective_email_alerts_started', {
      health_path: this.healthPath,
      interval_seconds: this.intervalMs / 1000,
      reminder_minutes: this.reminderMs / 60_000,
    });
  }

  onApplicationShutdown(): void {
    if (this.timer) clearInterval(this.timer);
  }

  async check(): Promise<void> {
    if (this.running || !this.mailer) return;
    this.running = true;
    try {
      const health = this.readHealth();
      const issue = classifyProspectiveHealth(health);
      const now = Date.now();
      if (
        issue &&
        shouldNotifyProspectiveIssue(
          issue,
          this.activeIssue,
          this.lastAlertAt,
          now,
          this.reminderMs,
        )
      ) {
        await this.send(issue, false, health || { status: "missing" });
        this.lastAlertAt = now;
      } else if (!issue && this.activeIssue) {
        await this.send(null, true, health || { status: "ok" });
        this.lastAlertAt = 0;
      }
      this.activeIssue = issue;
    } catch (error) {
      this.log("error", "prospective_alert_check_failed", {
        error_type: this.errorType(error),
      });
    } finally {
      this.running = false;
    }
  }

  private readHealth(): ProspectiveHealth | null {
    try {
      return JSON.parse(readFileSync(this.healthPath, "utf8"));
    } catch (error: any) {
      if (error?.code === "ENOENT") return null;
      throw error;
    }
  }

  private async send(
    issue: ProspectiveIssue | null,
    recovered: boolean,
    health: ProspectiveHealth,
  ): Promise<void> {
    const content = buildProspectiveEmail(issue, recovered, health);
    await this.mailer!.sendMail({
      from: this.emailFrom!,
      to: this.emailTo!,
      ...content,
    });
    this.log("log", "prospective_email_alert_sent", {
      alert_event: recovered ? "recovered" : issue,
      origin: health.latest_origin || health.origin || null,
    });
  }

  private errorType(error: any): string {
    return String(error?.code || error?.name || "unknown_error");
  }

  private log(
    level: "log" | "error",
    event: string,
    context: Record<string, unknown>,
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
