import { describe, it, expect } from 'vitest';
import { aiCacheKey, userCacheKey, simpleHash } from '../lib/cache.js';

describe('cache utilities', () => {
  describe('aiCacheKey()', () => {
    it('generates deterministic keys for same input', () => {
      const key1 = aiCacheKey('clarify', 'some requirement text');
      const key2 = aiCacheKey('clarify', 'some requirement text');
      expect(key1).toBe(key2);
    });

    it('generates different keys for different input', () => {
      const key1 = aiCacheKey('clarify', 'requirement A');
      const key2 = aiCacheKey('clarify', 'requirement B');
      expect(key1).not.toBe(key2);
    });

    it('generates different keys for different endpoints', () => {
      const key1 = aiCacheKey('clarify', 'same text');
      const key2 = aiCacheKey('split', 'same text');
      expect(key1).not.toBe(key2);
    });

    it('includes endpoint prefix in key', () => {
      const key = aiCacheKey('analyze', 'test');
      expect(key).toMatch(/^ai:analyze:/);
    });
  });

  describe('userCacheKey()', () => {
    it('generates user-specific cache key', () => {
      expect(userCacheKey('user-123')).toBe('user:user-123');
    });
  });

  describe('simpleHash()', () => {
    it('is deterministic', () => {
      expect(simpleHash('hello')).toBe(simpleHash('hello'));
    });

    it('produces different hashes for different inputs', () => {
      expect(simpleHash('hello')).not.toBe(simpleHash('world'));
    });

    it('returns a string', () => {
      expect(typeof simpleHash('test')).toBe('string');
    });
  });
});
