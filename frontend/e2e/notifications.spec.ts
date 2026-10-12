/** JR-U08: notification e2e — user A mentions user B in a work item
 * description; B logs in, sees the unread badge on /notifications, and
 * clicking the notification navigates to the item permalink (/browse/KEY).
 * Watch/auto-watch backend semantics are covered by test_work_item_notifications.py. */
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

test('mention produces an unread notification that deep-links to the item', async ({ page, request }) => {
  test.setTimeout(60_000);
  const suffix = Date.now().toString(36);

  // User B registers through the real API.
  const registerRes = await request.post(`${backendBaseUrl()}/api/v1/auth/register`, {
    data: {
      username: `e2e-b-${suffix}`,
      email: `e2e-b-${suffix}@example.com`,
      password: 'E2eBPassword1!',
    },
  });
  expect(registerRes.ok(), await registerRes.text()).toBeTruthy();
  const userB = await registerRes.json();

  const bLoginRes = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
    data: { username: `e2e-b-${suffix}`, password: 'E2eBPassword1!' },
  });
  expect(bLoginRes.ok(), await bLoginRes.text()).toBeTruthy();
  const bToken = (await bLoginRes.json()).access_token as string;

  // Admin (user A) seeds project + item and adds B to the project.
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 通知 ${suffix}`,
    key: `NT${suffix.slice(-6).toUpperCase()}`,
  });
  await api('POST', `/api/v1/teams/projects/${project.id}/members`, {
    user_id: userB.id,
    role: 'member',
  });
  const item = await api('POST', '/api/v1/work-items', {
    title: `通知事项 ${suffix}`,
    project_id: project.id,
    type: 'task',
  });
  const updated = await api('PUT', `/api/v1/work-items/${item.id}`, {
    description: `请 @[B](user:${userB.id}) 处理这里`,
    expected_revision: item.revision,
  });
  expect(updated.key, 'item exposes a permalink key').toBeTruthy();

  // B opens the notification center in the browser.
  await page.goto('/');
  await page.evaluate((t) => localStorage.setItem('token', t), bToken);
  await page.goto('/notifications');
  await page.evaluate((id) => localStorage.setItem('selectedProjectId', id), project.id);
  await page.reload();

  await expect(page.getByTestId('unread-badge')).toContainText('1');
  const row = page.getByTestId('notification-row').first();
  await expect(row).toContainText('提及了你');
  await expect(row.getByTestId('unread-dot')).toBeVisible();

  // Clicking the notification marks it read and deep-links to the item.
  await row.click();
  await expect(page).toHaveURL(new RegExp(`/browse/${updated.key}$`, 'i'));
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await expect(page.getByTestId('detail-key')).toHaveText(new RegExp(updated.key, 'i'));
});

test('member reaches the notification center from the sidebar and the header badge', async ({ page, request }) => {
  test.setTimeout(60_000);
  const suffix = Date.now().toString(36);

  const registerRes = await request.post(`${backendBaseUrl()}/api/v1/auth/register`, {
    data: {
      username: `e2e-c-${suffix}`,
      email: `e2e-c-${suffix}@example.com`,
      password: 'E2eBPassword1!',
    },
  });
  expect(registerRes.ok(), await registerRes.text()).toBeTruthy();
  const userC = await registerRes.json();
  const cLoginRes = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
    data: { username: `e2e-c-${suffix}`, password: 'E2eBPassword1!' },
  });
  expect(cLoginRes.ok(), await cLoginRes.text()).toBeTruthy();
  const cToken = (await cLoginRes.json()).access_token as string;

  // Admin seeds a project where C is a plain member, then mentions C.
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 通知入口 ${suffix}`,
    key: `NC${suffix.slice(-6).toUpperCase()}`,
  });
  await api('POST', `/api/v1/teams/projects/${project.id}/members`, {
    user_id: userC.id,
    role: 'member',
  });
  const item = await api('POST', '/api/v1/work-items', {
    title: `入口事项 ${suffix}`,
    project_id: project.id,
    type: 'task',
  });
  await api('PUT', `/api/v1/work-items/${item.id}`, {
    description: `请 @[C](user:${userC.id}) 看一下`,
    expected_revision: item.revision,
  });

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
  }, { accessToken: cToken, projectId: project.id });
  await page.goto('/');

  // A member never sees the 管理 group, so the entry must live elsewhere.
  const sidebar = page.locator('aside');
  await expect(sidebar.getByText('通知中心', { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(sidebar.getByText('组织', { exact: true })).toHaveCount(0);

  // The header badge reflects the unread count and opens the center.
  await expect(page.getByTestId('header-unread-badge')).toContainText('1', { timeout: 15_000 });
  await page.getByTestId('header-notification-button').click();
  await expect(page).toHaveURL(/\/notifications$/);
  // The page keeps its own project selector; point it at the seeded project
  // instead of assuming which project its list returns first.
  await page.locator('main select').selectOption({ label: project.name });
  await expect(page.getByTestId('unread-badge')).toContainText('1');
});
