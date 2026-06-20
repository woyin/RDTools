import { describe, it, expect, beforeEach } from 'vitest';
import { rateLimiter, extractRateLimitKey, getRateLimit, RATE_LIMITS } from '../lib/rate-limit.js';

describe('rate-limit', () => {
  beforeEach(() => {
    rateLimiter.reset();
  });

  describe('rateLimiter.check()', () => {
    it('allows requests within the limit', () => {
      const config = { maxRequests: 5, windowSeconds: 60, scope: 'ip' as const };
      for (let i = 0; i < 5; i++) {
        const result = rateLimiter.check('test-key', config);
        expect(result.allowed).toBe(true);
        expect(result.remaining).toBe(4 - i);
      }
    });

    it('blocks requests exceeding the limit', () => {
      const config = { maxRequests: 3, windowSeconds: 60, scope: 'ip' as const };
      for (let i = 0; i < 3; i++) {
        rateLimiter.check('test-key', config);
      }
      const result = rateLimiter.check('test-key', config);
      expect(result.allowed).toBe(false);
      expect(result.retryAfter).toBeGreaterThan(0);
      expect(result.remaining).toBe(0);
    });

    it('tracks different keys independently', () => {
      const config = { maxRequests: 1, windowSeconds: 60, scope: 'ip' as const };
      expect(rateLimiter.check('key-a', config).allowed).toBe(true);
      expect(rateLimiter.check('key-b', config).allowed).toBe(true);
      expect(rateLimiter.check('key-a', config).allowed).toBe(false);
      expect(rateLimiter.check('key-b', config).allowed).toBe(false);
    });

    it('returns correct limit in result', () => {
      const config = { maxRequests: 100, windowSeconds: 60, scope: 'ip' as const };
      const result = rateLimiter.check('test-key', config);
      expect(result.limit).toBe(100);
    });
  });

  describe('getRateLimit()', () => {
    it('returns predefined limits', () => {
      expect(getRateLimit('auth_login')).toEqual(RATE_LIMITS.auth_login);
      expect(getRateLimit('ai_requests')).toEqual(RATE_LIMITS.ai_requests);
    });

    it('returns api_default for unknown endpoints', () => {
      expect(getRateLimit('unknown_endpoint')).toEqual(RATE_LIMITS.api_default);
    });
  });

  describe('extractRateLimitKey()', () => {
    it('extracts IP key from CF-Connecting-IP', () => {
      const req = new Request('https://example.com', {
        headers: { 'CF-Connecting-IP': '1.2.3.4' },
      });
      expect(extractRateLimitKey(req, 'ip')).toBe('ip:1.2.3.4');
    });

    it('extracts user key from userId', () => {
      const req = new Request('https://example.com');
      expect(extractRateLimitKey(req, 'user', 'user-123')).toBe('user:user-123');
    });

    it('falls back to token prefix for user scope without userId', () => {
      const req = new Request('https://example.com', {
        headers: { Authorization: 'Bearer abcdefghijklmnopqrstuvwxyz1234567890' },
      });
      const key = extractRateLimitKey(req, 'user');
      expect(key).toMatch(/^token:/);
    });
  });
});
