/** E27: organizations/isolation, audit logs, permission matrix and OIDC login
 * fallback on the real backend. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken, type Json } from './fixtures/e21-28';
import { backendBaseUrl, seededAdmin } from './fixtures/auth';

test('enterprise page creates an organization, rejects duplicate slugs, toggles isolation and binds a portfolio', async ({ page, request }) => {
  const api = await adminApi(request);
  const suffix = uniqueSuffix();
  const slug = `e2e-org-${suffix}`;
  const name = `E2E 组织 ${suffix}`;
  const portfolio = expectOk(await api.post('portfolios/', {
    name: `E2E 组合 ${suffix}`,
    key: `PF${suffix.toUpperCase()}`.slice(0, 12),
  }), 'create portfolio');

  await useToken(page, api.token);
  await page.goto('/enterprise');
  await expect(page.getByRole('heading', { name: '组织与隔离', exact: true })).toBeVisible();
  // The page must never expose a SCIM token input.
  expect(await page.locator('input[type="password"]').count()).toBe(0);
  expect(await page.getByPlaceholder(/令牌|token/i).count()).toBe(0);

  await page.locator('#org-slug').fill(slug);
  await page.locator('#org-name').fill(name);
  await page.getByRole('button', { name: '创建组织' }).click();
  await expect(page.getByText(`组织 ${name} 已创建`)).toBeVisible({ timeout: 15_000 });

  const orgs = expectOkList(await api.get('enterprise/organizations'), 'list organizations');
  const created = orgs.find((row) => row.slug === slug);
  expect(created, 'organization must be persisted').toBeTruthy();
  expect(created.isolation_mode).toBe('portfolio_logical');
  expect(created.scim_enabled).toBe(false);

  // Duplicate slug surfaces the backend 409 detail.
  await page.locator('#org-slug').fill(slug);
  await page.locator('#org-name').fill(name);
  await page.getByRole('button', { name: '创建组织' }).click();
  await expect(page.getByRole('alert')).toContainText('组织 slug 已存在', { timeout: 15_000 });

  const row = page.getByTestId('enterprise-org-row').filter({ hasText: name });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: '启用行级组织隔离' }).click();
  await expect(page.getByText(`${name} 已切换为行级组织隔离（strict）`)).toBeVisible({ timeout: 15_000 });
  const afterToggle = expectOkList(await api.get('enterprise/organizations'), 'list organizations after toggle');
  expect(afterToggle.find((org) => org.id === created.id)?.isolation_mode).toBe('strict');

  // Restore portfolio_logical so a strict org does not fail-close unaffiliated
  // users in later specs sharing this disposable schema.
  await row.getByRole('button', { name: '切换为组合逻辑隔离' }).click();
  await expect(page.getByText(`${name} 已切换为组合逻辑隔离（portfolio_logical）`)).toBeVisible({ timeout: 15_000 });
  const restored = expectOkList(await api.get('enterprise/organizations'), 'list organizations after restore');
  expect(restored.find((org) => org.id === created.id)?.isolation_mode).toBe('portfolio_logical');

  await row.getByLabel(`为 ${name} 选择组合`).selectOption(portfolio.id);
  await row.getByRole('button', { name: '绑定' }).click();
  await expect(page.getByText(`已将组合绑定到组织 ${name}`)).toBeVisible({ timeout: 15_000 });

  // Binding is recorded in the audit trail with the portfolio id.
  const audit = expectOkList(await api.get('audit-logs/?action=organization.bind_portfolio&entity_type=organization&limit=50'), 'audit bind');
  const bound = audit.find((entry) => entry.entity_id === created.id && String(entry.changes || '').includes(portfolio.id));
  expect(bound, 'portfolio binding audit row must be persisted').toBeTruthy();
});

test('audit logs filter by action, reject invalid user ids locally and expand changes', async ({ page, request }) => {
  const api = await adminApi(request);
  const suffix = uniqueSuffix();
  expectOk(await api.post('enterprise/organizations', {
    slug: `e2e-audit-${suffix}`, name: `E2E 审计组织 ${suffix}`, isolation_mode: 'portfolio_logical', scim_enabled: false,
  }), 'seed org for audit');

  await useToken(page, api.token);
  await page.goto('/audit-logs?action=organization.create');
  await expect(page.getByRole('heading', { name: '审计日志', exact: true })).toBeVisible();
  await expect(page.locator('#audit-action')).toHaveValue('organization.create');
  const rows = page.getByTestId('audit-log-row');
  await expect(rows.first()).toBeVisible({ timeout: 15_000 });

  // Preset button sends the exact action value.
  const presetResponse = page.waitForResponse((r) => r.url().includes('/audit-logs') && r.url().includes('action=permission.update'));
  await page.getByRole('button', { name: '权限变更', exact: true }).click();
  await presetResponse;
  await expect(page.locator('#audit-action')).toHaveValue('permission.update');

  // Changes JSON can be expanded on a row that carries it.
  await page.locator('#audit-action').fill('organization.create');
  await page.getByRole('button', { name: '查询' }).click();
  await expect(rows.first()).toBeVisible({ timeout: 15_000 });
  const expand = page.getByRole('button', { name: '展开变更' }).first();
  await expect(expand).toBeVisible();
  await expand.click();
  await expect(page.getByRole('button', { name: '收起变更' }).first()).toBeVisible();

  // Invalid user id is rejected before any request is sent.
  let auditRequests = 0;
  page.on('request', (req) => { if (req.url().includes('/api/v1/audit-logs')) auditRequests += 1; });
  await page.locator('#audit-user-id').fill('not-a-uuid');
  const before = auditRequests;
  await page.getByRole('button', { name: '查询' }).click();
  await expect(page.getByRole('alert')).toContainText('用户 ID 必须为有效 UUID');
  await page.waitForTimeout(300);
  expect(auditRequests).toBe(before);
});

test('permission matrix lists ai_finops, persists a toggle and links to audit logs', async ({ page, request }) => {
  const api = await adminApi(request);
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];

  await useToken(page, api.token);
  await page.goto('/permissions');
  await expect(page.getByRole('heading', { name: '权限矩阵', exact: true })).toBeVisible();
  await expect(page.getByRole('note')).toContainText('ai_finops 为显式授权资源');
  await expect(page.getByText('AI 财务（显式授权）').first()).toBeVisible();

  const before = expectOk(await api.get(`permissions/matrix?project_id=${project.id}`), 'matrix before');
  const target = (before.permissions as Json[]).find((row) => row.resource === 'projects' && row.action === 'view' && row.role === 'owner');
  expect(target, 'owner projects.view permission must exist').toBeTruthy();
  const nextAllowed = !target.allowed;

  await page.getByRole('button', { name: '负责人 项目 查看', exact: true }).click();
  await expect.poll(async () => {
    const now = expectOk(await api.get(`permissions/matrix?project_id=${project.id}`), 'matrix after');
    return (now.permissions as Json[]).find((row) => row.resource === 'projects' && row.action === 'view' && row.role === 'owner')?.allowed;
  }, { timeout: 15_000 }).toBe(nextAllowed);

  await page.getByRole('link', { name: '查看权限变更审计' }).click();
  await expect(page).toHaveURL(/\/audit-logs\?action=permission\.update/);
  await expect(page.locator('#audit-action')).toHaveValue('permission.update');
});

test('login page performs password login and reflects OIDC availability', async ({ page, request }) => {
  const admin = seededAdmin();
  // The OIDC IdP fixture is opt-in (E2E_OIDC_IDP=1 in CI), so the login page
  // must show the real availability it was booted with: enabled when
  // /auth/oidc/login answers 200, disabled with the 501 notice otherwise.
  const oidcProbe = await request.get(`${backendBaseUrl()}/api/v1/auth/oidc/login`);
  const oidcConfigured = oidcProbe.status() === 200;
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();

  const ssoButton = page.getByRole('button', { name: '使用企业账号登录（SSO）' });
  if (oidcConfigured) {
    await expect(ssoButton).toBeEnabled();
    await expect(page.getByRole('alert')).toHaveCount(0);
  } else {
    await ssoButton.click();
    await expect(page.getByRole('alert')).toContainText('企业单点登录未配置', { timeout: 15_000 });
    await expect(ssoButton).toBeDisabled();
  }

  await page.getByPlaceholder('请输入用户名').fill(admin.username);
  await page.getByPlaceholder('请输入密码').fill(admin.password);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
  await expect(page.getByText('e2e-admin')).toBeVisible();
});
