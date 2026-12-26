/** Pilot P06 (organization ownership backfill) and P07 (OAuth identity rebind)
 * real-browser acceptance: real Chromium -> real Go API -> isolated PostgreSQL
 * schema -> loopback OIDC IdP fixture (E2E_OIDC_IDP=1). No mocks anywhere; each
 * flow asserts the browser result and then reads the persisted state back
 * through the API. Run in its own Playwright invocation so the disposable
 * schema is fresh (the single-identity IdP fixture cannot serve two specs that
 * both claim oidc-e2e@example.test in one schema). */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  adminApi,
  expectOk,
  expectOkList,
  uniqueSuffix,
  useToken,
  type Api,
  type Json,
} from './fixtures/e21-28';
import { backendBaseUrl, seededAdmin } from './fixtures/auth';

const OIDC_SUBJECT = 'e2e-oidc-subject';
const OIDC_EMAIL = 'oidc-e2e@example.test';
const OIDC_NAME = 'OIDC E2E 用户';

function oidcEnabled(): boolean {
  return Boolean(process.env.E2E_OIDC_IDP);
}

/** CI sets E2E_OIDC_IDP=1 and guarantees psql (see .github/workflows/ci.yml), so
 * a missing fixture, an unreachable E2E database or an already-bound fixture
 * identity is a configuration error there and must fail the run instead of
 * skipping the P07 coverage silently. Locally the guards keep skipping so the
 * whole suite can still run against one shared schema. */
function requireFixture(available: boolean, reason: string): void {
  if (available) return;
  if (process.env.CI) throw new Error(`CI fixture prerequisite missing: ${reason}`);
  test.skip(true, reason);
}

/** Seed a bearer token once for the first document load in this tab. Unlike
 * useToken (an init script that re-writes the token on every navigation), this
 * lets the rebind handoff replace the revoked pre-rebind token for good, so a
 * later reload proves the NEW session persists. */
async function useTokenOnce(page: Page, token: string): Promise<void> {
  await page.addInitScript((value) => {
    try {
      if (!sessionStorage.getItem('rdp401-seeded')) {
        localStorage.setItem('token', value);
        sessionStorage.setItem('rdp401-seeded', '1');
      }
    } catch { /* storage unavailable */ }
  }, token);
}

async function oidcIssuer(request: APIRequestContext): Promise<string> {
  const response = await request.get(`${backendBaseUrl()}/api/v1/auth/oidc/login`);
  expect(response.status(), 'OIDC fixture must be configured').toBe(200);
  const body = (await response.json()) as { auth_url?: string };
  expect(body.auth_url, 'auth_url must be returned').toBeTruthy();
  return new URL(body.auth_url as string).origin;
}

async function createOrg(api: Api, name: string, isolation: string): Promise<Json> {
  const suffix = uniqueSuffix();
  return expectOk(await api.post('enterprise/organizations', {
    slug: `pilot-${suffix}`, name, isolation_mode: isolation, scim_enabled: false,
  }), `create org ${name}`);
}

async function createProject(api: Api, name: string): Promise<Json> {
  const suffix = uniqueSuffix();
  return expectOk(await api.post('projects/', {
    name, key: `PLT${suffix.toUpperCase()}`.slice(0, 12), status: 'planning',
  }), `create project ${name}`);
}

async function backfillDryRun(api: Api, items: unknown[], acknowledgeStrict = false): Promise<Json> {
  return expectOk(await api.post('enterprise/organizations/backfill', {
    items, apply: false, acknowledge_strict: acknowledgeStrict,
  }), 'backfill dry-run');
}

function backfillRow(page: Page, index: number) {
  return page.getByTestId('backfill-row').nth(index);
}

async function fillBackfillRow(page: Page, index: number, kind: 'user' | 'project', recordId: string, orgId: string, expectedOrgId: string) {
  const row = backfillRow(page, index);
  const label = `第 ${index + 1} 行`;
  await row.getByLabel(`${label}类型`).selectOption(kind);
  await row.getByLabel(`${label}记录 ID`).fill(recordId);
  await row.getByLabel(`${label}目标组织`).selectOption(orgId);
  await row.getByLabel(`${label}声明原值`).selectOption(expectedOrgId);
}

/** The E2E launcher owns a disposable schema; this reads its name so the
 * fixture row below is written into the same isolated schema the API uses. */
