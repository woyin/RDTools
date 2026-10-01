/** JR-AU01/AU02: AI rules stay disabled until a scoped human preview. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

test('creates a disabled AI draft rule and previews before activation', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const projectResponse = await request.post(`${backendBaseUrl()}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: `AU01 自动化 ${Date.now().toString(36)}`, key: `AU${Date.now().toString(36).slice(-6).toUpperCase()}` },
  });
  expect(projectResponse.ok()).toBeTruthy();
  const project = await projectResponse.json() as { id: string };

  await page.goto('/');
  await page.evaluate((accessToken) => localStorage.setItem('token', accessToken), token);
  await page.goto('/automations');
  await expect(page.getByRole('heading', { name: '自动化规则', exact: true })).toBeVisible();
  const projectSelect = page.getByRole('combobox', { name: '自动化项目' });
  await expect(projectSelect.locator(`option[value="${project.id}"]`)).toHaveCount(1);
  await projectSelect.selectOption(project.id);
  await page.getByRole('button', { name: '新建规则' }).click();

  const modal = page.getByRole('heading', { name: '新建自动化规则' }).locator('..').locator('..');
  await modal.getByLabel('名称').fill('事项创建需求草稿');
  await modal.getByLabel('触发器').selectOption('work_item_created');
  await expect(modal.getByLabel('AI 草稿类型')).toHaveValue('requirement_refinement');
  await modal.getByRole('button', { name: '创建', exact: true }).click();

  await expect(page.getByRole('heading', { name: '事项创建需求草稿' })).toBeVisible();
  await expect(page.getByRole('button', { name: '预览并启用' })).toBeVisible();
  await expect(page.getByText('暂无运行记录。')).toBeVisible();
  const rulesResponse = await request.get(
    `${backendBaseUrl()}/api/v1/automations?project_id=${project.id}`,
    { headers: { Authorization: `Bearer ${token}` } },
  );
  expect(rulesResponse.ok()).toBeTruthy();
  const rules = await rulesResponse.json() as Array<{ name: string; action: string; is_active: boolean }>;
  expect(rules).toContainEqual(expect.objectContaining({
    name: '事项创建需求草稿', action: 'generate_ai_draft', is_active: false,
  }));

  await page.getByRole('button', { name: '预览并启用' }).click();
  const preview = page.getByRole('region', { name: '启用前预览' });
  await expect(preview).toContainText('事项创建');
  await expect(preview).toContainText('持久待审阅草稿');
  await preview.getByRole('button', { name: '返回规则' }).click();
  await expect(preview).toHaveCount(0);
});
