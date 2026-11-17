import { createHmac, timingSafeEqual, createHash } from 'crypto';

/**
 * FCM topic for one user's private notifications. FCM topics can be subscribed
 * to by any client that knows the name, so the name must not be guessable from
 * the user ID: it is an HMAC of the ID under FCM_TOPIC_SECRET. The app gets its
 * own topic from GET /users/me (notification_topic) and subscribes to it.
 */
export function userNotificationTopic(userId: string, secret: string): string {
  if (!secret) throw new Error('FCM_TOPIC_SECRET is not configured');
  const digest = createHmac('sha256', secret).update(`user-topic:${userId}`).digest('base64url');
  return `user_${digest.slice(0, 32)}`;
}

/** Constant-time comparison of a presented secret with the configured one. */
export function secretMatches(presented: string | undefined, expected: string | undefined): boolean {
  if (!presented || !expected) return false;
  const a = createHash('sha256').update(presented).digest();
  const b = createHash('sha256').update(expected).digest();
  return timingSafeEqual(a, b);
}
