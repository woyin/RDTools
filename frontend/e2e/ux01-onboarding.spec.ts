/** UX01 acceptance: the workspace onboarding guide derives its three steps
 * from real data and its skip/reopen visibility persists per user. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl } from './fixtures/auth';
import { adminApi, expectOk, useToken } from './fixtures/e21-28';
import { createBlankProject, newDeveloper, parseOnboarding } from './fixtures/ux';

test('UX01 引导可跳过、刷新持久并可重新打开', async ({ page, request }) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));

  const anonGet = await request.get(`${backendBaseUrl()}/api/v1/workspace/onboarding`);
  expect(anonGet.status()).toBe(401);
  const anonPut = await request.put(`${backendBaseUrl()}/api/v1/workspace/onboarding`, { data: { visible: false } });
  expect(anonPut.status()).toBe(401);

  const me = await newDeveloper(request, 'ux01');
  const fresh = parseOnboarding(expectOk(await me.api.get('workspace/onboarding'), 'fresh onboarding'));
  expect(fresh.visible).toBe(true);
  expect(fresh.steps).toEqual({ project: false, members: false, work_items: false });

  await useToken(page, me.api.token);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '工作台', exact: true })).toBeVisible({ timeout: 15_000 });
  const card = page.getByTestId('workspace-onboarding');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.getByRole('heading', { name: '快速上手' })).toBeVisible();
  for (const key of ['project', 'members', 'work_items']) {
    await expect(page.getByTestId(`onboarding-step-${key}`)).toBeVisible();
    await expect(page.getByTestId(`onboarding-step-done-${key}`)).toHaveCount(0);
  }

  await page.getByTestId('onboarding-skip').click();
  await expect(card).toBeHidden();
  await expect(page.getByTestId('onboarding-reopen')).toBeVisible();
  const skipped = parseOnboarding(expectOk(await me.api.get('workspace/onboarding'), 'onboarding after skip'));
  expect(skipped.visible).toBe(false);

  await page.reload();
  await expect(page.getByRole('heading', { name: '工作台', exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(card).toBeHidden();
  await expect(page.getByTestId('onboarding-reopen')).toBeVisible();

  await page.getByTestId('onboarding-reopen').click();
  await expect(card).toBeVisible();
  const reopened = parseOnboarding(expectOk(await me.api.get('workspace/onboarding'), 'onboarding after reopen'));
  expect(reopened.visible).toBe(true);
  for (const key of ['project', 'members', 'work_items']) {
    await expect(page.getByTestId(`onboarding-step-${key}`)).toBeVisible();
  }

  const other = await newDeveloper(request, 'ux01b');
  const otherState = parseOnboarding(expectOk(await other.api.get('workspace/onboarding'), 'other user onboarding'));
  expect(otherState.visible).toBe(true);
  expect(otherState.steps).toEqual({ project: false, members: false, work_items: false });
  expect(pageErrors).toEqual([]);
});

test('UX01 引导步骤随真实项目、成员与事项勾选', async ({ page, request }) => {
  const admin = await adminApi(request);
  const owner = await newDeveloper(request, 'ux01s');
  const teammate = await newDeveloper(request, 'ux01m');
  const project = await createBlankProject(owner.api, 'ux01');

  await useToken(page, owner.api.token);
  await page.goto('/');
  const card = page.getByTestId('workspace-onboarding');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('onboarding-step-done-project')).toBeVisible();
  await expect(page.getByTestId('onboarding-step-done-members')).toHaveCount(0);
  await expect(page.getByTestId('onboarding-step-done-work_items')).toHaveCount(0);

  let state = parseOnboarding(expectOk(await owner.api.get('workspace/onboarding'), 'after project'));
  expect(state.steps).toEqual({ project: true, members: false, work_items: false });

  expectOk(await admin.post(`teams/projects/${project.id}/members`, { user_id: teammate.id, role: 'member' }), 'add project member');
  state = parseOnboarding(expectOk(await owner.api.get('workspace/onboarding'), 'after member'));
  expect(state.steps).toEqual({ project: true, members: true, work_items: false });

  await page.reload();
  await expect(page.getByTestId('onboarding-step-done-members')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('onboarding-step-done-work_items')).toHaveCount(0);

  expectOk(await owner.api.post('work-items', { title: `UX01 首个事项 ${project.key}`, type: 'requirement', project_id: project.id }), 'create work item');
  state = parseOnboarding(expectOk(await owner.api.get('workspace/onboarding'), 'after work item'));
  expect(state.steps).toEqual({ project: true, members: true, work_items: true });

  await page.reload();
  if (state.visible) {
    await expect(page.getByTestId('onboarding-step-done-work_items')).toBeVisible({ timeout: 15_000 });
  } else {
    await expect(page.getByTestId('onboarding-reopen')).toBeVisible({ timeout: 15_000 });
  }
});
