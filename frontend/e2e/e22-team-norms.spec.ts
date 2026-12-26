/** E22: team norms — versioned save, persistence and 409 conflict recovery on
 * the real backend. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken } from './fixtures/e21-28';

test('team norms save persists and a stale version surfaces a 409 conflict', async ({ page, request }) => {
  const api = await adminApi(request);
  const suffix = uniqueSuffix();
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  expect(project?.id).toBeTruthy();

  const team = expectOk(await api.post('teams', {
    name: `E2E 规范团队 ${suffix}`,
    key: `NT${suffix.toUpperCase()}`.slice(0, 12),
  }), 'create team');
  expect(team?.id).toBeTruthy();
  expectOk(await api.post(`projects/${project.id}/teams`, { team_id: team.id, role: 'member' }), 'link team to project');

  // Fresh scope inherits from project DoD (placeholder, no persisted row yet).
  const placeholder = expectOk(await api.get(`teams/${team.id}/norms?project_id=${project.id}`), 'get norms placeholder');
  expect(placeholder.id).toBeNull();
  expect(placeholder.inherited_from).toBe('project_dod');

  await useToken(page, api.token);
  await page.goto('/team');
  await expect(page.getByRole('heading', { name: '团队管理', exact: true })).toBeVisible();
  const projectSelect = page.locator('main select').filter({ has: page.locator(`option[value="${project.id}"]`) });
  await projectSelect.selectOption(project.id);
  await expect(page.locator('#team-norms-team')).toBeVisible();
  await page.locator('#team-norms-team').selectOption(team.id);
  await expect(page.getByText(/当前范围尚未保存团队规范/)).toBeVisible({ timeout: 15_000 });

  await page.getByLabel('覆盖 DoD 条款（不勾选则继承项目 DoD 条款）').check();
  await page.getByLabel('独立代码评审').check();
  await page.locator('#norm-enforce_on_done').selectOption('true');
  await page.locator('#norm-max_pending_reviews_warn').fill('5');
  await page.getByRole('button', { name: '保存团队规范' }).click();
  await expect(page.getByText('团队规范已保存（版本 1）')).toBeVisible({ timeout: 15_000 });

  const saved = expectOk(await api.get(`teams/${team.id}/norms?project_id=${project.id}`), 'get norms after save');
  expect(saved.version).toBe(1);
  expect(saved.norms?.enforce_on_done).toBe(true);
  expect(saved.norms?.enabled_clauses).toContain('independent_code_review');
  expect(saved.norms?.max_pending_reviews_warn).toBe(5);

  // Another writer advances the version; the page still holds version 1.
  const concurrent = await api.put(`teams/${team.id}/norms`, {
    project_id: project.id,
    norms: { ...saved.norms, max_pending_reviews_warn: 9 },
    version: 1,
  });
  expect(concurrent.status).toBe(200);
  expect(concurrent.body?.version).toBe(2);

  await page.locator('#norm-max_pending_reviews_warn').fill('7');
  await page.getByRole('button', { name: '保存团队规范' }).click();
  await expect(page.getByText(/版本冲突/)).toBeVisible({ timeout: 15_000 });
  const reload = page.getByRole('button', { name: '重新加载' });
  await expect(reload).toBeVisible();
  await reload.click();
  await expect(page.getByText(/已保存团队规范，版本 2/)).toBeVisible({ timeout: 15_000 });

  const finalRow = expectOk(await api.get(`teams/${team.id}/norms?project_id=${project.id}`), 'get norms after reload');
  expect(finalRow.version).toBe(2);
  expect(finalRow.norms?.max_pending_reviews_warn).toBe(9);
});
