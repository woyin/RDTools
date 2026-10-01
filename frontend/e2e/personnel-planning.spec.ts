/** JR-PM02: project people load uses persisted estimates and capacity settings. */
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

test('configures capacity and calculates the project people load by date range', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `PM02 人员负荷 ${suffix}`,
    key: `PM${suffix.slice(-6)}`,
  }) as { id: string; owner_id: string };
  await api('POST', '/api/v1/work-items', {
    title: `三工作日估算 ${suffix}`,
    project_id: project.id,
    owner_id: project.owner_id,
    type: 'task',
    status: 'in_progress',
    start_date: '2026-10-05',
    due_date: '2026-10-07',
    remaining_estimate: 12,
    story_points: 5,
  });

  await page.goto('/');
  await page.evaluate(({ accessToken, id }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', id);
  }, { accessToken: token, id: project.id });
  await page.goto(`/projects/${project.id}`);
  await page.getByRole('button', { name: '人员负荷' }).click();
  await expect(page.getByRole('heading', { name: '人员负荷与容量' })).toBeVisible();

  const start = page.getByLabel('开始日期');
  const end = page.getByLabel('结束日期');
  const asOf = page.getByLabel('计算基准日 as_of');
  await start.fill('2026-10-05');
  await end.fill('2026-10-07');
  await asOf.fill('2026-10-05');
  await expect(page.getByText('区间 2026-10-05 至 2026-10-07')).toBeVisible();
  const userName = String(await api('GET', '/api/v1/auth/me').then((user) => user.full_name || user.username));
  const memberRow = page.getByRole('row').filter({ hasText: userName });
  await expect(memberRow).toContainText('12 小时');
  await expect(memberRow).toContainText('未知');

  await page.getByLabel(`${userName} 每日工时`).fill('8');
  await page.getByLabel(`${userName} 项目容量份额（%）`).fill('50');
  await page.getByLabel(`${userName} 添加不可用日期`).fill('2026-10-06');
  await page.getByRole('button', { name: '添加日期' }).click();
  await page.getByRole('button', { name: `保存 ${userName} 容量` }).click();

  await expect(page.getByText(`${userName}的容量设置已保存`)).toBeVisible();
  await expect(memberRow).toContainText('8 小时');
  await expect(memberRow).toContainText('12 小时');
  await expect(memberRow).toContainText('超负荷');
  await expect(memberRow.locator('td').nth(3)).toHaveText('5', { timeout: 10_000 });
});
