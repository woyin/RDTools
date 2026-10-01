/** JR-U10: realtime board updates — user A edits a work item on the detail
 * page; user B's open board reflects the change within 3 seconds without a
 * manual refresh (SSE push + debounced reload). Backend permission rejection
 * (403) and Last-Event-ID resume across a disconnect are covered by
 * tests/test_project_stream.py. */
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

test('a remote edit lands on another user’s board within 3 seconds', async ({ browser, request }) => {
  test.setTimeout(60_000);
  const suffix = Date.now().toString(36);

  // User B registers + logs in through the real API.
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

  // Admin (user A) seeds the project + item and adds B to the project.
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 实时 ${suffix}`,
    key: `RT${suffix.slice(-6).toUpperCase()}`,
  });
  await api('POST', `/api/v1/teams/projects/${project.id}/members`, {
    user_id: userB.id,
    role: 'member',
  });
  const item = await api('POST', '/api/v1/work-items', {
    title: `实时事项 ${suffix}`,
    project_id: project.id,
    type: 'task',
  });
  const itemKey = item.key as string;

  // B opens the board first — this subscribes to the project stream.
  const contextB = await browser.newContext();
  const pageB = await contextB.newPage();
  await pageB.goto('/');
  await pageB.evaluate((t) => localStorage.setItem('token', t), bToken);
  await pageB.goto(`/projects/${project.key}/board`);
  await expect(pageB.getByTestId('board-mode-backlog')).toBeVisible();
  await expect(pageB.getByTestId(`board-card-${itemKey}`)).toBeVisible({ timeout: 15_000 });

  // A edits the item title on the detail page (save fires on blur).
  const contextA = await browser.newContext();
  const pageA = await contextA.newPage();
  await pageA.goto('/');
  await pageA.evaluate((t) => localStorage.setItem('token', t), token);
  await pageA.goto(`/browse/${itemKey}`);
  await expect(pageA.getByTestId('detail-title-input')).toBeVisible({ timeout: 15_000 });
  const newTitle = `实时改题 ${suffix}`;
  await pageA.getByTestId('detail-title-input').fill(newTitle);
  await pageA.getByTestId('detail-title-input').blur();

  // B's board must show the new title within 3 seconds — the assertion
  // timeout itself is the 3-second budget (SSE push + 400ms debounce).
  await expect(pageB.getByTestId(`board-card-${itemKey}`)).toContainText(newTitle, {
    timeout: 3_000,
  });

  await contextA.close();
  await contextB.close();
});
