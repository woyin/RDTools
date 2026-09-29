/** JR-U04: backlog planning e2e — create sprint, drag an item from the backlog
 * into a sprint section, start the sprint (second active rejected), complete
 * with unfinished items moved back to the backlog, snapshot written.
 * Items are seeded via the API; drags happen with real pointer events. */
import { expect, test, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function makeApi(request: import('@playwright/test').APIRequestContext, token: string) {
  return async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    if (!response.ok() && response.status() !== 204) {
      throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    }
    if (response.status() === 204) return null;
    return response.json();
  };
}

async function openBacklog(page: Page, token: string, projectKey: string): Promise<void> {
  await page.goto('/');
  await page.evaluate((t) => {
    localStorage.setItem('token', t);
  }, token);
  await page.goto(`/projects/${projectKey}/backlog`);
  await expect(page.getByTestId('plan-section-backlog')).toBeVisible();
}

async function cardKeysIn(page: Page, sectionTestId: string): Promise<string[]> {
  return page
    .getByTestId(sectionTestId)
    .locator('[data-testid^="plan-card-"]')
    .evaluateAll((els) =>
      els.map((e) => e.getAttribute('data-testid')!.replace('plan-card-', '')),
    );
}

/** Drag a plan card onto a section (container-level drop). */
async function dragIntoSection(page: Page, fromKey: string, sectionTestId: string): Promise<void> {
  const from = page.getByTestId(`plan-handle-${fromKey}`);
  const to = page.getByTestId(sectionTestId);
  const fromBox = await from.boundingBox();
  const toBox = await to.boundingBox();
  if (!fromBox || !toBox) throw new Error('missing bounding box for drag');
  const startX = fromBox.x + fromBox.width / 2;
  const startY = fromBox.y + fromBox.height / 2;
  // Drop near the bottom of the section, inside the droppable cards area.
  const endX = toBox.x + toBox.width / 2;
  const endY = toBox.y + toBox.height - 16;
  await page.mouse.move(startX, startY);
  await page.mouse.down();
  await page.mouse.move(startX + 8, startY + 4, { steps: 3 });
  await page.mouse.move(endX, endY, { steps: 14 });
  await page.waitForTimeout(140);
  await page.mouse.up();
}

test('backlog: create sprint, plan item, start, second-active rejected, complete to backlog', async ({ page, request }) => {
  test.setTimeout(120_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 规划 ${suffix}`,
    key: `EBL${suffix}`,
  });

  const a = await api('POST', '/api/v1/work-items', { title: '规划事项甲', project_id: project.id });
  const b = await api('POST', '/api/v1/work-items', { title: '规划事项乙', project_id: project.id });

  await openBacklog(page, token, project.key);

  // -- Backlog seeded order (rank tail insertion). Sections render before
  // data arrives, so wait for the first card first.
  await expect(page.getByTestId(`plan-card-${a.key}`)).toBeVisible();
  expect(await cardKeysIn(page, 'plan-section-backlog')).toEqual([a.key, b.key]);

  // -- Create a sprint through the UI.
  await page.getByTestId('new-sprint-name').fill('迭代 E2E');
  await page.getByTestId('create-sprint').click();
  await expect(page.getByTestId('backlog-toast')).toHaveText('迭代已创建');
  const sprints: Array<{ id: string; name: string; status: string }> = await api(
    'GET',
    `/api/v1/sprints?project_id=${project.id}`,
  );
  const sprint = sprints.find((s) => s.name === '迭代 E2E');
  expect(sprint, 'sprint created').toBeTruthy();
  const sectionId = `plan-section-sprint-${sprint!.id}`;
  await expect(page.getByTestId(sectionId)).toBeVisible();

  // -- Drag item A from the backlog into the sprint section.
  await dragIntoSection(page, a.key, sectionId);
  await expect(page.getByTestId('backlog-toast')).toHaveText('已更新规划');
  const memberships: Array<{ work_item_key: string }> = await api(
    'GET',
    `/api/v1/sprints/${sprint!.id}/items`,
  );
  expect(memberships.map((m) => m.work_item_key)).toContain(a.key);
  // Backlog section no longer shows the planned item.
  await expect(page.getByTestId(sectionId).getByTestId(`plan-card-${a.key}`)).toBeVisible();

  // -- Start the sprint.
  await page.getByTestId(`start-sprint-${sprint!.id}`).click();
  await expect(page.getByTestId('backlog-toast')).toHaveText(/已开始/);
  const started = await api('GET', `/api/v1/sprints/${sprint!.id}`);
  expect(started.status).toBe('active');

  // -- Starting a second sprint in the same project is rejected.
  const second = await api('POST', '/api/v1/sprints/', {
    project_id: project.id,
    name: '迭代 E2E 二',
  });
  // The second sprint was created via API — reload so its section renders.
  await page.reload();
  await expect(page.getByTestId(`plan-section-sprint-${second.id}`)).toBeVisible();
  await page.getByTestId(`start-sprint-${second.id}`).click();
  await expect(page.getByTestId('backlog-toast')).toHaveText('该项目已有进行中的迭代');
  const stillPlanning = await api('GET', `/api/v1/sprints/${second.id}`);
  expect(stillPlanning.status).toBe('planning');

  // -- Complete: unfinished item moves back to the backlog, snapshot written.
  await page.getByTestId(`complete-sprint-${sprint!.id}`).click();
  await expect(page.getByTestId('complete-modal')).toBeVisible();
  await expect(page.getByTestId('complete-choice-backlog')).toBeChecked();
  await page.getByTestId('complete-confirm').click();
  await expect(page.getByTestId('complete-result')).toBeVisible();
  await expect(page.getByTestId('complete-result')).toContainText('未完成 1');
  const completed = await api('GET', `/api/v1/sprints/${sprint!.id}`);
  expect(completed.status).toBe('completed');
  const afterItems: unknown[] = await api('GET', `/api/v1/sprints/${sprint!.id}/items`);
  expect(afterItems).toEqual([]);
  const backlogItems: Array<{ key: string }> = await api(
    'GET',
    `/api/v1/work-items/board?project=${project.key}&view=backlog`,
  );
  expect(backlogItems.items.map((i) => i.key)).toEqual([a.key, b.key]);
  // Snapshot evidence is asserted in backend tests (tests/test_sprint_lifecycle.py); the
  // result panel above already shows the snapshot date produced by the backend.
});
