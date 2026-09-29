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

  // Seed two items via API; the UI legs exercise the detail page on them.
  const source = await api('POST', '/api/v1/work-items', {
    title: 'U01 详情页事项',
    project_id: project.id,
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
});

test('an unknown key shows the not-found page', async ({ page, request }) => {
  const token = await loginViaApi(request);
  await page.goto('/');
  await page.evaluate((t) => localStorage.setItem('token', t), token);
  await page.goto('/browse/NOPE-999');
  await expect(page.getByTestId('detail-not-found')).toBeVisible();
});
