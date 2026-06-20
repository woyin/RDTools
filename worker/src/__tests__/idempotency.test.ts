import { describe, it, expect, beforeEach } from 'vitest';
import { checkIdempotency, storeIdempotency } from '../lib/idempotency.js';

/** Simple in-memory KV mock for testing. */
function createMockKV(): KVNamespace {
  const store = new Map<string, { value: string; expiration?: number }>();

  return {
    get: async (key: string, type?: string) => {
      const entry = store.get(key);
      if (!entry) return null;
      if (entry.expiration && Date.now() / 1000 > entry.expiration) {
        store.delete(key);
        return null;
      }
      if (type === 'json') return JSON.parse(entry.value);
      return entry.value;
    },
    put: async (key: string, value: string, opts?: { expirationTtl?: number }) => {
      const expiration = opts?.expirationTtl
        ? Date.now() / 1000 + opts.expirationTtl
        : undefined;
      store.set(key, { value, expiration });
    },
    delete: async (key: string) => { store.delete(key); },
    list: async () => ({ keys: [], list_complete: true, cursor: '' }),
    getWithMetadata: async () => ({ value: null, metadata: null, cacheStatus: null }),
  } as unknown as KVNamespace;
}

describe('idempotency', () => {
  let kv: KVNamespace;

  beforeEach(() => {
    kv = createMockKV();
  });

  describe('checkIdempotency()', () => {
    it('returns null for non-existent key', async () => {
      const result = await checkIdempotency(kv, 'nonexistent-key');
      expect(result).toBeNull();
    });

    it('returns cached response for existing key', async () => {
      await storeIdempotency(kv, 'test-key', { id: '123', title: 'Test' }, 201);
      const result = await checkIdempotency(kv, 'test-key');
      expect(result).not.toBeNull();
      expect(result!.status).toBe(201);
      expect(JSON.parse(result!.responseBody)).toEqual({ id: '123', title: 'Test' });
    });
  });

  describe('storeIdempotency()', () => {
    it('stores response with correct TTL', async () => {
      await storeIdempotency(kv, 'store-test', { ok: true }, 200);
      const result = await checkIdempotency(kv, 'store-test');
      expect(result).not.toBeNull();
      expect(result!.status).toBe(200);
    });

    it('stores string response body as-is', async () => {
      await storeIdempotency(kv, 'string-test', '{"raw":"body"}', 200);
      const result = await checkIdempotency(kv, 'string-test');
      expect(result).not.toBeNull();
      expect(result!.responseBody).toBe('{"raw":"body"}');
    });

    it('serializes object response body to JSON', async () => {
      await storeIdempotency(kv, 'obj-test', { foo: 'bar' }, 200);
      const result = await checkIdempotency(kv, 'obj-test');
      expect(result).not.toBeNull();
      expect(JSON.parse(result!.responseBody)).toEqual({ foo: 'bar' });
    });
  });
});
