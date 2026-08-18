/**
 * Idempotency key management using KV (minimal writes).
 *
 * This is the ONLY component that should write to KV in production.
 * Idempotency keys prevent duplicate write operations (POST/PUT/PATCH)
 * when a client retries a request.
 *
 * KV usage:
 *  - Writes: ~500/day (only for write operations with Idempotency-Key header)
 *  - Reads: ~500/day (matching writes)
 *  - TTL: 24 hours (auto-expire)
 *
 * This keeps KV well within the free tier:
 *  - Free: 100,000 reads/day, 1,000 writes/day
 *  - Used: ~500 reads/day, ~500 writes/day
 */

/** The shape of an idempotency record stored in KV. */
interface IdempotencyRecord {
  /** The response body that was returned for the original request. */
  responseBody: string;
  /** The HTTP status code of the original response. */
  status: number;
  /** When the record was created (epoch ms). */
  createdAt: number;
}

/** TTL for idempotency keys: 24 hours. */
const IDEMPOTENCY_TTL_SECONDS = 86_400;

/**
 * Check if an idempotency key already exists.
 * If it does, return the cached response. If not, return null.
 *
 * @param kv - KV namespace binding
 * @param key - The idempotency key from the request header
 */
export async function checkIdempotency(
  kv: KVNamespace,
  key: string,
): Promise<{ responseBody: string; status: number } | null> {
  const record = await kv.get<IdempotencyRecord>(`idemp:${key}`, 'json');
  if (!record) return null;
  return { responseBody: record.responseBody, status: record.status };
}

/**
 * Store the result of a write operation for idempotency.
 *
 * @param kv - KV namespace binding
 * @param key - The idempotency key from the request header
 * @param responseBody - The JSON response body to cache
 * @param status - The HTTP status code
 */
export async function storeIdempotency(
  kv: KVNamespace,
  key: string,
  responseBody: unknown,
  status: number,
): Promise<void> {
  const record: IdempotencyRecord = {
    responseBody: typeof responseBody === 'string'
      ? responseBody
      : JSON.stringify(responseBody),
    status,
    createdAt: Date.now(),
  };

  await kv.put(
    `idemp:${key}`,
    JSON.stringify(record),
    { expirationTtl: IDEMPOTENCY_TTL_SECONDS },
  );
}

/**
 * Hono middleware for idempotency on write operations.
 *
 * Checks the `Idempotency-Key` header on POST/PUT/PATCH requests.
 * If a matching key exists, returns the cached response immediately.
 * Otherwise, proceeds with the handler and caches the response.
 *
 * Only activates when the client sends an `Idempotency-Key` header.
 * Clients that don't use idempotency keys are unaffected.
 */
const READ_ONLY_METHODS = new Set(['GET', 'DELETE', 'HEAD', 'OPTIONS']);

function isReadOnlyMethod(method: string): boolean {
  return READ_ONLY_METHODS.has(method);
}

async function cacheResponse(
  kv: KVNamespace,
  key: string,
  response: Response | undefined,
): Promise<void> {
  if (!response || response.status < 200 || response.status >= 500) return;
  try {
    const body = await response.clone().text();
    // Non-blocking store
    storeIdempotency(kv, key, body, response.status).catch(() => {
      // Silently ignore KV write failures
    });
  } catch {
    // Ignore — idempotency is best-effort
  }
}

export function createIdempotencyMiddleware(kv: KVNamespace) {
  return async (c: import('hono').Context, next: import('hono').Next) => {
    // Only apply to write operations
    if (isReadOnlyMethod(c.req.method)) {
      return next();
    }

    const idempotencyKey = c.req.header('Idempotency-Key');
    if (!idempotencyKey) {
      // No idempotency key — proceed normally (no KV usage)
      return next();
    }

    // Check for existing response
    const existing = await checkIdempotency(kv, idempotencyKey);
    if (existing) {
      return c.json(JSON.parse(existing.responseBody), existing.status as any, {
        'Idempotency-Replayed': 'true',
      });
    }

    // Proceed with the handler
    await next();

    // Cache the response for future retries
    await cacheResponse(kv, idempotencyKey, c.res);
  };
}
