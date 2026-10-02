/** Q03: one project carries browser-created assignments, dependencies, dates,
 * estimates and actual hours into the same management report. */
import { expect, test, type APIRequestContext } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

function today(): string {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

test('traditional project journey reconciles assigned planned tasks, dependencies and logged hours', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const api = async <T,>(method: string, path: string, data?: unknown): Promise<T> => {
    const response = await request.fetch(`${backendBaseUrl()}/api/v1${path}`, {
      method, headers: { Authorization: `Bearer ${token}` }, data,
    });
    expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy();
    return await response.json() as T;
  };
  type Item = { id: string; key: string; title: string; owner_id: string; start_date: string; due_date: string; original_estimate: number; remaining_estimate: number };
  const suffix = Date.now().toString(36).toUpperCase();
  // Only project provisioning uses the API. All business changes below use UI.
  const project = await api<{ id: string; key: string; owner_id: string }>('POST', '/projects', { name: `Q03 journey ${suffix}`, key: `J${suffix.slice(-7)}` });
  await page.goto('/');
  await page.evaluate(({ token, project }) => {
    localStorage.setItem('token', token);
    localStorage.setItem('selectedProjectId', project.id);
    localStorage.setItem('selectedProjectKey', project.key);
  }, { token, project });

  const readReport = async (hours: number, itemCount: number) => {
    await page.goto(`/sprint-reports?project_id=${project.id}`);
    const report = page.getByTestId('project-management-reports');
    await report.getByLabel('开始日期').fill(today());
    await report.getByLabel('结束日期').fill(today());
    await report.getByLabel('统计时点').fill(today());
    await report.getByRole('button', { name: '查询', exact: true }).click();
    await expect(report.getByTestId('management-actual-hours')).toContainText(`${hours} 小时`);
    await expect(report.getByText(`可见事项 ${itemCount} 项`, { exact: false })).toBeVisible();
  };
  await readReport(0, 0);
  await page.goto(`/work-items?project_id=${project.id}`);
  const titles = [`Q03 prerequisite ${suffix}`, `Q03 delivery ${suffix}`];
  for (const title of titles) {
    await page.getByRole('banner').getByRole('button', { name: '创建', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '快速创建事项' });
    await dialog.getByLabel('项目', { exact: true }).selectOption(project.id);
    await dialog.getByLabel('类型', { exact: true }).selectOption('task');
    await dialog.getByLabel('标题', { exact: true }).fill(title);
    await dialog.getByLabel('负责人', { exact: true }).selectOption(project.owner_id);
    await dialog.getByRole('button', { name: '创建事项', exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole('button', { name: '打开事项', exact: true }).click();
    await expect(page.getByTestId('detail-title-input')).toHaveValue(title);
  }
  const items = await api<Item[]>('GET', `/work-items?project_id=${project.id}`);
  expect(items).toHaveLength(2);
  const prerequisite = items.find((item) => item.title === titles[0])!;
  const delivery = items.find((item) => item.title === titles[1])!;
  expect(items.every((item) => item.owner_id === project.owner_id)).toBe(true);

  await page.goto(`/browse/${prerequisite.key}`);
  const links = page.getByTestId('detail-links');
  await links.getByTestId('link-type-select').selectOption('blocks');
  await links.getByTestId('link-target-input').fill(delivery.key);
  await links.getByTestId('add-link-btn').click();
  await expect(links.getByText(delivery.title, { exact: true })).toBeVisible();

  await page.goto(`/browse/${delivery.key}`);
  await expect(page.getByTestId('detail-links')).toContainText('被阻塞');
  await expect(page.getByTestId('detail-links')).toContainText(prerequisite.title);
  const time = page.getByTestId('detail-time-tracking');
  await time.getByLabel('原始估算（小时）').fill('6');
  await time.getByLabel('剩余估算（小时）').fill('2.5');
  await time.getByTestId('save-estimates').click();
  await expect.poll(async () => {
    const saved = await api<Item>('GET', `/work-items/${delivery.id}`);
    return [saved.original_estimate, saved.remaining_estimate];
  }).toEqual([6, 2.5]);
  await time.getByLabel('登记工时').fill('3.5');
  await time.getByLabel('工时日期').fill(today());
  await time.getByLabel('工时说明').fill(`Q03 implemented ${suffix}`);
  await time.getByTestId('create-time-log').click();
  await expect(time.getByTestId('time-log-total')).toContainText('3.5 小时');

  await page.goto(`/projects/${project.id}?tab=timeline`);
  await expect(page.getByTestId('project-timeline')).toBeVisible();
  const row = page.getByTestId(`timeline-item-${delivery.key}`);
  await row.getByLabel(`${delivery.key} 开始日期`).fill(today());
  await row.getByLabel(`${delivery.key} 截止日期`).fill(today());
  await row.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(async () => {
    const saved = await api<Item>('GET', `/work-items/${delivery.id}`);
    return [saved.start_date, saved.due_date];
  }).toEqual([today(), today()]);
  const dependency = page.getByTestId(/^timeline-dependency-/);
  await expect(dependency).toContainText(prerequisite.title);
  await expect(dependency).toContainText(delivery.title);

  await readReport(3.5, 2);
  await page.goto(`/browse/${delivery.key}`);
  await expect(page.getByTestId('detail-time-tracking').getByTestId('time-log-total')).toContainText('3.5 小时');
  await expect(page.getByTestId('detail-links')).toContainText(prerequisite.title);
});
