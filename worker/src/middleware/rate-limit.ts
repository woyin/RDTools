/**
 * Rate limiting middleware for Hono (Cloudflare Workers).
 *
 * Ported from backend/app/core/rate_limit_middleware.py.
 * Uses in-memory token bucket (no KV writes).
 *
 * Applies rate limits based on URL path patterns.
 * Skips health checks and non-API routes.
 */

import type { Context, Next } from 'hono';
import {
  rateLimiter,
  extractRateLimitKey,
  getRateLimit,
  type RateLimitConfig,
} from '../lib/rate-limit.js';

/** URL path pattern → rate limit profile name. */
const PATH_PATTERNS: Array<{ pattern: RegExp; name: string }> = [
  { pattern: /^\/api\/v1\/auth\/login$/, name: 'auth_login' },
  { pattern: /^\/api\/v1\/auth\/register$/, name: 'auth_register' },
  { pattern: /^\/api\/v1\/ai\//, name: 'ai_requests' },
  { pattern: /^\/api\/v1\/.*search/, name: 'search' },
  { pattern: /^\/api\/v1\/integrations\/webhooks\//, name: 'webhook' },
];

/** Paths that should never be rate-limited. */
const SKIP_PATHS = new Set(['/health', '/health/liveness', '/health/readiness', '/metrics', '/']);

/**
 * Create a rate-limiting middleware for Hono.
 *
 * The middleware automatically maps URL paths to rate limit profiles.
 * For custom endpoint-specific limits, use `createRateLimitGuard()`.
 */
export function rateLimitMiddleware() {
  return async (c: Context, next: Next) => {
    const path = new URL(c.req.url).pathname;

    // Skip non-API and health check paths
    if (!path.startsWith('/api/') || SKIP_PATHS.has(path)) {
      return next();
    }

    // Find matching rate limit profile
    let endpointName = 'api_default';
    for (const { pattern, name } of PATH_PATTERNS) {
      if (pattern.test(path)) {
        endpointName = name;
        break;
      }
    }

    const config = getRateLimit(endpointName);

    // Extract user ID from context if available (set by auth middleware)
    const user = c.get('user') as { id?: string } | undefined;
    const scope = config.scope;
    const key = `${endpointName}:${extractRateLimitKey(c.req.raw, scope, user?.id)}`;

    const result = rateLimiter.check(key, config);

    if (!result.allowed) {
      const now = Math.floor(Date.now() / 1000);
      return c.json(
        { error: '请求过于频繁，请稍后再试' },
        429,
        {
          'Retry-After': String(result.retryAfter),
          'X-RateLimit-Limit': String(result.limit),
          'X-RateLimit-Remaining': '0',
          'X-RateLimit-Reset': String(now + result.retryAfter),
        },
      );
    }

    // Add rate limit headers for successful requests
    const response = await next();
    // Note: Hono doesn't allow modifying response headers after next() easily,
    // so we set them on the response object if it's a Response
    // For simplicity, we skip response headers on success (they're informational only)
    return response;
  };
}

/**
 * Create a specific rate-limit guard for a single endpoint.
 *
 * Usage:
 *   const guard = createRateLimitGuard('ai_requests');
 *   router.post('/expensive-op', guard, handler);
 */
export function createRateLimitGuard(endpointName: string, config?: RateLimitConfig) {
  const cfg = config ?? getRateLimit(endpointName);
  return async (c: Context, next: Next) => {
    const user = c.get('user') as { id?: string } | undefined;
    const key = `${endpointName}:${extractRateLimitKey(c.req.raw, cfg.scope, user?.id)}`;
    const result = rateLimiter.check(key, cfg);

    if (!result.allowed) {
      return c.json(
        { error: '请求过于频繁，请稍后再试' },
        429,
        {
          'Retry-After': String(result.retryAfter),
          'X-RateLimit-Limit': String(result.limit),
          'X-RateLimit-Remaining': '0',
        },
      );
    }

    return next();
  };
}
