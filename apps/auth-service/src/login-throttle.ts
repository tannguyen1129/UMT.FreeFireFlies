import { ThrottlerModuleOptions } from '@nestjs/throttler';

const MINUTE = 60_000;

/** Account key for throttling: the normalised e-mail in the request body (falls back to the IP). */
export function accountTracker(req: Record<string, any>): string {
  const email = typeof req.body?.email === 'string' ? req.body.email.trim().toLowerCase() : '';
  return email ? `account:${email}` : `ip:${req.ip}`;
}

/**
 * Brute-force limits for /auth/login and /auth/register (in-memory, per instance):
 *  - ip: 10 requests per minute per client IP (gateway forwards X-Forwarded-For);
 *  - account: 5 attempts per 15 minutes per e-mail, whatever the IP.
 * Requests over a limit get HTTP 429.
 */
export const LOGIN_THROTTLE: ThrottlerModuleOptions = {
  throttlers: [
    { name: 'ip', ttl: MINUTE, limit: 10 },
    { name: 'account', ttl: 15 * MINUTE, limit: 5, getTracker: accountTracker },
  ],
  errorMessage: 'Quá nhiều lần thử. Vui lòng thử lại sau ít phút.',
};

/** Stricter limits for account creation. */
export const REGISTER_LIMITS = {
  ip: { limit: 5, ttl: 60 * MINUTE },
  account: { limit: 3, ttl: 60 * MINUTE },
};
