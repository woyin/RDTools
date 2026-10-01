/** JR-PM04: timeline edits the same WorkItem rows as the detail and board. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function requestApi(
  request: import('@playwright/test').APIRequestContext,
  token: string,
  method: string,
  path: string,
  data?: unknown,
) {
  return request.fetch(`${backendBaseUrl()}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}` },
    data,
  });
}

test('shows work items, milestones and blockers, and saves timeline dates through CAS', async ({ page, request }) => {
  test.setTimeout(60_000);
  const token = await loginViaApi(request);
  const suffix = Date.now().toString(36).toUpperCase();
  const projectResponse = await requestApi(request, token, 'POST', '/api/v1/projects', {
    name: `PM04 时间线 ${suffix}`, key: `TL${suffix.slice(-6)}`,
  });
  expect(projectResponse.ok()).toBeTruthy();
  const project = await projectResponse.json() as { id: string };
  const milestoneResponse = await requestApi(
    request, token, 'POST', `/api/v1/projects/${project.id}/milestones`,
    { name: `发布 ${suffix}`, due_date: '2026-11-01T00:00:00' },
  );
  expect(milestoneResponse.ok()).toBeTruthy();
  const milestone = await milestoneResponse.json() as { id: string; name: string };
  const blockerResponse = await requestApi(request, token, 'POST', '/api/v1/work-items', {
    title: `前置 ${suffix}`, type: 'task', project_id: project.id,
    start_date: '2026-10-05', due_date: '2026-10-07',
  });
  const dependentResponse = await requestApi(request, token, 'POST', '/api/v1/work-items', {
    title: `功能 ${suffix}`, type: 'task', project_id: project.id,
    start_date: '2026-10-08', due_date: '2026-10-12', milestone_id: milestone.id,
  });
  expect(blockerResponse.ok()).toBeTruthy();
  expect(dependentResponse.ok()).toBeTruthy();
  const blocker = await blockerResponse.json() as { id: string; key: string };
  const dependent = await dependentResponse.json() as { id: string; key: string };
  const dependency = await requestApi(request, token, 'POST', `/api/v1/work-items/${blocker.id}/links`, {
    link_type: 'blocks', target_id: dependent.id,
  });
  expect(dependency.ok()).toBeTruthy();

  await page.goto('/');
  await page.evaluate((accessToken) => localStorage.setItem('token', accessToken), token);
  await page.goto(`/projects/${project.id}`);
  await page.getByRole('button', { name: '时间线' }).click();
  await expect(page.getByTestId('project-timeline')).toBeVisible();
  await expect(page.getByTestId(`timeline-item-${dependent.key}`)).toContainText(milestone.name);
  const dependencyRow = page.getByTestId(/^timeline-dependency-/);
  await expect(dependencyRow).toContainText(`前置 ${suffix}`);
  await expect(dependencyRow).toContainText(`功能 ${suffix}`);

  const row = page.getByTestId(`timeline-item-${dependent.key}`);
  await row.getByLabel(`${dependent.key} 开始日期`).fill('2026-10-09');
  await row.getByLabel(`${dependent.key} 截止日期`).fill('2026-10-14');
  await row.getByRole('button', { name: '保存' }).click();
  await expect(page.getByText(`${dependent.key} 的计划已保存`)).toBeVisible();
  await expect.poll(async () => {
    const result = await requestApi(request, token, 'GET', `/api/v1/work-items/${dependent.id}`);
    const item = await result.json() as { start_date: string; due_date: string; milestone_id: string };
    return [item.start_date, item.due_date, item.milestone_id];
  }).toEqual(['2026-10-09', '2026-10-14', milestone.id]);
});
