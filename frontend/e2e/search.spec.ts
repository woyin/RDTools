/** JR-U06: issue navigator e2e — build a query in basic mode, save it as a
 * shared filter, re-open it from the saved-filter bar, re-run a shared ?q=
 * URL from scratch, favorite it, and export the results as CSV. Items are
 * seeded via the API; permission-filtered results are covered by the RQL
 * backend tests (JR-U05). */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function makeApi(request: import('@playwright/test').APIRequestContext, token: string) {
  return async (method: string, path: string, data?: unknown) => {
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
}

test('navigator: build query, save shared filter, reopen, share URL, favorite, export', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 导航器 ${suffix}`,
    key: `EN${suffix}`,
  });

  const bug = await api('POST', '/api/v1/work-items', {
    title: `导航器缺陷 ${suffix}`,
    project_id: project.id,
    type: 'bug',
    priority: 'high',
  });
  const task = await api('POST', '/api/v1/work-items', {
    title: `导航器任务 ${suffix}`,
    project_id: project.id,
    type: 'task',
    priority: 'low',
  });

  await page.goto('/');
  await page.evaluate((t) => localStorage.setItem('token', t), token);
  await page.goto('/work-items');
  await page.evaluate((id) => localStorage.setItem('selectedProjectId', id), project.id);
  await page.reload();
  await expect(page.getByTestId('item-navigator')).toBeVisible();

  // -- Basic mode: build type = 'bug' and run the search.
  await page.getByTestId('cond-field-0').selectOption('type');
  await page.getByTestId('cond-value-0').fill('bug');
  await page.getByTestId('run-search').click();

  await expect(page.getByTestId(`result-row-${bug.key}`)).toBeVisible();
  await expect(page.getByTestId(`result-row-${task.key}`)).toHaveCount(0);
  // RQL searches every project visible to this user unless the query adds a
  // project clause. Other E2E journeys may have created visible bug items, so
  // assert that the result count is well-formed instead of assuming an empty
  // shared database beyond the two records created above.
  await expect(page.getByTestId('results-total')).toHaveText(/^共 \d+ 条$/);
  // The executed query is shareable via ?q=.
  expect(new URL(page.url()).searchParams.get('q')).toBe("type = 'bug' ORDER BY created DESC");

  // -- Save it as a shared filter.
  await page.getByTestId('save-filter-name').fill('导航器共享缺陷');
  await page.getByTestId('save-filter-shared').check();
  await page.getByTestId('save-filter').click();
  await expect(page.getByTestId('navigator-notice')).toContainText('已保存');

  // -- A fresh page load re-runs a shared ?q= URL (advanced mode).
  await page.goto(`/work-items?q=${encodeURIComponent("type = 'bug'")}`);
  await expect(page.getByTestId('rql-input')).toHaveValue("type = 'bug'");
  await expect(page.getByTestId(`result-row-${bug.key}`)).toBeVisible();
  await expect(page.getByTestId(`result-row-${task.key}`)).toHaveCount(0);

  // -- Saved filter round-trip: apply it from the bar and favorite it.
  const apply = page.getByTestId(/^apply-filter-/).first();
  await page.goto('/work-items');
  await expect(page.getByTestId('item-navigator')).toBeVisible();
  await apply.click();
  await expect(page.getByTestId('rql-input')).toHaveValue("type = 'bug' ORDER BY created DESC");
  await expect(page.getByTestId(`result-row-${bug.key}`)).toBeVisible();

  const fav = page.getByTestId(/^favorite-filter-/).first();
  await fav.click();
  await expect(page.getByTestId(/^favorite-filter-/).first()).toHaveText('★');

  // -- Export the current query as CSV.
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('export-csv').click(),
  ]);
  expect(download.suggestedFilename()).toBe('work_items_search.csv');
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk as Buffer);
  const csv = Buffer.concat(chunks).toString('utf-8');
  expect(csv).toContain(bug.key);
  expect(csv).not.toContain(task.key);
});

test('navigator: bulk edit assigns owner and transitions status atomically (JR-U07)', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 批量编辑 ${suffix}`,
    key: `EB${suffix}`,
  });

  const one = await api('POST', '/api/v1/work-items', {
    title: `批量事项一 ${suffix}`, project_id: project.id, type: 'task',
  });
  const two = await api('POST', '/api/v1/work-items', {
    title: `批量事项二 ${suffix}`, project_id: project.id, type: 'task',
  });

  // Bulk assign needs a member row: fresh projects don't auto-add the owner
  // to project_members, so add the current user explicitly.
  const me = await api('GET', '/api/v1/auth/me');
  await api('POST', `/api/v1/teams/projects/${project.id}/members`, {
    user_id: me.id,
    role: 'member',
  });

  await page.goto('/');
  await page.evaluate((t) => localStorage.setItem('token', t), token);
  await page.goto('/work-items');
  await page.evaluate((id) => localStorage.setItem('selectedProjectId', id), project.id);
  await page.reload();
  await expect(page.getByTestId('item-navigator')).toBeVisible();

  await page.getByTestId('cond-field-0').selectOption('type');
  await page.getByTestId('cond-value-0').fill('task');
  await page.getByTestId('run-search').click();
  await expect(page.getByTestId(`result-row-${one.key}`)).toBeVisible();
  await expect(page.getByTestId(`result-row-${two.key}`)).toBeVisible();

  // Select both rows; the bulk bar appears with a count.
  await page.getByTestId(`row-select-${one.key}`).check();
  await page.getByTestId(`row-select-${two.key}`).check();
  await expect(page.getByTestId('bulk-count')).toHaveText('已选 2 项');

  // Bulk transition to in_progress and bulk assign to the project member (me).
  await page.getByTestId('bulk-status-select').selectOption('in_progress');
  const ownerOption = page
    .getByTestId('bulk-assignee-select')
    .locator('option')
    .nth(1);
  const ownerValue = await ownerOption.getAttribute('value');
  expect(ownerValue).toBe(me.id);
  await page.getByTestId('bulk-assignee-select').selectOption(ownerValue ?? '');
  await page.getByTestId('bulk-apply').click();

  await expect(page.getByTestId('navigator-notice')).toContainText('已批量更新 2 个事项');

  const gotOne = await api('GET', `/api/v1/work-items/${one.id}`);
  const gotTwo = await api('GET', `/api/v1/work-items/${two.id}`);
  expect(gotOne.status).toBe('in_progress');
  expect(gotOne.owner_id).toBe(ownerValue);
  expect(gotTwo.status).toBe('in_progress');
  expect(gotTwo.owner_id).toBe(ownerValue);
});
