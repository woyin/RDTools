/** JR-U01: the work item detail page — permalinks, field edits (status,
 * assignee), inline subtasks and links, all through the real UI.
 * Items are seeded via the API; every state change happens in the browser. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

test('permalink opens the detail page and edits flow end to end', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const api = async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    if (!response.ok()) {
      throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    }
    return response.json();
  };

  const projects = await api('GET', '/api/v1/projects');
  const project = projects.find((p: { name: string }) => p.name === 'E2E Project');

  const epic = await api('POST', '/api/v1/work-items', { title: 'U01 父级史诗', project_id: project.id, type: 'epic' });
  const component = await api('POST', `/api/v1/components/projects/${project.id}`, { name: `U01 模块 ${Date.now()}` });
  const version = await api('POST', `/api/v1/versions/projects/${project.id}`, { name: `U01-v${Date.now()}` });

  // Seed two items via API; the UI legs exercise the detail page on them.
  const source = await api('POST', '/api/v1/work-items', {
    title: 'U01 详情页事项',
    project_id: project.id,
    parent_id: epic.id,
  });
  const target = await api('POST', '/api/v1/work-items', {
    title: 'U01 关联目标事项',
    project_id: project.id,
  });

  await page.goto('/');
  await page.evaluate(({ token, projectId }) => {
    localStorage.setItem('token', token);
    localStorage.setItem('selectedProjectId', projectId);
  }, { token, projectId: String(project.id) });

  // 1. Open the permalink directly.
  await page.goto(`/browse/${source.key}`);
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await expect(page.getByTestId('detail-key')).toHaveText(source.key);
  await expect(page.getByTestId('detail-title-input')).toHaveValue('U01 详情页事项');

  await expect(page.getByTestId('detail-parent-link')).toContainText(epic.key);
  await page.getByTestId('detail-priority-select').selectOption('critical');
  await expect.poll(async () => (await api('GET', `/api/v1/work-items/${source.id}`)).priority).toBe('critical');
  await page.getByTestId('detail-component-select').selectOption(component.id);
  await expect(page.getByRole('button', { name: `移除组件 ${component.name}` })).toBeVisible();
  await page.getByTestId('detail-fix-version-select').selectOption(version.id);
  await expect(page.getByRole('button', { name: `移除修复版本 ${version.name}` })).toBeVisible();

  // 2. Change status through the transitions dropdown.
  const statusSelect = page.getByTestId('detail-status-select');
  await statusSelect.selectOption({ index: 1 }); // first reachable transition target
  await page.waitForResponse((response) =>
    response.url().includes(`/api/v1/work-items/${source.id}`) && response.request().method() === 'PUT');
  await expect(page.getByTestId('conflict-banner')).toBeHidden();

  // 3. Change the assignee (first real member).
  const assigneeSelect = page.getByTestId('detail-assignee-select');
  const memberCount = await assigneeSelect.locator('option').count();
  if (memberCount > 1) {
    await assigneeSelect.selectOption({ index: 1 });
    await page.waitForResponse((response) =>
      response.url().includes(`/api/v1/work-items/${source.id}`) && response.request().method() === 'PUT');
  }

  // 4. Create a subtask inline.
  await page.getByTestId('add-subtask-input').fill('U01 内联子任务');
  await page.getByTestId('add-subtask-btn').click();
  await expect(page.getByTestId('detail-subtasks')).toContainText('U01 内联子任务');

  // 5. Link the second item by key.
  await page.getByTestId('link-type-select').selectOption('relates_to');
  await page.getByTestId('link-target-input').fill(target.key);
  await page.getByTestId('add-link-btn').click();
  await expect(page.getByTestId('detail-links')).toContainText(target.key);

  // 6. The permalink survives a reload (fields persisted).
  await page.reload();
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await expect(page.getByTestId('detail-subtasks')).toContainText('U01 内联子任务');
  await expect(page.getByTestId('detail-links')).toContainText(target.key);
  await expect(page.getByTestId('detail-parent-link')).toContainText(epic.key);
  await expect(page.getByTestId('detail-priority-select')).toHaveValue('critical');

  // The pool renders the same component and failures retain the entered title.
  await page.goto(`/work-items?selected=${source.key}`);
  await expect(page.getByTestId('detail-key')).toHaveText(source.key);
  await page.route(`**/api/v1/work-items/${source.id}`, async (route) => {
    if (route.request().method() === 'PUT') await route.fulfill({ status: 422, json: { detail: [{ loc: ['body', 'title'], msg: '标题保存被拒绝' }] } });
    else await route.continue();
  });
  await page.getByTestId('detail-title-input').fill('保留的失败输入');
  await page.getByTestId('detail-title-input').blur();
  await expect(page.getByTestId('detail-save-error')).toContainText('标题保存被拒绝');
  await expect(page.getByTestId('detail-title-input')).toHaveValue('保留的失败输入');
});

test('an unknown key shows the not-found page', async ({ page, request }) => {
  const token = await loginViaApi(request);
  await page.goto('/');
  await page.evaluate((t) => localStorage.setItem('token', t), token);
  await page.goto('/browse/NOPE-999');
  await expect(page.getByTestId('detail-not-found')).toBeVisible();
});
