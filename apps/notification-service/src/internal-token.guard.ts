import { CanActivate, ExecutionContext, Injectable, Logger, UnauthorizedException } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { secretMatches } from '../../shared/notification-topic';

export const INTERNAL_TOKEN_HEADER = 'x-internal-token';

/**
 * Service-to-service calls (aqi-service -> notification-service) must present
 * INTERNAL_API_TOKEN. Fails closed: if the token is not configured, every call
 * is rejected, so a misconfiguration cannot silently expose the endpoint.
 */
@Injectable()
export class InternalTokenGuard implements CanActivate {
  private readonly logger = new Logger(InternalTokenGuard.name);

  constructor(private readonly config: ConfigService) {}

  canActivate(context: ExecutionContext): boolean {
    const expected = this.config.get<string>('INTERNAL_API_TOKEN');
    if (!expected) {
      this.logger.error('INTERNAL_API_TOKEN is not configured; rejecting internal call');
      throw new UnauthorizedException();
    }
    const request = context.switchToHttp().getRequest();
    if (!secretMatches(request.headers?.[INTERNAL_TOKEN_HEADER], expected)) {
      throw new UnauthorizedException();
    }
    return true;
  }
}
