/** E25/E26: FinOps card (cost status, rate, effort inputs) and pilot report
 * draft enqueue on the real backend with persistence assertions. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken } from './fixtures/e21-28';

function localDate(offset = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  const tz = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - tz).toISOString().slice(0, 10);
}

test('FinOps card saves rate and effort inputs and persists them', async ({ page, request }) => {
  const api = await adminApi(request);
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  expect(project?.id).toBeTruthy();
  const suffix = uniqueSuffix();
  const note = `E2E 人工投入 ${suffix}`;
  const today = localDate();

  await useToken(page, api.token);
  await page.goto(`/ai-governance?project_id=${project.id}&tab=metrics`);
  await expect(page.getByRole('heading', { name: '成本与收益（FinOps）', exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('finops-card')).toBeVisible();
  await expect(page.getByTestId('finops-cost-status')).toBeVisible();

  // Invalid negative rate is rejected locally before any request.
  await page.getByLabel('小时费率').fill('-5');
  await page.getByRole('button', { name: '保存费率' }).click();
  await expect(page.getByText('费率必须为非负数字，或留空表示未知')).toBeVisible();

  // Valid rate is saved and persisted. Register the exact PUT response wait
  // before clicking so the read-back cannot race ahead of the browser request.
  await page.getByLabel('小时费率').fill('120');
  const ratePut = page.waitForResponse((r) => {
    const url = new URL(r.url());
    return r.request().method() === 'PUT' && url.pathname === `/api/v1/enterprise/projects/${project.id}/ai-finops/rate`;
  });
  await page.getByRole('button', { name: '保存费率' }).click();
  const ratePutResponse = await ratePut;
  expect(ratePutResponse.status()).toBe(200);
  expect(await ratePutResponse.json()).toMatchObject({ project_id: project.id, benefit_hourly_rate_usd: 120 });
  await expect(page.getByLabel('小时费率')).toHaveValue('120', { timeout: 15_000 });
  const report = expectOk(await api.get(`enterprise/projects/${project.id}/ai-finops?days=30`), 'get finops report');
  expect(report.benefit_hourly_rate_usd).toBe(120);

  // Add effort input.
  await page.getByLabel('人工投入工时').fill('2.5');
  await page.getByLabel('人工投入日期').fill(today);
  await page.getByLabel('人工投入来源').selectOption('manual');
  await page.getByLabel('人工投入备注').fill(note);
  await page.getByRole('button', { name: '添加人工投入' }).click();
  await expect(page.getByText('人工投入记录已添加')).toBeVisible({ timeout: 15_000 });

  const listed = expectOkList(await api.get(`projects/${project.id}/ai-effort-inputs?limit=100`), 'list effort inputs');
  const created = listed.find((row) => row.note === note);
  expect(created, 'effort input must be persisted').toBeTruthy();
  expect(created.hours).toBe(2.5);
  expect(created.occurred_on).toBe(today);

  // Edit the same row.
  await page.getByLabel(`编辑 ${today} 的记录`).click();
  await page.getByLabel('人工投入工时').fill('3.5');
  await page.getByRole('button', { name: '保存修改' }).click();
  await expect(page.getByText('人工投入记录已更新')).toBeVisible({ timeout: 15_000 });
  const updatedList = expectOkList(await api.get(`projects/${project.id}/ai-effort-inputs?limit=100`), 'list effort inputs after edit');
  const updated = updatedList.find((row) => row.id === created.id);
  expect(updated.hours).toBe(3.5);

  // Delete the row.
  await page.getByLabel(`删除 ${today} 的记录`).click();
  await expect(page.getByText('人工投入记录已删除')).toBeVisible({ timeout: 15_000 });
  const afterDelete = expectOkList(await api.get(`projects/${project.id}/ai-effort-inputs?limit=100`), 'list effort inputs after delete');
  expect(afterDelete.some((row) => row.id === created.id)).toBe(false);
});

test('pilot report draft is enqueued from FinOps and sprint reports exposes the pilot option', async ({ page, request }) => {
  const api = await adminApi(request);
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  expect(project?.id).toBeTruthy();

  await useToken(page, api.token);
  await page.goto(`/ai-governance?project_id=${project.id}&tab=metrics`);
  await expect(page.getByTestId('finops-card')).toBeVisible({ timeout: 20_000 });
  const enqueue = page.waitForResponse((r) => r.url().includes('/ai/project-reports/drafts') && r.request().method() === 'POST');
  await page.getByRole('button', { name: '生成试点报告草稿' }).click();
  const enqueueResponse = await enqueue;
  expect(enqueueResponse.status()).toBe(202);
  const enqueued = await enqueueResponse.json();
  expect(enqueued.task_id).toBeTruthy();
  await expect(page.getByText(/已提交试点报告草稿生成任务/)).toBeVisible({ timeout: 15_000 });

  // The task row is persisted and queryable through the real backend.
  const task = expectOk(await api.get(`ai/project-reports/drafts/tasks/${enqueued.task_id}?project_id=${project.id}`), 'get report task');
  expect(['queued', 'generating', 'succeeded']).toContain(task.status);

  // Sprint reports page shows the pilot type with a 30-day window.
  await page.goto(`/sprint-reports?project_id=${project.id}`);
  await expect(page.getByRole('heading', { name: '迭代报告', exact: true })).toBeVisible();
  const section = page.locator('section', { hasText: 'AI 项目报告草稿' });
  await expect(section).toBeVisible({ timeout: 15_000 });
  const typeSelect = section.locator('select').first();
  await typeSelect.selectOption('pilot');
  await expect(section.getByText('试点报告默认最近 30 天，窗口最长 366 天；不按迭代生成。')).toBeVisible();
  const dates = section.locator('input[type="date"]');
  await expect(dates.nth(0)).toHaveValue(localDate(-29));
  await expect(dates.nth(1)).toHaveValue(localDate());

  // Enqueue a second pilot draft from the reports page; the POST is real and persisted.
  const second = page.waitForResponse((r) => r.url().includes('/ai/project-reports/drafts') && r.request().method() === 'POST');
  await section.getByRole('button', { name: '生成草稿' }).click();
  const secondResponse = await second;
  expect(secondResponse.status()).toBe(202);
  const secondTask = await secondResponse.json();
  expect(secondTask.task_id).toBeTruthy();
  await expect(section.getByText('报告生成中，完成后自动显示草稿。')).toBeVisible();
  const secondRow = expectOk(await api.get(`ai/project-reports/drafts/tasks/${secondTask.task_id}?project_id=${project.id}`), 'get second report task');
  expect(['queued', 'generating', 'succeeded']).toContain(secondRow.status);
});
