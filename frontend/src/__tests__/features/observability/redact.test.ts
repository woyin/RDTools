import { describe, expect, it } from 'vitest';
import {
  isSensitiveKey,
  redactStringValue,
  redactValue,
  redactedJson,
  safeHttpUrl,
} from '../../../features/observability/redact';

// Synthetic fixtures only — no real credentials are referenced in this test.
const FAKE_BEARER = 'Bearer ' + 'synthetic-bearer-value-12345678';
const FAKE_SK = 'sk-' + 'fakekey12345678';
const FAKE_JWT = 'eyJhbGciOi.eyJzdWIiOi.SflKxwRJ';
const FAKE_TOKEN = 'plain-refresh-value';
const FAKE_API_KEY = 'supersecretvalue';

describe('observability redaction helpers (E28)', () => {
  it('flags credential-like keys but keeps usage counters', () => {
    expect(isSensitiveKey('access_token')).toBe(true);
    expect(isSensitiveKey('refresh_token')).toBe(true);
    expect(isSensitiveKey('client_secret')).toBe(true);
    expect(isSensitiveKey('apiKey')).toBe(true);
    expect(isSensitiveKey('x-api-key')).toBe(true);
    expect(isSensitiveKey('set-cookie')).toBe(true);
    expect(isSensitiveKey('Authorization')).toBe(true);
    expect(isSensitiveKey('private_key')).toBe(true);
    expect(isSensitiveKey('credentials')).toBe(true);
    expect(isSensitiveKey('total_tokens')).toBe(false);
    expect(isSensitiveKey('max_tokens')).toBe(false);
    expect(isSensitiveKey('goal')).toBe(false);
  });

  it('masks inline bearer tokens, sk- keys, JWTs and key=value pairs', () => {
    expect(redactStringValue(`Authorization: ${FAKE_BEARER}`)).not.toContain('synthetic-bearer-value-12345678');
    expect(redactStringValue(`key ${FAKE_SK}`)).not.toContain('fakekey12345678');
    expect(redactStringValue(`token=${FAKE_JWT}`)).not.toContain('eyJhbGciOi');
    expect(redactStringValue(`api_key=${FAKE_API_KEY}`)).not.toContain('supersecretvalue');
    expect(redactStringValue('plain text stays')).toBe('plain text stays');
  });

  it('recursively masks nested maps and arrays without mutating the source', () => {
    const source = {
      tool: 'edit_file',
      arguments: { api_key: 'topsecret', nested: { Authorization: FAKE_BEARER } },
      events: [{ access_token: FAKE_TOKEN }, 'ok'],
      total_tokens: 42,
    };
    const masked = redactValue(source) as Record<string, unknown>;
    expect(masked.arguments).toEqual({ api_key: '***', nested: { Authorization: '***' } });
    expect(masked.events).toEqual([{ access_token: '***' }, 'ok']);
    expect(masked.total_tokens).toBe(42);
    expect(source.arguments.api_key).toBe('topsecret');
    expect(JSON.stringify(masked)).not.toContain('topsecret');
    expect(JSON.stringify(masked)).not.toContain('synthetic-bearer-value-12345678');
  });

  it('renders empty values honestly and masks string payloads', () => {
    expect(redactedJson(null)).toBe('—');
    expect(redactedJson('')).toBe('—');
    expect(redactedJson({ secret: 'x' })).toContain('***');
  });

  it('only allows http(s) artifact links', () => {
    expect(safeHttpUrl('')).toBeNull();
    expect(safeHttpUrl('   ')).toBeNull();
    expect(safeHttpUrl(null)).toBeNull();
    expect(safeHttpUrl('javascript:alert(1)')).toBeNull();
    expect(safeHttpUrl('/relative/path')).toBeNull();
    expect(safeHttpUrl('https://github.com/o/r/pull/1')).toBe('https://github.com/o/r/pull/1');
    expect(safeHttpUrl('http://example.com/a')).toBe('http://example.com/a');
  });
});
