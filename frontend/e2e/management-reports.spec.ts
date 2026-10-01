/** JR-PM05: management report totals reconcile to project time log records. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

function localToday(): string {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
}

test('management report reconciles actual hours to the selected date range', async ({ page, request }) => {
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
    name: `PM05 管理报表 ${suffix}`, key: `MR${suffix.slice(-6)}`,
  }) as { id: string };
  const item = await api('POST', '/api/v1/work-items', {
    title: `报表工时来源 ${suffix}`, type: 'task', project_id: project.id,
    original_estimate: 6, remaining_estimate: 2,
  }) as { id: string };
  await api('POST', '/api/v1/time-logs', {
    work_item_id: item.id, hours: 3.5, logged_date: localToday(),
    activity_type: 'development', description: `PM05 report ${suffix}`,
  });

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
  }, { accessToken: token, projectId: project.id });
  await page.goto(`/sprint-reports?project_id=${project.id}`);
  const report = page.getByTestId('project-management-reports');
  await expect(report.getByRole('heading', { name: '项目管理汇总' })).toBeVisible();
  await report.getByLabel('开始日期').fill(localToday());
  await report.getByLabel('结束日期').fill(localToday());
  await report.getByLabel('统计时点').fill(localToday());
  await report.getByRole('button', { name: '查询' }).click();
  await expect(report.getByTestId('management-actual-hours')).toContainText('3.5 小时');
  await expect(report.getByText(/可见事项 1 项/)).toBeVisible();
});
