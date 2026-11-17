import { INestApplication } from '@nestjs/common';
import { ConfigModule } from '@nestjs/config';
import { Test } from '@nestjs/testing';
import request = require('supertest');
import { secretMatches, userNotificationTopic } from '../../shared/notification-topic';
import { NotificationServiceController } from './notification-service.controller';
import { NotificationServiceService } from './notification-service.service';

const USER = '3f1c2d9e-8b7a-4c5d-9e0f-1a2b3c4d5e6f';

async function app(token?: string): Promise<{ app: INestApplication; send: jest.Mock }> {
  const send = jest.fn(async () => undefined);
  const moduleRef = await Test.createTestingModule({
    imports: [ConfigModule.forRoot({ ignoreEnvFile: true, load: [() => (token ? { INTERNAL_API_TOKEN: token } : {})] })],
    controllers: [NotificationServiceController],
    providers: [{ provide: NotificationServiceService, useValue: { sendIncidentNotification: send } }],
  }).compile();
  const instance = moduleRef.createNestApplication();
  await instance.init();
  return { app: instance, send };
}

describe('POST /notify-incident', () => {
  const body = { userId: USER, status: 'resolved', description: 'x' };

  it('rejects calls without the internal token', async () => {
    const { app: a, send } = await app('s3cret');
    expect((await request(a.getHttpServer()).post('/notify-incident').send(body)).status).toBe(401);
    expect((await request(a.getHttpServer()).post('/notify-incident').set('X-Internal-Token', 'wrong').send(body)).status).toBe(401);
    expect(send).not.toHaveBeenCalled();
    await a.close();
  });

  it('fails closed when no token is configured', async () => {
    const { app: a } = await app(undefined);
    expect((await request(a.getHttpServer()).post('/notify-incident').set('X-Internal-Token', '').send(body)).status).toBe(401);
    await a.close();
  });

  it('accepts the configured token and validates the body', async () => {
    const { app: a, send } = await app('s3cret');
    const ok = await request(a.getHttpServer()).post('/notify-incident').set('X-Internal-Token', 's3cret').send(body);
    expect(ok.status).toBe(200);
    expect(send).toHaveBeenCalledWith(USER, 'resolved', 'x');
    const bad = await request(a.getHttpServer()).post('/notify-incident').set('X-Internal-Token', 's3cret').send({ ...body, userId: 'x' });
    expect(bad.status).toBe(400);
    await a.close();
  });
});

describe('private FCM topics', () => {
  it('are stable, per user, secret-dependent and not derived from the visible id', () => {
    const topic = userNotificationTopic(USER, 'k1');
    expect(topic).toBe(userNotificationTopic(USER, 'k1'));
    expect(topic).not.toBe(userNotificationTopic(USER, 'k2'));
    expect(topic).not.toBe(userNotificationTopic('another-user', 'k1'));
    expect(topic).not.toContain(USER);
    expect(topic).toMatch(/^[a-zA-Z0-9\-_.~%]{1,900}$/); // FCM topic name rule
  });

  it('require a secret', () => {
    expect(() => userNotificationTopic(USER, '')).toThrow('FCM_TOPIC_SECRET');
  });

  it('compares secrets safely', () => {
    expect(secretMatches('a', 'a')).toBe(true);
    expect(secretMatches('a', 'b')).toBe(false);
    expect(secretMatches(undefined, 'a')).toBe(false);
    expect(secretMatches('a', undefined)).toBe(false);
  });
});
