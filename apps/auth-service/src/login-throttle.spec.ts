import { INestApplication } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { ThrottlerModule } from '@nestjs/throttler';
import request = require('supertest');
import { AuthServiceController } from './auth-service.controller';
import { AuthServiceService } from './auth-service.service';
import { LOGIN_THROTTLE } from './login-throttle';

describe('auth rate limiting', () => {
  let app: INestApplication;

  beforeEach(async () => {
    const moduleRef = await Test.createTestingModule({
      imports: [ThrottlerModule.forRoot(LOGIN_THROTTLE)],
      controllers: [AuthServiceController],
      providers: [{ provide: AuthServiceService, useValue: {
        login: jest.fn(async () => ({ access_token: 't' })),
        register: jest.fn(async () => ({ user_id: 'u' })),
      } }],
    }).compile();
    app = moduleRef.createNestApplication();
    await app.init();
  });

  afterEach(async () => app.close());

  const login = (email: string) =>
    request(app.getHttpServer()).post('/auth/login').send({ email, password: 'Secret123!' });

  it('allows 5 attempts per account, then answers 429 for that account only', async () => {
    for (let i = 0; i < 5; i += 1) expect((await login('Lan@Example.com')).status).toBe(201);
    expect((await login('lan@example.com ')).status).toBe(429); // same account, normalised
    expect((await login('other@example.com')).status).toBe(201);
  });

  it('caps one IP at 10 attempts per minute across accounts', async () => {
    for (let i = 0; i < 10; i += 1) expect((await login(`user${i}@example.com`)).status).toBe(201);
    expect((await login('fresh@example.com')).status).toBe(429);
  });

  it('limits registrations per account more strictly', async () => {
    const register = () => request(app.getHttpServer()).post('/auth/register')
      .send({ email: 'new@example.com', password: 'Secret123!', full_name: 'Lan' });
    const statuses: number[] = [];
    for (let i = 0; i < 4; i += 1) statuses.push((await register()).status);
    expect(statuses[3]).toBe(429);
  });
});