function e2eSchema(): string | null {
  const stateDir = process.env.E2E_STATE_DIR ?? '';
  try {
    const facts = JSON.parse(readFileSync(join(stateDir, 'e2e-state.json'), 'utf8')) as { schema?: string };
    return facts.schema && /^e2e_[a-f0-9]+$/.test(facts.schema) ? facts.schema : null;
  } catch {
    return null;
  }
}

/** Run one SQL statement against the disposable E2E schema (psql on PATH, or
 * the PG container named by E2E_PG_CONTAINER). Returns null when unavailable. */
function seedSQL(sql: string): string | null {
  const databaseUrl = process.env.E2E_DATABASE_URL ?? '';
  if (!databaseUrl) return null;
  try {
    return execFileSync('psql', [databaseUrl, '-v', 'ON_ERROR_STOP=1', '-tAc', sql], { stdio: 'pipe', encoding: 'utf8' }).trim();
  } catch { /* psql missing or failed; try the container */ }
  const container = process.env.E2E_PG_CONTAINER ?? '';
  if (!container) return null;
  try {
    const url = new URL(databaseUrl);
    return execFileSync('docker', [
      'exec', '-e', `PGPASSWORD=${decodeURIComponent(url.password)}`, container,
      'psql', '-U', decodeURIComponent(url.username), '-d', url.pathname.replace(/^\//, ''),
      '-v', 'ON_ERROR_STOP=1', '-tAc', sql,
    ], { stdio: 'pipe', encoding: 'utf8' }).trim();
  } catch {
    return null;
  }
}

/** Rows the P06 test created in the shared shard schema. The test creates a
 * strict organization; once any organization is strict, authz.OrganizationScope
 * confines every non-admin without an organization to NoOrganizationScope, so
 * leaving it behind would hide projects from later specs in the same shard
 * (realtime.spec.ts). Cleanup removes only these ids and runs even when the
 * test fails. */
type P06Cleanup = { schema: string; orgIds: string[]; projectId: string };

let p06Cleanup: P06Cleanup | null = null;

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Delete the P06 project (and the default board/status rows the API created
 * with it), its backfill audit row and its three organizations, then prove
 * nothing is left. Throws when psql is unavailable or any row survives. */
function cleanupP06(state: P06Cleanup): void {
  const schema = state.schema;
  const project = UUID_PATTERN.test(state.projectId) ? state.projectId : '';
  const orgIds = state.orgIds.filter((id) => UUID_PATTERN.test(id));
  const orgList = orgIds.map((id) => `'${id}'::uuid`).join(', ');
  const statements: string[] = [];
  if (project) {
    statements.push(
      `DELETE FROM ${schema}.kanban_columns WHERE board_id IN (SELECT id FROM ${schema}.kanban_boards WHERE project_id='${project}'::uuid)`,
      `DELETE FROM ${schema}.kanban_boards WHERE project_id='${project}'::uuid`,
      `DELETE FROM ${schema}.workflow_statuses WHERE project_id='${project}'::uuid`,
      `DELETE FROM ${schema}.projects WHERE id='${project}'::uuid`,
      `DELETE FROM ${schema}.audit_logs WHERE entity_type='project' AND entity_id='${project}'`,
    );
  }
  if (orgList) {
    statements.push(`DELETE FROM ${schema}.organizations WHERE id IN (${orgList})`);
  }
  const checks = [
    project ? `(SELECT count(*) FROM ${schema}.projects WHERE id='${project}'::uuid)` : '0',
    project ? `(SELECT count(*) FROM ${schema}.audit_logs WHERE entity_type='project' AND entity_id='${project}')` : '0',
    orgList ? `(SELECT count(*) FROM ${schema}.organizations WHERE id IN (${orgList}))` : '0',
  ];
  statements.push(`SELECT ${checks.join(' + ')}`);
  const output = seedSQL(`${statements.join('; ')};`);
  if (output === null) throw new Error('P06 cleanup could not reach the isolated E2E schema');
  // psql prints a command tag for every DELETE; the trailing SELECT line is the count.
  const lastLine = output.trim().split('\n').pop() ?? '';
  const remaining = Number(lastLine);
  if (!Number.isFinite(remaining) || remaining !== 0) {
    throw new Error(`P06 cleanup left ${lastLine || output} created rows behind`);
  }
}

test.afterEach(() => {
  const pending = p06Cleanup;
  p06Cleanup = null;
  if (pending) cleanupP06(pending);
});

async function rebindPreview(api: Api, subject: string): Promise<Json> {
  return expectOk(await api.post('auth/oauth/rebind/preview', { provider: 'oidc', subject }), 'rebind preview');
}

test('P06: organization backfill previews, blocks conflicts/strict targets, applies after confirmation and persists with audit', async ({ page, request }) => {
  const api = await adminApi(request);
  const suffix = uniqueSuffix();
  const schema = e2eSchema();
  requireFixture(schema !== null && seedSQL('SELECT 1') === '1', '无法连接隔离 E2E 数据库以清理本用例自建数据（需 psql 或 E2E_PG_CONTAINER）');
  const cleanup: P06Cleanup = { schema: schema as string, orgIds: [], projectId: '' };
  p06Cleanup = cleanup;
  const orgA = await createOrg(api, `Pilot 回填组织A ${suffix}`, 'portfolio_logical');
  cleanup.orgIds.push(String(orgA.id));
  const orgB = await createOrg(api, `Pilot 回填组织B ${suffix}`, 'portfolio_logical');
  cleanup.orgIds.push(String(orgB.id));
  const orgStrict = await createOrg(api, `Pilot 回填严格组织 ${suffix}`, 'strict');
  cleanup.orgIds.push(String(orgStrict.id));
  const project = await createProject(api, `Pilot 回填项目 ${suffix}`);
  const projectId = String(project.id);
  cleanup.projectId = projectId;
  const orgAId = String(orgA.id);
  const orgBId = String(orgB.id);

  await useToken(page, api.token);
  await page.goto('/enterprise');
  await expect(page.getByRole('heading', { name: '组织归属回填（P06 · 仅平台管理员）', exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(backfillRow(page, 0).getByLabel('第 1 行目标组织').locator(`option[value="${orgAId}"]`)).toHaveCount(1);

  // Reject path 1: declared original value does not match -> conflict preview,
  // confirmation stays disabled and nothing is written.
  await fillBackfillRow(page, 0, 'project', projectId, orgAId, orgBId);
  await page.getByRole('button', { name: /预演（dry run/ }).click();
  const preview = page.getByTestId('backfill-preview');
  await expect(preview).toBeVisible({ timeout: 15_000 });
  await expect(preview.getByText('conflict 1', { exact: true })).toBeVisible();
  await expect(preview.getByText('原值与声明不符', { exact: false })).toBeVisible();
  await expect(preview.getByRole('alert')).toContainText('预览包含冲突：执行时整批会被拒绝并回滚');
  await expect(page.getByRole('button', { name: '核对完毕，进入二次确认' })).toBeDisabled();
  const untouched = await backfillDryRunNoConflict(api, projectId, orgAId);
  expect(untouched, 'conflict preview must not write the project').toBe('assign');
  expect(expectOkList(await api.get(`audit-logs/?action=organization.backfill&entity_type=project&entity_id=${projectId}`), 'audit after conflict')).toHaveLength(0);

  // Reject path 2: a strict target is refused until acknowledge_strict is ticked.
  await fillBackfillRow(page, 0, 'project', projectId, String(orgStrict.id), '');
  await page.getByRole('button', { name: /预演（dry run/ }).click();
  await expect(page.getByRole('alert').filter({ hasText: '目标组织包含 strict 隔离组织' })).toBeVisible();
  await expect(preview).toHaveCount(0);
  await page.getByLabel(/acknowledge_strict/).check();
  await page.getByRole('button', { name: /预演（dry run/ }).click();
  await expect(preview).toBeVisible({ timeout: 15_000 });
  await expect(preview.getByText('目标包含 strict 隔离组织', { exact: false })).toBeVisible();
  await expect(preview.getByText('assign 1', { exact: true })).toBeVisible();
  await page.getByLabel(/acknowledge_strict/).uncheck();

  // Success path: explicit mapping -> dry run -> second confirmation -> apply.
  await fillBackfillRow(page, 0, 'project', projectId, orgAId, '');
  await page.getByRole('button', { name: /预演（dry run/ }).click();
  await expect(preview).toBeVisible({ timeout: 15_000 });
  await expect(preview.getByText('conflict 0', { exact: true })).toBeVisible();
  await expect(preview.getByText('归属（原未归属）', { exact: true })).toBeVisible();
  const digest = (await page.getByTestId('backfill-digest').innerText()).split('：')[1]?.trim() ?? '';
  expect(digest.length).toBeGreaterThan(10);
  expect(await backfillDryRun(api, [{ kind: 'project', id: projectId, organization_id: orgAId, expected_organization_id: null }]), 'dry run alone must not write').toMatchObject({ counts: { assign: 1 } });
  await page.getByRole('button', { name: '核对完毕，进入二次确认' }).click();
  await expect(page.getByTestId('backfill-confirm')).toBeVisible();
  await page.getByRole('button', { name: '确认执行回填' }).click();
  await expect(page.getByRole('status')).toContainText('回填完成：已写入 1 条记录', { timeout: 15_000 });
  await expect(page.getByTestId('backfill-result')).toContainText('已写入 1 条记录');

  // Read the persisted ownership back: only an unchanged preview proves the
  // project row now carries orgA; the audit trail names the project and digest.
  const persisted = await backfillDryRun(api, [{ kind: 'project', id: projectId, organization_id: orgAId, expected_organization_id: orgAId }]);
  expect(persisted.counts, 'project must be persisted in orgA').toMatchObject({ unchanged: 1, conflict: 0 });
  const audit = expectOkList(await api.get(`audit-logs/?action=organization.backfill&entity_type=project&entity_id=${projectId}&limit=50`), 'backfill audit');
  expect(audit).toHaveLength(1);
  const backfillChanges = String(audit[0].changes ?? '');
  expect(backfillChanges).toContain(orgAId);
  expect(backfillChanges).toContain(digest);
  expect(backfillChanges).toContain('"previous_organization_id":null');

  // Conflict on apply is refused with 409 and rolls the whole batch back.
  const adminMe = expectOk(await api.get('auth/me'), 'admin me');
  const adminId = String(adminMe.id);
  const batch = [
    { kind: 'project', id: projectId, organization_id: orgBId, expected_organization_id: null },
    { kind: 'user', id: adminId, organization_id: orgBId, expected_organization_id: null },
  ];
  const conflictPreview = expectOk(await api.post('enterprise/organizations/backfill', { items: batch, apply: false }), 'conflict dry-run');
  expect(conflictPreview.counts).toMatchObject({ conflict: 1, assign: 1 });
  const refused = await api.post('enterprise/organizations/backfill', {
    items: batch, apply: true, confirm: String(conflictPreview.digest),
  });
  expect(refused.status, 'conflicting batch must be refused').toBe(409);
  const adminAfter = await backfillDryRun(api, [{ kind: 'user', id: adminId, organization_id: orgBId, expected_organization_id: null }]);
  expect(adminAfter.counts, 'refused batch must roll back the other item').toMatchObject({ assign: 1 });
  expect(expectOkList(await api.get(`audit-logs/?action=organization.backfill&entity_type=project&entity_id=${projectId}&limit=50`), 'audit after 409')).toHaveLength(1);
});

/** Read the project's persisted organization without writing: a dry run with
 * expected_organization_id=null reports assign only while the row is unset. */
async function backfillDryRunNoConflict(api: Api, projectId: string, orgId: string): Promise<string> {
  const result = await backfillDryRun(api, [{ kind: 'project', id: projectId, organization_id: orgId, expected_organization_id: null }]);
  const counts = (result.counts ?? {}) as Record<string, number>;
  return (counts.assign ?? 0) === 1 ? 'assign' : 'changed';
}

test('P07 reject: untrusted issuer and email mismatch are refused in the browser and change nothing', async ({ page, request }) => {
  requireFixture(oidcEnabled(), '需要 E2E_OIDC_IDP=1 启动本地 OIDC 身份源夹具');
  const api = await adminApi(request);
  const issuer = await oidcIssuer(request);
  const adminMe = expectOk(await api.get('auth/me'), 'admin me');
  const adminId = String(adminMe.id);
  const adminEmail = String(adminMe.email);
  const adminToken = api.token;

  // Guard: in a shared schema where the OIDC login spec already bound the only
  // fixture identity, the admin is no longer eligible and this reject path
  // would be about a different rule; skip instead of failing on ordering.
  const preview = await rebindPreview(api, `${issuer}|${OIDC_SUBJECT}`);
  requireFixture(preview.eligible === true, '单一 IdP 夹具身份已被其他用例绑定，需在全新 schema 运行');

  await useToken(page, adminToken);
  await page.goto('/account');
  await expect(page.getByRole('heading', { name: '企业身份重绑', exact: true })).toBeVisible({ timeout: 20_000 });

  // Reject path 1: issuer outside the configured trusted issuer is refused
  // before any confirmation can be issued.
  await page.locator('#oauth-rebind-subject').fill('https://untrusted.example.test|e2e-oidc-subject');
  await page.getByRole('button', { name: '预演（只读）' }).click();
  await expect(page.getByRole('alert')).toContainText('身份签发方不受信任', { timeout: 15_000 });
  expect(expectOkList(await api.get(`audit-logs/?action=oauth.rebind_requested&user_id=${adminId}`), 'no request audit')).toHaveLength(0);

  // Reject path 2: a verified OIDC identity whose email differs from the
  // existing account is refused at the callback (403), no rebind is persisted
  // and the existing session stays valid.
  await page.locator('#oauth-rebind-subject').fill(`${issuer}|${OIDC_SUBJECT}`);
  await page.getByRole('button', { name: '预演（只读）' }).click();
  await expect(page.getByRole('status')).toContainText('预演通过：可继续确认重绑', { timeout: 15_000 });
  await page.locator('#oauth-rebind-reauth').fill(adminEmail);
  await page.getByRole('button', { name: '确认并获取一次性确认码' }).click();
  const codeEl = page.getByTestId('oauth-rebind-code');
  await expect(codeEl).toBeVisible({ timeout: 15_000 });
  const confirmationCode = (await codeEl.innerText()).trim();
  expect(confirmationCode.length).toBeGreaterThan(20);
  expect(page.url()).not.toContain(confirmationCode);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(confirmationCode);

  const callbackResponse = page.waitForResponse((r) => r.url().includes('/api/v1/auth/oauth/oidc/callback'), { timeout: 30_000 });
  await page.getByRole('button', { name: '使用新身份登录并完成换绑' }).click();
  const callback = await callbackResponse;
  expect(callback.status(), 'email mismatch must be refused').toBe(403);
  expect(await callback.text()).toContain('已验证邮箱与现有账户不一致');
  const remaining = (await page.context().cookies()).filter((cookie) => cookie.name === 'rdtools_oidc_rebind' && cookie.value !== '');
  expect(remaining, 'confirmation cookie must be cleared').toEqual([]);

  // Persisted state is unchanged: same binding, same session, no rebind audit.
  const me = expectOk(await api.get('auth/me'), 'admin me after refusal');
  expect(me.external_id ?? null).toBeNull();
  expect(expectOkList(await api.get(`audit-logs/?action=oauth.rebind&entity_id=${adminId}`), 'no rebind audit')).toHaveLength(0);
  const requested = expectOkList(await api.get(`audit-logs/?action=oauth.rebind_requested&user_id=${adminId}`), 'request audit');
  expect(requested.length).toBeGreaterThanOrEqual(1);
});

test('P07 success: a local account rebinds to the verified OIDC identity in the browser, revokes the old JWT and audits the change', async ({ page, request, browser }) => {
  requireFixture(oidcEnabled(), '需要 E2E_OIDC_IDP=1 启动本地 OIDC 身份源夹具');
  const api = await adminApi(request);
  const issuer = await oidcIssuer(request);
  const password = seededAdmin().password;
  const suffix = uniqueSuffix();
  const username = `oidc-e2e-${suffix}`;
  // The loopback IdP fixture signs in as oidc-e2e@example.test, a special-use
  // domain the account API deliberately refuses, so the existing local account
  // that owns that address is seeded directly into the disposable schema (the
  // same pattern as seedMetricAnomaly in fixtures/e21-28.ts). Everything after
  // this seed runs through the real API and the real browser.
  const schema = e2eSchema();
  const existing = schema ? seedSQL(`SELECT count(*) FROM ${schema}.users WHERE email='${OIDC_EMAIL}'`) : null;
  requireFixture(existing !== null, '无法连接隔离 E2E 数据库以播种既有本地账户（需 psql 或 E2E_PG_CONTAINER）');
  requireFixture(existing === '0', '同邮箱本地账户已存在（单一 IdP 夹具身份已被其他用例使用），需在全新 schema 运行');
  const seededId = seedSQL(`INSERT INTO ${schema}.users (id, username, email, hashed_password, role, must_change_password, is_active, user_kind, mfa_enabled, auth_epoch, full_name)
    SELECT gen_random_uuid(), '${username}', '${OIDC_EMAIL}', hashed_password, 'developer', false, true, 'human', false, 0, '${OIDC_NAME}'
    FROM ${schema}.users WHERE username='e2e-admin' RETURNING id::text`);
  requireFixture(Boolean(seededId), '播种既有本地账户失败');
  const userId = (seededId ?? '').split('\n')[0]?.trim() ?? '';
  expect(userId, 'seeded local account id must be returned').toMatch(/^[0-9a-f-]{36}$/i);
  const user = expectOkList(await api.get(`admin/users/?q=${encodeURIComponent(username)}&limit=50`), 'list seeded user')
    .find((row) => row.id === userId);
  expect(user, 'seeded local account must be visible to the admin API').toBeTruthy();
  expect(user.external_id ?? null, 'fresh local account starts unbound').toBeNull();

  const login = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, { data: { username, password } });
  expect(login.status(), 'local user must log in').toBe(200);
  const oldToken = ((await login.json()) as { access_token?: string }).access_token as string;
  expect(oldToken).toBeTruthy();
  const oldApi = apiFor(request, oldToken);
  expect(expectOk(await oldApi.get('auth/me'), 'old session me').id).toBe(userId);

  await useTokenOnce(page, oldToken);
  await page.goto('/account');
  await expect(page.getByRole('heading', { name: '企业身份重绑', exact: true })).toBeVisible({ timeout: 20_000 });

  const subject = `${issuer}|${OIDC_SUBJECT}`;
  await page.locator('#oauth-rebind-subject').fill(subject);
  await page.getByRole('button', { name: '预演（只读）' }).click();
  await expect(page.getByRole('status')).toContainText('预演通过：可继续确认重绑', { timeout: 15_000 });
  await expect(page.getByText('（未绑定）', { exact: true })).toBeVisible();
  await expect(page.getByText(`oidc:${subject}`, { exact: true })).toBeVisible();
  await expect(page.getByText(OIDC_EMAIL, { exact: true })).toBeVisible();

  await page.locator('#oauth-rebind-reauth').fill(OIDC_EMAIL);
  await page.getByRole('button', { name: '确认并获取一次性确认码' }).click();
  const codeEl = page.getByTestId('oauth-rebind-code');
  await expect(codeEl).toBeVisible({ timeout: 15_000 });
  const confirmationCode = (await codeEl.innerText()).trim();
  expect(confirmationCode.length).toBeGreaterThan(20);
  expect(page.url()).not.toContain(confirmationCode);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(confirmationCode);

  // Complete the rebind in the browser through the loopback IdP.
  const callbackResponse = page.waitForResponse((r) => r.url().includes('/api/v1/auth/oauth/oidc/callback'), { timeout: 30_000 });
  await page.getByRole('button', { name: '使用新身份登录并完成换绑' }).click();
  const callback = await callbackResponse;
  expect(callback.status(), 'rebind callback must redirect with a one-time handoff').toBe(303);
  expect(callback.headers()['location'] ?? '', 'handoff code must travel only in the fragment').toContain('/login#oidc_handoff=');
  // The same browser lands on /login#oidc_handoff=... carrying the revoked
  // pre-rebind JWT in localStorage. It must exchange the one-time code for a
  // fresh session and reach the workspace automatically, without a manual SSO
  // click and without the old token redirecting away.
  await expect(page).toHaveURL(/\/$/, { timeout: 20_000 });
  await expect(page.getByText(OIDC_NAME)).toBeVisible({ timeout: 20_000 });
  const newToken = await page.evaluate(() => localStorage.getItem('token'));
  expect(newToken, 'handoff must issue a new session token').toBeTruthy();
  expect(newToken).not.toBe(oldToken);
  expect(page.url()).not.toContain('oidc_handoff');
  const handoffMe = expectOk(await apiFor(request, newToken as string).get('auth/me'), 'handoff session me');
  expect(handoffMe.id, 'handoff session must be the rebound local account').toBe(userId);
  expect(handoffMe.email).toBe(OIDC_EMAIL);

  // Refreshing the page keeps the new session (token survives reload, /auth/me 200).
  const refreshMe = page.waitForResponse((r) => r.url().includes('/api/v1/auth/me') && r.status() === 200);
  await page.reload();
  await refreshMe;
  await expect(page.getByText(OIDC_NAME)).toBeVisible({ timeout: 20_000 });
  expect(await page.evaluate(() => localStorage.getItem('token')), 'reload must keep the handoff token').toBe(newToken);
  expect(page.url(), 'reload must stay on the workspace').toMatch(/\/$/);

  // Server-side persisted result, read back with the admin API.
  const rebound = expectOkList(await api.get(`admin/users/?q=${encodeURIComponent(username)}&limit=50`), 'list rebound user')
    .find((row) => row.id === userId);
  expect(rebound?.external_id, 'external_id must be persisted as oidc:issuer|sub').toBe(`oidc:${subject}`);
  const audit = expectOkList(await api.get(`audit-logs/?action=oauth.rebind&entity_type=user&entity_id=${userId}&limit=50`), 'rebind audit');
  expect(audit).toHaveLength(1);
  const changes = String(audit[0].changes ?? '');
  expect(changes).toContain(`oidc:${subject}`);
  expect(changes).toContain('"sessions_revoked":true');
  expect(changes).toContain('"old_external_id":""');
  const allAudit = expectOkList(await api.get('audit-logs/?limit=500'), 'all audit');
  expect(JSON.stringify(allAudit), 'confirmation code must never reach audit logs').not.toContain(confirmationCode);
  expect((await oldApi.get('auth/me')).status, 'old JWT must be revoked by the auth_epoch bump').toBe(401);

  // A clean browser (no stale JWT) signs in as the rebound account through the
  // real OIDC flow, proving the persisted binding is the live one.
  const cleanContext = await browser.newContext();
  const cleanPage = await cleanContext.newPage();
  try {
    await cleanPage.goto('/login');
    await cleanPage.getByRole('button', { name: '使用企业账号登录（SSO）' }).click();
    await expect(cleanPage).toHaveURL(/\/$/, { timeout: 30_000 });
    await expect(cleanPage.getByText(OIDC_NAME)).toBeVisible({ timeout: 20_000 });
    const reboundToken = await cleanPage.evaluate(() => localStorage.getItem('token'));
    expect(reboundToken).toBeTruthy();
    const me = expectOk(await apiFor(request, reboundToken as string).get('auth/me'), 'rebound me');
    expect(me.id, 'OIDC login must resolve the rebound local account').toBe(userId);
    expect(me.external_id).toBe(`oidc:${subject}`);
    expect(me.email).toBe(OIDC_EMAIL);
  } finally {
    await cleanContext.close();
  }

  // Failure path in the real browser: a replayed/invalid handoff code is
  // refused, shows an error on /login, stores no session and does not leave a
  // stale token behind.
  const failureContext = await browser.newContext();
  await failureContext.addInitScript(() => {
    try {
      if (!sessionStorage.getItem('rdp401-seeded')) {
        localStorage.setItem('token', 'revoked-stale-token');
        sessionStorage.setItem('rdp401-seeded', '1');
      }
    } catch { /* storage unavailable */ }
  });
  const failurePage = await failureContext.newPage();
  try {
    const failed = failurePage.waitForResponse((r) => r.url().includes('/api/v1/auth/oidc/handoff'), { timeout: 30_000 });
    await failurePage.goto('/login#oidc_handoff=not-a-real-handoff-code');
    const failedResponse = await failed;
    expect(failedResponse.status(), 'invalid handoff code must be refused').toBe(401);
    await expect(failurePage.getByRole('alert')).toContainText('企业单点登录失败', { timeout: 15_000 });
    expect(failurePage.url()).not.toContain('oidc_handoff');
    expect(await failurePage.evaluate(() => localStorage.getItem('token')), 'failed handoff must not keep a stale token').toBeNull();
    expect(await failurePage.evaluate(() => localStorage.getItem('token'))).not.toBe(newToken);
    await expect(failurePage.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  } finally {
    await failureContext.close();
  }
});

function apiFor(request: APIRequestContext, token: string): Api {
  const call = async (method: string, path: string, data?: unknown) => {
    const normalized = path.startsWith('/') ? path.slice(1) : path;
    const response = await request.fetch(`${backendBaseUrl()}/api/v1/${normalized}`, {
      method, headers: { Authorization: `Bearer ${token}` }, data,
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
