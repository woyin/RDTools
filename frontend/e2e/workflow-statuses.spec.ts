/** JR-W02: custom statuses are configured through the workflow UI, exposed
 * when unmapped, and used by a real status transition on the project board. */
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

async function dragCard(page: import('@playwright/test').Page, fromKey: string, toTestId: string) {
  const from = page.getByTestId(`board-card-${fromKey}`);
  const to = page.getByTestId(toTestId);
  const fromBox = await from.boundingBox();
  const toBox = await to.boundingBox();
  if (!fromBox || !toBox) throw new Error('missing board card/column bounds');
  await page.mouse.move(fromBox.x + fromBox.width / 2, fromBox.y + 14);
  await page.mouse.down();
  await page.mouse.move(fromBox.x + fromBox.width / 2 + 8, fromBox.y + 18, { steps: 3 });
  await page.mouse.move(toBox.x + toBox.width / 2, toBox.y + 35, { steps: 12 });
  await page.waitForTimeout(120);
  await page.mouse.up();
}

async function chooseProject(page: import('@playwright/test').Page, projectId: string) {
  await expect(page.getByLabel('选择项目').locator(`option[value="${projectId}"]`)).toHaveCount(1);
  await page.getByLabel('选择项目').selectOption(projectId);
}

test('custom status stays visible until mapped, then supports board flow', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 自定义工作流 ${suffix}`,
    key: `WF${suffix.slice(-6)}`,
  }) as { id: string; key: string };

  await page.goto('/');
  await page.evaluate((value) => localStorage.setItem('token', value), token);
  await page.goto('/workflows');
  await chooseProject(page, project.id);
  await expect(page.getByRole('heading', { name: '工作项状态' })).toBeVisible();

  await page.getByPlaceholder('状态 key，例如 awaiting_qa').fill('awaiting_qa');
  await page.getByPlaceholder('显示名称').fill('等待 QA');
  await page.getByLabel('状态分类').selectOption('in_progress');
  await page.getByRole('button', { name: '创建状态' }).click();
  await expect(page.getByText('等待 QA').first()).toBeVisible();

  await page.getByPlaceholder('规则名称').fill('开始 QA');
  await page.getByLabel('起始状态').selectOption('needs_triage');
  await page.getByLabel('目标状态').selectOption('awaiting_qa');
  await page.getByRole('button', { name: '创建规则' }).click();
  await expect(page.getByRole('heading', { name: '开始 QA' })).toBeVisible();

  const unmappedItem = await api('POST', '/api/v1/work-items', {
    title: `未映射事项 ${suffix}`,
    project_id: project.id,
    type: 'task',
    status: 'awaiting_qa',
  }) as { id: string; key: string };
  const flowItem = await api('POST', '/api/v1/work-items', {
    title: `待流转事项 ${suffix}`,
    project_id: project.id,
    type: 'task',
  }) as { id: string; key: string };

  await page.goto(`/projects/${project.key}/board`);
  await expect(page.getByTestId('board-mode-backlog')).toBeVisible();
  await expect(page.getByTestId('unmapped-status-awaiting_qa')).toContainText(unmappedItem.key);

  await page.goto('/workflows');
  await chooseProject(page, project.id);
  // The page now shows this project's rules; a previously selected project's board must be gone.
  await expect(page.getByRole('heading', { name: '开始 QA' })).toBeVisible();
  const validationColumn = page.getByTestId(/^workflow-board-column-/).filter({
    has: page.getByRole('heading', { name: '待验证' }),
  });
  const mappingSave = page.waitForResponse((response) => (
    response.url().includes('/api/v1/kanban/boards/')
    && response.url().includes('/columns/')
    && response.request().method() === 'PUT'
  ));
  await validationColumn.getByLabel('映射 等待 QA 到 待验证').check();
  const mappingResponse = await mappingSave;
  expect(mappingResponse.status(), await mappingResponse.text()).toBe(200);

  await page.goto(`/projects/${project.key}/board`);
  await expect(page.getByTestId('board-column-in_review').getByTestId(`board-card-${unmappedItem.key}`)).toBeVisible();
  await dragCard(page, flowItem.key, 'board-column-in_review');
  await expect(page.getByTestId('board-toast')).toContainText('已移动到「待验证」');
  await expect.poll(async () => {
    const item = await api('GET', `/api/v1/work-items/${flowItem.id}`) as { status: string };
    return item.status;
  }).toBe('awaiting_qa');
});
