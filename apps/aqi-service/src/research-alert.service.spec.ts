import { ResearchAlertService } from './research-alert.service';

const healthy = {
  status: 'ok',
  checkedAt: '2026-09-16T00:00:00.000Z',
  dependencies: {
    postgresql: { status: 'ok', error: null },
    mongodb: { status: 'ok', error: null },
    orionLd: { status: 'ok', error: null },
  },
  collector: {
    enabled: true,
    shuttingDown: false,
    airQuality: {
      lastSuccessfulAt: '2026-09-16T00:00:00.000Z',
      failedGridPoints: 0,
    },
    weather: {
      lastSuccessfulAt: '2026-09-16T00:00:00.000Z',
      failedGridPoints: 0,
    },
  },
  data: {
    staleGridPoints: { airQuality: 0, weather: 0 },
    missingGridPoints: { airQuality: 0, weather: 0 },
    duplicateGroups: 0,
  },
};

describe('ResearchAlertService', () => {
  const makeService = (statuses: any[], format = 'generic') => {
    const inspect = jest.fn();
    for (const status of statuses) inspect.mockResolvedValueOnce(status);
    const post = jest.fn().mockResolvedValue({ status: 204 });
    const values: Record<string, string> = {
      RESEARCH_ALERT_ENABLED: 'true',
      RESEARCH_ALERT_WEBHOOK_URL: 'https://alerts.example.test/hook',
      RESEARCH_ALERT_WEBHOOK_FORMAT: format,
      RESEARCH_ALERT_INTERVAL_SECONDS: '60',
      RESEARCH_ALERT_REMINDER_MINUTES: '60',
    };
    const config = {
      get: jest.fn((key: string, fallback?: string) => values[key] ?? fallback),
    };
    return {
      service: new ResearchAlertService(
        { inspect } as any,
        { axiosRef: { post } } as any,
        config as any,
      ),
      post,
    };
  };

  it('deduplicates degraded alerts and sends a recovery', async () => {
    const degraded = {
      ...healthy,
      status: 'degraded',
      data: { ...healthy.data, staleGridPoints: { airQuality: 2, weather: 0 } },
    };
    const { service, post } = makeService([degraded, degraded, healthy]);

    await service.check();
    await service.check();
    await service.check();

    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls[0][1]).toMatchObject({
      event: 'research_degraded',
      severity: 'critical',
      reasons: ['air_quality:stale_grid_points=2'],
    });
    expect(post.mock.calls[1][1]).toMatchObject({
      event: 'research_recovered',
      severity: 'info',
    });
  });

  it('uses a Discord-compatible payload when configured', async () => {
    const { service, post } = makeService(
      [{ ...healthy, status: 'degraded' }],
      'discord',
    );
    await service.check();
    expect(post.mock.calls[0][1]).toEqual({
      content: expect.stringContaining('DEGRADED'),
    });
  });

  it('requires a webhook when alerts are enabled', () => {
    const config = {
      get: jest.fn((key: string, fallback?: string) =>
        key === 'RESEARCH_ALERT_ENABLED' ? 'true' : fallback,
      ),
    };
    expect(
      () => new ResearchAlertService({} as any, {} as any, config as any),
    ).toThrow('A webhook or complete SMTP configuration is required');
  });

  it('sends a clear Vietnamese email with incident details', async () => {
    const degraded = {
      ...healthy,
      status: 'degraded',
      data: {
        ...healthy.data,
        accumulation: {
          commonCoverageDays: 30.33,
          targetDays: 60,
          progressPercent: 50.55,
        },
        staleGridPoints: { airQuality: 2, weather: 0 },
      },
    };
    const { service } = makeService([degraded]);
    const sendMail = jest.fn().mockResolvedValue({ messageId: 'test' });
    (service as any).webhookUrl = null;
    (service as any).mailer = { sendMail };
    (service as any).emailFrom = 'Green-AQI <sender@example.test>';
    (service as any).emailTo = 'tandtnt15@gmail.com';

    await service.check();

    expect(sendMail).toHaveBeenCalledWith(
      expect.objectContaining({
        to: 'tandtnt15@gmail.com',
        subject: expect.stringContaining('[KHẨN CẤP]'),
        text: expect.stringContaining(
          '2 điểm lưới air_quality không có dữ liệu mới đúng hạn.',
        ),
        html: expect.stringContaining('Tiến độ dữ liệu'),
      }),
    );
  });

  it('sends an M5.3 milestone email only when readiness changes to true', async () => {
    const pending = {
      ...healthy,
      data: {
        ...healthy.data,
        accumulation: {
          commonCoverageDays: 60,
          targetDays: 90,
          progressPercent: 66.67,
          readyForTargetDataset: false,
        },
      },
    };
    const ready = {
      ...pending,
      data: {
        ...pending.data,
        accumulation: {
          ...pending.data.accumulation,
          commonCoverageDays: 90,
          progressPercent: 100,
          readyForTargetDataset: true,
        },
      },
    };
    const { service } = makeService([pending, ready, ready]);
    const sendMail = jest.fn().mockResolvedValue({ messageId: 'milestone' });
    (service as any).webhookUrl = null;
    (service as any).mailer = { sendMail };
    (service as any).emailFrom = 'Green-AQI <sender@example.test>';
    (service as any).emailTo = 'tandtnt15@gmail.com';

    await service.check();
    await service.check();
    await service.check();

    expect(sendMail).toHaveBeenCalledTimes(1);
    expect(sendMail).toHaveBeenCalledWith(
      expect.objectContaining({
        subject: expect.stringContaining('[M5.3 HOÀN TẤT]'),
        text: expect.stringContaining('green-aqi-v3'),
      }),
    );
  });
});
