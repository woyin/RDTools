/** Shared real-backend helpers for the E21-E28 browser specs.
 * Every request goes through the running Go API (no mocks); callers use the
 * same endpoints the pages use so assertions prove persisted state. */
import { APIRequestContext, Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { backendBaseUrl, loginViaApi } from './auth';

export type Json = Record<string, unknown>;
export type ApiResult = { status: number; ok: boolean; body: unknown };

export type Api = {
  token: string;
  get: (path: string) => Promise<ApiResult>;
  post: (path: string, data?: unknown) => Promise<ApiResult>;
  put: (path: string, data?: unknown) => Promise<ApiResult>;
  del: (path: string) => Promise<ApiResult>;
};

function normalize(path: string): string {
  return path.startsWith('/') ? path.slice(1) : path;
}

export function makeApi(request: APIRequestContext, token: string): Api {
  const call = async (method: string, path: string, data?: unknown): Promise<ApiResult> => {
    const url = `${backendBaseUrl()}/api/v1/${normalize(path)}`;
    const response = await request.fetch(url, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    const text = await response.text();
    let body: unknown = text;
    try { body = text ? JSON.parse(text) : null; } catch { /* keep raw text */ }
    return { status: response.status(), ok: response.ok(), body };
  };
  return {
    token,
    get: (path) => call('GET', path),
    post: (path, data) => call('POST', path, data),
    put: (path, data) => call('PUT', path, data),
    del: (path) => call('DELETE', path),
  };
}

/** Log in as the seeded admin and return an API client bound to its token. */
export async function adminApi(request: APIRequestContext): Promise<Api> {
  const token = await loginViaApi(request);
  return makeApi(request, token);
}

/** Inject the bearer token into browser storage before the app boots. */
export async function useToken(page: Page, token: string): Promise<void> {
  await page.addInitScript((value) => {
    localStorage.setItem('token', value);
  }, token);
}

export function uniqueSuffix(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/** Fail fast with a readable message when a setup call did not succeed. */
export function expectOk(result: ApiResult, label: string): Json {
  if (!result.ok) {
    throw new Error(`${label} -> HTTP ${result.status}: ${JSON.stringify(result.body)}`);
  }
  return result.body as Json;
}

/** Same as expectOk but for endpoints that return a JSON array. */
export function expectOkList(result: ApiResult, label: string): Json[] {
  if (!result.ok) {
    throw new Error(`${label} -> HTTP ${result.status}: ${JSON.stringify(result.body)}`);
  }
  if (!Array.isArray(result.body)) {
    throw new Error(`${label} -> expected array, got ${JSON.stringify(result.body)}`);
  }
  return result.body as Json[];
}

/** Seed one metric_anomalies row directly in the disposable E2E schema. The
 * bootstrap creates a fresh schema per run; no API creates anomalies (the
 * scheduler does), so ack/dismiss coverage needs this fixture row. */
export function seedMetricAnomaly(projectId: string, dedupeKey: string): boolean {
  const stateDir = process.env.E2E_STATE_DIR ?? '';
  const databaseUrl = process.env.E2E_DATABASE_URL ?? '';
  let schema = '';
  try {
    schema = JSON.parse(readFileSync(join(stateDir, 'e2e-state.json'), 'utf8')).schema as string;
  } catch {
    return false;
  }
  if (!/^e2e_[a-f0-9]+$/.test(schema)) return false;
  const sql = `SET search_path TO ${schema}, pg_catalog; INSERT INTO metric_anomalies (id, project_id, type, severity, metric_value, expected_range, evidence, ai_status, ai_analysis, dedupe_key, detected_at, created_at) VALUES (gen_random_uuid(), '${projectId}'::uuid, 'cycle_time_spike', 'high', 3.2, '{}'::jsonb, '{}'::jsonb, 'unavailable', '', '${dedupeKey}', now(), now()) ON CONFLICT (project_id, dedupe_key) DO NOTHING;`;
  try {
    if (databaseUrl) {
      execFileSync('psql', [databaseUrl, '-v', 'ON_ERROR_STOP=1', '-c', sql], { stdio: 'pipe' });
      return true;
    }
  } catch { /* fall through to docker */ }
  try {
    execFileSync('docker', ['exec', 'rdevbase-pg17', 'psql', '-U', 'rdtools', '-d', 'rdtools_e2e', '-v', 'ON_ERROR_STOP=1', '-c', sql], { stdio: 'pipe' });
    return true;
  } catch {
    return false;
  }
}
