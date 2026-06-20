/**
 * Cache API utility for Cloudflare Workers.
 *
 * Uses the Cloudflare Cache API (`caches.default` and `caches.open()`)
 * which is completely free with no read/write limits.
 * This replaces KV-based caching to stay within the free tier.
 *
 * KV savings: ~3,000 writes/day → 0 writes/day (for AI caching)
 * D1 savings: ~40,000 reads/day → 0 reads/day (for auth user caching)
 *
 * Two cache namespaces:
 *  - `caches.default` — CDN cache, respects Cache-Control headers
 *  - `caches.open('app')` — Custom cache, full control over TTL
 *
 * Note: Cache API is eventually consistent and may be evicted under
 * storage pressure. It's suitable for performance caching, not for
 * authoritative data.
 */

/** Internal cache namespace for app-level caching. */
const CACHE_NAMESPACE = 'rdtools-app';

/**
 * Get a cached value or compute and cache it.
 *
 * @param key - Unique cache key (e.g., "user:abc123", "ai:clarify:hash")
 * @param ttlSeconds - Time-to-live in seconds
 * @param fetcher - Async function to compute the value if not cached
 * @returns The cached or freshly computed value
 */
export async function cached<T>(
  key: string,
  ttlSeconds: number,
  fetcher: () => Promise<T>,
): Promise<T> {
  const cache = await caches.open(CACHE_NAMESPACE);
  const url = `https://cache.internal/${encodeURIComponent(key)}`;
  const request = new Request(url);

  // Try to read from cache
  const cachedResponse = await cache.match(request);
  if (cachedResponse) {
    try {
      const data = (await cachedResponse.json()) as T;
      return data;
    } catch {
      // Cache entry is corrupt, fall through to recompute
    }
  }

  // Compute the value
  const data = await fetcher();

  // Store in cache with TTL
  // Use waitUntil pattern: don't block the response on cache write
  const response = new Response(JSON.stringify(data), {
    headers: {
      'Content-Type': 'application/json',
      'Cache-Control': `max-age=${ttlSeconds}`,
    },
  });

  // Non-blocking cache put (fire and forget)
  // In Workers, ctx.waitUntil() would be ideal, but we use a detached promise
  cache.put(request, response.clone()).catch(() => {
    // Silently ignore cache write failures
  });

  return data;
}

/**
 * Invalidate a specific cache entry.
 */
export async function invalidateCache(key: string): Promise<void> {
  const cache = await caches.open(CACHE_NAMESPACE);
  const url = `https://cache.internal/${encodeURIComponent(key)}`;
  await cache.delete(new Request(url));
}

/**
 * Generate a stable cache key for AI responses.
 *
 * Uses a hash of the input to create a deterministic key,
 * so the same question always hits the same cache entry.
 */
export function aiCacheKey(endpoint: string, input: string): string {
  // Simple hash for cache key (not cryptographic, just for distribution)
  let hash = 0;
  for (let i = 0; i < input.length; i++) {
    const char = input.charCodeAt(i);
    hash = ((hash << 5) - hash) + char;
    hash |= 0; // Convert to 32-bit integer
  }
  return `ai:${endpoint}:${(hash >>> 0).toString(36)}`;
}

/**
 * Generate a cache key for user data (used by auth middleware).
 */
export function userCacheKey(userId: string): string {
  return `user:${userId}`;
}

/**
 * Cache wrapper for D1 query results with automatic invalidation support.
 *
 * @param key - Cache key
 * @param ttlSeconds - TTL in seconds
 * @param query - D1 query function
 */
export async function cachedQuery<T>(
  key: string,
  ttlSeconds: number,
  query: () => Promise<T>,
): Promise<T> {
  return cached(key, ttlSeconds, query);
}

/**
 * Simple string hash for cache keys.
 * Non-cryptographic, just for good distribution.
 */
export function simpleHash(input: string): string {
  let hash = 0;
  for (let i = 0; i < input.length; i++) {
    const char = input.charCodeAt(i);
    hash = ((hash << 5) - hash) + char;
    hash |= 0;
  }
  return (hash >>> 0).toString(36);
}
