/** E28: display-side redaction and safe artifact link helpers.
 *
 * The backend already masks step text, arguments, event payloads and anomaly
 * evidence, but the UI must not render secret-looking values or links that are
 * known to be unavailable even if an upstream payload slips through.
 */

const SENSITIVE_KEY_SUFFIXES = [
  'token',
  'tokens',
  'secret',
  'password',
  'apikey',
  'authorization',
  'cookie',
  'credential',
  'credentials',
  'privatekey',
];

// Usage counters are not secrets even though their key ends with "tokens".
const SAFE_KEY_EXCEPTIONS = new Set(['total_tokens', 'max_tokens', 'tokens', 'token_count', 'token_limit']);

const MAX_DEPTH = 8;

/** Reports whether an object key names a credential-like field. */
export function isSensitiveKey(key: string): boolean {
  const lower = key.toLowerCase();
  if (SAFE_KEY_EXCEPTIONS.has(lower)) return false;
  const normalized = lower.replace(/[-_\s]/g, '');
  if (!normalized) return false;
  return SENSITIVE_KEY_SUFFIXES.some((suffix) => normalized.endsWith(suffix));
}

const STRING_PATTERNS: Array<[RegExp, string]> = [
  [/\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi, '$1***'],
  [/\b(Basic\s+)[A-Za-z0-9+/=]{8,}/gi, '$1***'],
  [/\bsk-[A-Za-z0-9_-]{8,}/g, '***'],
  [/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/g, '***'],
  [
    /\b(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|secret|token)\b(\s*[=:]\s*)("?)[^\s&"']{4,}\3/gi,
    '$1$2$3***$3',
  ],
];

/** Masks inline credential patterns inside a free-form string. */
export function redactStringValue(value: string): string {
  let output = value;
  for (const [pattern, replacement] of STRING_PATTERNS) {
    output = output.replace(pattern, replacement);
  }
  return output;
}

/** Recursively masks sensitive keys and inline secret patterns for display. */
export function redactValue(value: unknown, depth = 0): unknown {
  if (value === null || value === undefined) return value;
  if (typeof value === 'string') return redactStringValue(value);
  if (typeof value !== 'object') return value;
  if (depth >= MAX_DEPTH) return '[已截断]';
  if (Array.isArray(value)) return value.map((item) => redactValue(item, depth + 1));
  const out: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    out[key] = isSensitiveKey(key) ? '***' : redactValue(item, depth + 1);
  }
  return out;
}

/** Renders a redacted value as indented JSON for read-only inspection panels. */
export function redactedJson(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return redactStringValue(value);
  try {
    return JSON.stringify(redactValue(value), null, 2);
  } catch {
    return '[无法显示]';
  }
}

/** Renders one scalar or structured field with secret patterns masked. */
export function redactedText(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return redactStringValue(value);
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return redactedJson(value);
}

/** Returns a navigable http(s) URL or null when the value is absent/unsafe. */
export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  try {
    const url = new URL(trimmed);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
    return url.toString();
  } catch {
    return null;
  }
}
