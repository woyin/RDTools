/** JR-PM01: estimate changes and actual time logs use the same visible item. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

function localToday(): string {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
}

test('edits estimates and records, updates, and removes actual hours', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const api = async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    if (!response.ok()) throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    return response.json();
  };
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `PM01 工时 ${suffix}`, key: `TM${suffix.slice(-6)}`,
  }) as { id: string };
  const item = await api('POST', '/api/v1/work-items', {
    title: `工时记录事项 ${suffix}`, type: 'task', project_id: project.id,
  }) as { id: string; key: string };

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
  }, { accessToken: token, projectId: project.id });
  await page.goto(`/browse/${item.key}`);
  const panel = page.getByTestId('detail-time-tracking');
  await expect(panel).toBeVisible();

  await panel.getByLabel('原始估算（小时）').fill('5');
  await panel.getByLabel('剩余估算（小时）').fill('3');
  await panel.getByTestId('save-estimates').click();
  await expect.poll(async () => {
    const saved = await api('GET', `/api/v1/work-items/${item.id}`) as {
      original_estimate: number; remaining_estimate: number;
    };
    return [saved.original_estimate, saved.remaining_estimate];
  }).toEqual([5, 3]);

  await panel.getByLabel('登记工时').fill('2.5');
  await panel.getByLabel('工时日期').fill(localToday());
  await panel.getByLabel('工时说明').fill('PM01 浏览器工时验证');
  await panel.getByTestId('create-time-log').click();
  const log = panel.getByTestId('time-log-list').getByRole('listitem').first();
  await expect(log).toContainText('PM01 浏览器工时验证');
  await expect(log).toContainText('2.5 小时');
  await expect(panel.getByTestId('time-log-total')).toContainText('2.5 小时');

  await log.getByRole('button', { name: '修改工时记录' }).click();
  await panel.getByLabel('修改工时').fill('1.75');
  await log.getByRole('button', { name: '保存' }).click();
  await expect(panel.getByTestId('time-log-total')).toContainText('1.75 小时');

  await log.getByRole('button', { name: '删除工时记录' }).click();
  await expect(panel.getByTestId('time-log-total')).toContainText('0 小时');
  await expect(panel.getByText('暂无工时记录')).toBeVisible();
});
