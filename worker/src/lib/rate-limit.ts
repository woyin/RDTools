/**
 * In-memory token bucket rate limiter for Cloudflare Workers.
 *
 * Ported from backend/app/core/rate_limiter.py.
 * Uses a global Map instead of KV to avoid KV write costs.
 * The Map lives in the Worker's isolate and is shared across requests
 * on the same isolate instance. State is lost on isolate restart,
 * which is acceptable for rate limiting (brief reset, not data loss).
 *
 * KV savings: ~10,000 writes/day → 0 writes/day
 */

interface TokenBucket {
  tokens: number;
  capacity: number;
  refillRate: number; // tokens per second
  lastRefill: number; // monotonic timestamp (Date.now)
}

/** Rate limit configuration profiles. */
export interface RateLimitConfig {
  maxRequests: number;
  windowSeconds: number;
  scope: 'ip' | 'user';
}

/** Predefined rate limit profiles matching the Python backend. */
export const RATE_LIMITS: Record<string, RateLimitConfig> = {
  auth_login:     { maxRequests: 10,  windowSeconds: 300,  scope: 'ip' },
  auth_register:  { maxRequests: 5,   windowSeconds: 3600, scope: 'ip' },
  ai_requests:    { maxRequests: 30,  windowSeconds: 60,   scope: 'user' },
  api_default:    { maxRequests: 120, windowSeconds: 60,   scope: 'ip' },
  search:         { maxRequests: 30,  windowSeconds: 60,   scope: 'user' },
  webhook:        { maxRequests: 60,  windowSeconds: 60,   scope: 'ip' },
};

export function getRateLimit(endpoint: string): RateLimitConfig {
  return RATE_LIMITS[endpoint] ?? RATE_LIMITS.api_default;
}

/**
 * Global in-memory rate limiter.
 *
 * Uses a single Map shared across all requests handled by this Worker isolate.
 * Automatically cleans up stale buckets every 5 minutes.
 */
class RateLimiter {
  private buckets = new Map<string, TokenBucket>();
  private lastCleanup = Date.now();
  private readonly CLEANUP_INTERVAL_MS = 300_000; // 5 minutes
  private readonly STALE_THRESHOLD_MS = 600_000;  // 10 minutes

  /**
   * Check if a request is allowed under the rate limit.
   * Returns { allowed, retryAfter, limit, remaining }
   */
  check(
    key: string,
    config: RateLimitConfig,
  ): { allowed: boolean; retryAfter: number; limit: number; remaining: number } {
    const now = Date.now();
    const refillRate = config.maxRequests / config.windowSeconds;

    // Periodic cleanup of stale buckets
    if (now - this.lastCleanup > this.CLEANUP_INTERVAL_MS) {
      this.cleanupStale(now);
      this.lastCleanup = now;
    }

    let bucket = this.buckets.get(key);
    if (!bucket) {
      bucket = {
        tokens: config.maxRequests,
        capacity: config.maxRequests,
        refillRate,
        lastRefill: now,
      };
      this.buckets.set(key, bucket);
    }

    // Refill tokens based on elapsed time
    const elapsed = (now - bucket.lastRefill) / 1000; // seconds
    bucket.tokens = Math.min(bucket.capacity, bucket.tokens + elapsed * bucket.refillRate);
    bucket.lastRefill = now;

    if (bucket.tokens >= 1) {
      bucket.tokens -= 1;
      return {
        allowed: true,
        retryAfter: 0,
        limit: config.maxRequests,
        remaining: Math.floor(bucket.tokens),
      };
    }

    // Not enough tokens
    const retryAfter = Math.ceil((1 - bucket.tokens) / bucket.refillRate);
    return {
      allowed: false,
      retryAfter,
      limit: config.maxRequests,
      remaining: 0,
    };
  }

  /** Remove buckets that haven't been touched in STALE_THRESHOLD_MS. */
  private cleanupStale(now: number): void {
    for (const [key, bucket] of this.buckets) {
      if (now - bucket.lastRefill > this.STALE_THRESHOLD_MS) {
        this.buckets.delete(key);
      }
    }
  }

  /** Get the current number of tracked buckets (for debugging). */
  get size(): number {
    return this.buckets.size;
  }

  /** Reset all buckets (for testing). */
  reset(): void {
    this.buckets.clear();
  }
}

/** Singleton rate limiter instance, shared across all requests in this isolate. */
export const rateLimiter = new RateLimiter();

/**
 * Extract rate-limit key from request context.
 *
 * For 'ip' scope: uses CF-Connecting-IP header or falls back to a hash.
 * For 'user' scope: uses the Authorization token prefix.
 */
function userRateLimitKey(request: Request, userId?: string): string | null {
  if (userId) return `user:${userId}`;
  // Fall back to token prefix if no user ID available
  const auth = request.headers.get('Authorization') ?? '';
  if (auth.startsWith('Bearer ')) return `token:${auth.slice(7, 40)}`;
  return null;
}

export function extractRateLimitKey(
  request: Request,
  scope: 'ip' | 'user',
  userId?: string,
): string {
  if (scope === 'user') {
    const key = userRateLimitKey(request, userId);
    if (key) return key;
  }
  // IP-based key
  const ip = request.headers.get('CF-Connecting-IP')
    ?? request.headers.get('X-Forwarded-For')?.split(',')[0]?.trim()
    ?? 'unknown';
  return `ip:${ip}`;
}
