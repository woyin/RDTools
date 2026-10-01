/** JR-PM03: item blockers share one direction in detail, policy, and Gantt. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function makeApi(request: import('@playwright/test').APIRequestContext, token: string) {
  return async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    return response;
  };
}

test('configures blocker enforcement and shows the same edge in item detail and Gantt', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const projectResponse = await api('POST', '/api/v1/projects', {
    name: `PM03 依赖治理 ${suffix}`,
    key: `DP${suffix.slice(-6)}`,
  });
  expect(projectResponse.ok()).toBeTruthy();
  const project = await projectResponse.json() as { id: string; owner_id: string };
  const blockerResponse = await api('POST', '/api/v1/work-items', {
    title: `前置任务 ${suffix}`, project_id: project.id, type: 'task',
  });
  const dependentResponse = await api('POST', '/api/v1/work-items', {
    title: `依赖任务 ${suffix}`, project_id: project.id, type: 'task',
  });
  const blocker = await blockerResponse.json() as { id: string; key: string };
  const dependent = await dependentResponse.json() as { id: string; key: string };

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
  }, { accessToken: token, projectId: project.id });
  await page.goto(`/projects/${project.id}`);
  await page.getByRole('button', { name: '人员负荷' }).click();
  await page.getByLabel('未完成前置事项时禁止开始或完成').check();
  await page.getByRole('button', { name: '保存项目规则' }).click();
  await expect(page.getByText('项目工作日与依赖规则已保存')).toBeVisible();
  const savedProject = await api('GET', `/api/v1/projects/${project.id}`);
  expect((await savedProject.json()).block_on_dependencies).toBe(true);

  await page.goto(`/browse/${dependent.key}`);
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await page.getByTestId('link-type-select').selectOption('blocked_by');
  await page.getByTestId('link-target-input').fill(blocker.key);
  await page.getByTestId('add-link-btn').click();
  await expect(page.getByText('被阻塞', { exact: true })).toBeVisible();
  await expect(page.getByText('前置未完成')).toBeVisible();

  const blockedTransition = await api('PATCH', `/api/v1/work-items/${dependent.id}/status`, {
    status: 'in_progress',
  });
  expect(blockedTransition.status()).toBe(422);
  expect(await blockedTransition.text()).toContain('存在未完成的前置事项');

  const taskApi = async (data: unknown) => {
    const response = await api('POST', '/api/v1/gantt/tasks', data);
    expect(response.ok()).toBeTruthy();
    return response.json() as Promise<{ id: string }>;
  };
  const blockerTask = await taskApi({
    project_id: project.id,
    title: `甘特前置 ${suffix}`,
    linked_entity_type: 'work_item',
    linked_entity_id: blocker.id,
  });
  const dependentTask = await taskApi({
    project_id: project.id,
    title: `甘特依赖 ${suffix}`,
    linked_entity_type: 'work_item',
    linked_entity_id: dependent.id,
  });
  const ganttLink = await api('POST', '/api/v1/gantt/dependencies', {
    predecessor_id: blockerTask.id,
    successor_id: dependentTask.id,
    dep_type: 'finish_to_start',
  });
  expect(ganttLink.ok(), await ganttLink.text()).toBeTruthy();
  expect((await ganttLink.json()).origin).toBe('work_item_link');
  const links = await api('GET', `/api/v1/work-items/${blocker.id}/links`);
  expect(links.ok()).toBeTruthy();
  expect((await links.json()).filter((link: { link_type: string }) => link.link_type === 'blocks')).toHaveLength(1);
});
