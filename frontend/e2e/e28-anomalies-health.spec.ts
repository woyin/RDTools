/** E28: anomaly centre (list, thresholds, acknowledge/dismiss) and system
 * health with agent run tracing on the real backend. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, seedMetricAnomaly, uniqueSuffix, useToken } from './fixtures/e21-28';

test('anomaly centre persists thresholds and acknowledges/dismisses a persisted anomaly', async ({ page, request }, testInfo) => {
  const api = await adminApi(request);
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  expect(project?.id).toBeTruthy();
  const suffix = uniqueSuffix();
  const seeded = seedMetricAnomaly(project.id, `e2e-${suffix}`);

  await useToken(page, api.token);
  await page.goto('/anomalies');
  await expect(page.getByRole('heading', { name: '异常中心', exact: true })).toBeVisible();
  await page.getByLabel('选择项目').selectOption(project.id);
  await expect(page.getByTestId('anomaly-list')).toBeVisible({ timeout: 15_000 });

  // Threshold save persists and survives a reload.
  const sigma = page.getByLabel('周期时间突增 标准差倍数（sigma）');
  await expect(sigma).toBeVisible({ timeout: 15_000 });
  await sigma.fill('4.5');
  await page.getByRole('button', { name: '保存阈值' }).click();
  await expect(page.getByText('异常阈值已保存')).toBeVisible({ timeout: 15_000 });
  const thresholds = expectOk(await api.get(`metrics/projects/${project.id}/anomaly-thresholds`), 'get thresholds');
  expect(thresholds.thresholds?.cycle_time_spike?.sigma).toBe(4.5);
  await page.reload();
  await expect(page.getByLabel('周期时间突增 标准差倍数（sigma）')).toHaveValue('4.5', { timeout: 15_000 });

  if (!seeded) {
    testInfo.annotations.push({ type: 'gap', description: 'metric_anomalies fixture row could not be seeded (no psql/docker); ack/dismiss not exercised' });
    return;
  }

  const card = page.getByTestId('anomaly-card').first();
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card).toContainText('周期时间突增');
  await expect(card).toContainText('严重度：高');

  await card.getByRole('button', { name: '确认', exact: true }).click();
  await expect(page.getByText('异常已确认')).toBeVisible({ timeout: 15_000 });
  const list = expectOkList(await api.get(`metrics/projects/${project.id}/anomalies?days=30&include_dismissed=true`), 'list anomalies');
  const acked = list.find((row) => row.dedupe_key === `e2e-${suffix}`);
  expect(acked?.acknowledged_at).toBeTruthy();

  await page.reload();
  await expect(page.getByTestId('anomaly-card').first()).toContainText('已确认于', { timeout: 15_000 });
  const cardAfter = page.getByTestId('anomaly-card').first();
  await cardAfter.getByRole('button', { name: '忽略', exact: true }).click();
  await expect(page.getByText('异常已忽略')).toBeVisible({ timeout: 15_000 });
  const afterDismiss = expectOkList(await api.get(`metrics/projects/${project.id}/anomalies?days=30&include_dismissed=true`), 'list anomalies after dismiss');
  const dismissed = afterDismiss.find((row) => row.dedupe_key === `e2e-${suffix}`);
  expect(dismissed?.dismissed_at).toBeTruthy();
});

test('system health renders component cards and loads a real agent run trace', async ({ page, request }) => {
  const api = await adminApi(request);
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  const run = expectOk(await api.post('ai/agents/run', { goal: `E2E 健康检查运行 ${uniqueSuffix()}`, project_id: project.id }), 'create durable agent run');

  await useToken(page, api.token);
  await page.goto('/system-health');
  await expect(page.getByRole('heading', { name: '系统健康', exact: true })).toBeVisible();
  await expect(page.getByTestId('health-component-数据库')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('health-component-Redis')).toBeVisible();
  await expect(page.getByTestId('health-component-队列')).toBeVisible();
  await expect(page.getByTestId('health-queue')).toBeVisible();
  await expect(page.getByTestId('health-scheduler')).toBeVisible();
  await expect(page.getByTestId('health-failed-jobs')).toBeVisible();

  const health = expectOk(await api.get('admin/system-health'), 'system health api');
  expect(health.components?.database?.ok).toBe(true);
  expect(health.queue).toBeTruthy();

  await expect(page.getByTestId('agent-run-trace-panel')).toBeVisible();
  const viewButton = page.getByRole('button', { name: `查看运行 ${run.id} 追踪` });
  await expect(viewButton).toBeVisible({ timeout: 15_000 });
  const traceResponse = page.waitForResponse((r) => r.url().includes(`/agent-runs/${run.id}/trace`));
  const eventsResponse = page.waitForResponse((r) => r.url().includes(`/agent-runs/${run.id}/events`));
  await viewButton.click();
  expect((await traceResponse).ok()).toBeTruthy();
  expect((await eventsResponse).ok()).toBeTruthy();
  await expect(page.getByTestId('trace-detail')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('trace-summary-card').first()).toBeVisible();
});
