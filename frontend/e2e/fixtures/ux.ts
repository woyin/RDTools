/** Shared helpers for the UX01/UX02 browser acceptance specs.
 * Every setup call goes through the real Go API with an isolated per-run user
 * or project, and the parsers pin the agreed front/back response contract. */
import { APIRequestContext, expect } from '@playwright/test';
import { backendBaseUrl } from './auth';
import { adminApi, makeApi, type Api, type Json } from './e21-28';

/** Per-run suffix from a cryptographic source (safe for credentials/usernames). */
function uniqueSuffix(): string {
  return `${Date.now().toString(36)}${globalThis.crypto.randomUUID().replace(/-/g, '').slice(0, 6)}`;
}

export const UX_TEST_PASSWORD = 'Ux13-E2e!Pass9';

export type NewUser = { id: string; username: string; api: Api };

/** Create an isolated developer through the admin API, then log in for real. */
export async function newDeveloper(request: APIRequestContext, prefix: string): Promise<NewUser> {
  const admin = await adminApi(request);
  const suffix = uniqueSuffix();
  const username = `${prefix}-${suffix}`;
  const created = await admin.post('admin/users/', {
    username,
    email: `${username}@e2e.example.com`,
    password: UX_TEST_PASSWORD,
    full_name: `UX ${prefix}`,
    role: 'developer',
    must_change_password: false,
  });
  if (!created.ok) {
    throw new Error(`create user ${username} -> HTTP ${created.status}: ${JSON.stringify(created.body)}`);
  }
  const id = String((created.body as Json).id);
  const login = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
    data: { username, password: UX_TEST_PASSWORD },
  });
  if (!login.ok()) {
    throw new Error(`login ${username} -> HTTP ${login.status()}: ${await login.text()}`);
  }
  const token = ((await login.json()) as { access_token: string }).access_token;
  return { id, username, api: makeApi(request, token) };
}

/** Create a blank project owned by the API caller and return its identifiers. */
export async function createBlankProject(api: Api, prefix: string): Promise<{ id: string; key: string; name: string }> {
  const suffix = uniqueSuffix();
  const name = `UX ${prefix} ${suffix}`;
  const key = `U${suffix}`.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 12);
  const created = await api.post('projects', { name, key });
  if (!created.ok) {
    throw new Error(`create project ${name} -> HTTP ${created.status}: ${JSON.stringify(created.body)}`);
  }
  return { id: String((created.body as Json).id), key: String((created.body as Json).key ?? key), name };
}

export type Onboarding = { visible: boolean; steps: Record<string, boolean> };

/** Parse GET/PUT /workspace/onboarding against {visible, steps:[{key,done}]}. */
export function parseOnboarding(body: unknown): Onboarding {
  const record = body as { visible?: unknown; steps?: unknown };
  expect(typeof record?.visible, 'onboarding.visible must be boolean').toBe('boolean');
  expect(Array.isArray(record?.steps), 'onboarding.steps must be an array').toBe(true);
  const steps: Record<string, boolean> = {};
  for (const entry of record.steps as unknown[]) {
    const step = entry as { key?: unknown; done?: unknown };
    expect(typeof step.key, 'step.key must be a string').toBe('string');
    expect(typeof step.done, `step ${String(step.key)}.done must be boolean`).toBe('boolean');
    steps[String(step.key)] = step.done as boolean;
  }
  expect(Object.keys(steps).sort(), 'onboarding steps must be project/members/work_items').toEqual(['members', 'project', 'work_items']);
  return { visible: record.visible as boolean, steps };
}

export type StarterTemplate = { id: string; name: string; description: string; items: string[] };
export type StarterPreview = { eligible: boolean; templates: StarterTemplate[] };

/** Parse GET /projects/{id}/starter-templates against the agreed contract. */
export function parseStarterPreview(body: unknown): StarterPreview {
  const record = body as { eligible?: unknown; templates?: unknown };
  expect(typeof record?.eligible, 'starter eligible must be boolean').toBe('boolean');
  expect(Array.isArray(record?.templates), 'starter templates must be an array').toBe(true);
  const templates = (record.templates as unknown[]).map((entry) => {
    const tpl = entry as { id?: unknown; name?: unknown; description?: unknown; items?: unknown };
    expect(typeof tpl.id, 'template.id must be a string').toBe('string');
    expect(typeof tpl.name, 'template.name must be a string').toBe('string');
    expect(typeof tpl.description, 'template.description must be a string').toBe('string');
    expect(Array.isArray(tpl.items), 'template.items must be string[]').toBe(true);
    for (const item of tpl.items as unknown[]) expect(typeof item, 'template.items entries must be strings').toBe('string');
    return {
      id: tpl.id as string,
      name: tpl.name as string,
      description: tpl.description as string,
      items: tpl.items as string[],
    };
  });
  return { eligible: record.eligible as boolean, templates };
}

export type StarterApply = { template_id: string; applied: boolean };

/** Parse POST /projects/{id}/starter-templates against {template_id, applied}. */
export function parseStarterApply(body: unknown): StarterApply {
  const record = body as { template_id?: unknown; applied?: unknown };
  expect(typeof record?.template_id, 'apply.template_id must be a string').toBe('string');
  expect(typeof record?.applied, 'apply.applied must be boolean').toBe('boolean');
  return { template_id: record.template_id as string, applied: record.applied as boolean };
}

/** Normalize the process list response of GET /processes?project_id=... */
export function processRows(body: unknown): Json[] {
  if (Array.isArray(body)) return body as Json[];
  const record = body as { processes?: unknown; items?: unknown };
  if (Array.isArray(record?.processes)) return record.processes as Json[];
  if (Array.isArray(record?.items)) return record.items as Json[];
  return [];
}
