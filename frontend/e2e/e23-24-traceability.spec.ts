/** E23/E24: bidirectional traceability matrix, coding evidence and agent run
 * trace on the real backend. Matrix nodes are created through public APIs and
 * then verified in the browser and via the matrix endpoint. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken, type Api, type Json } from './fixtures/e21-28';

async function seedTrace(api: Api) {
  const suffix = uniqueSuffix();
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  const reqTitle = `E2E 追溯需求 ${suffix}`;
  const req = expectOk(await api.post('work-items', {
    title: reqTitle,
    project_id: project.id,
    owner_id: project.owner_id,
    type: 'requirement',
    status: 'needs_triage',
    priority: 'medium',
    requirement_kind: 'functional',
    acceptance_criteria: '验收条件一\n验收条件二',
  }), 'create requirement');
  expectOk(await api.post('test-cases/', {
    project_id: project.id,
    work_item_id: req.id,
    title: `E2E 用例 ${suffix}`,
    priority: 'medium',
    type: 'functional',
  }), 'create test case');
  const bugTitle = `E2E 缺陷 ${suffix}`;
  const bug = expectOk(await api.post('work-items', {
    title: bugTitle,
    project_id: project.id,
    owner_id: project.owner_id,
    type: 'bug',
    status: 'needs_triage',
    priority: 'high',
  }), 'create bug');
  expectOk(await api.post(`work-items/${bug.id}/links`, { target_id: req.id, link_type: 'relates_to' }), 'link bug to requirement');
  const run = expectOk(await api.post('ai/agents/run', { goal: `E2E 追踪运行 ${suffix}`, project_id: project.id }), 'create durable agent run');
  expect(run?.id).toBeTruthy();
  return { project, reqTitle, bugTitle, req, bug, run };
}

test('traceability matrix shows four node kinds and bidirectional links', async ({ page, request }) => {
  const api = await adminApi(request);
  const features = expectOk(await api.get('features/'), 'features');
  const seeded = await seedTrace(api);

  // Real matrix endpoint reflects the created nodes before any UI interaction.
  const matrix = expectOk(await api.get(`traceability/projects/${seeded.project.id}/matrix`), 'matrix');
  expect((matrix.acceptance_criteria || []).length).toBeGreaterThanOrEqual(2);
  expect((matrix.test_cases || []).length).toBeGreaterThanOrEqual(1);
  expect((matrix.defects || []).some((d: Json) => d.id === seeded.bug.id)).toBeTruthy();
  expect((matrix.links || []).length).toBeGreaterThan(0);

  await useToken(page, api.token);
  await page.goto('/traceability');
  if (!features.traceability) {
    await expect(page.getByText('模块未启用')).toBeVisible();
    return;
  }

  await expect(page.getByRole('heading', { name: '追踪矩阵', exact: true })).toBeVisible();
  await page.getByLabel('选择项目').selectOption(seeded.project.id);
  await expect(page.getByRole('button', { name: seeded.reqTitle, exact: true })).toBeVisible({ timeout: 15_000 });

  await expect(page.getByRole('region', { name: '验收标准' })).toContainText('验收条件一');
  await expect(page.getByRole('region', { name: '测试用例' })).toContainText('E2E 用例');
  await expect(page.getByRole('region', { name: '缺陷' })).toContainText(seeded.bugTitle);

  // Select the requirement: detail shows outgoing criterion links that jump.
  await page.getByRole('button', { name: seeded.reqTitle, exact: true }).click();
  await expect(page.getByRole('heading', { name: '节点详情与双向链接' })).toBeVisible();
  await expect(page.getByText(/出向链接（\d+）/)).toBeVisible();
  const jump = page.getByRole('button', { name: /跳转：验收条件一/ });
  await expect(jump).toBeVisible();
  await jump.click();
  await expect(page.getByText('所属需求：').first()).toBeVisible();
  await expect(page.getByText(/入向链接（1）/)).toBeVisible();

  // Defect drill-down shows the relates_to link source.
  await page.getByRole('button', { name: new RegExp(seeded.bugTitle) }).click();
  await expect(page.getByText(/链接类型：relates_to/)).toBeVisible();

  // Coding evidence is fetched from the real endpoint for the selected requirement.
  const evidence = page.waitForResponse((r) => r.url().includes(`/ai-governance/work-items/${seeded.req.id}/coding-evidence`));
  await page.getByRole('button', { name: seeded.reqTitle, exact: true }).click();
  expect((await evidence).ok()).toBeTruthy();
  await expect(page.getByRole('heading', { name: '事项编码证据与 PR 回链' })).toBeVisible();
  await expect(page.getByText(`事项：${seeded.req.id}`)).toBeVisible();

  // Agent run trace panel loads the durable run and its trace.
  await expect(page.getByRole('heading', { name: '编码执行、审批与 PR 状态' })).toBeVisible();
  const runButton = page.locator('button', { hasText: seeded.run.id });
  await expect(runButton).toBeVisible({ timeout: 15_000 });
  const traceResponse = page.waitForResponse((r) => r.url().includes(`/agent-runs/${seeded.run.id}/trace`));
  await runButton.click();
  expect((await traceResponse).ok()).toBeTruthy();
  await expect(page.getByText('运行与执行隔离')).toBeVisible();
  await expect(page.getByText(/用量\/成本：/)).toBeVisible();
});
