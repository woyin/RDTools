import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

test('global quick create supports continuation and opens the created item', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const headers = { Authorization: `Bearer ${token}` };
  const projectsResponse = await request.get(`${backendBaseUrl()}/api/v1/projects`, { headers });
  const projects = await projectsResponse.json();
  const project = projects.find((candidate: { name: string }) => candidate.name === 'E2E Project');
  expect(project).toBeTruthy();

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId, projectKey }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
    localStorage.setItem('selectedProjectKey', projectKey);
  }, { accessToken: token, projectId: String(project.id), projectKey: project.key });
  await page.goto('/work-items');

  // Keep the item sidebar open so both global and subtask create buttons exist.
  await expect(page.getByTestId('add-subtask-btn')).toBeVisible();
  await page.getByRole('banner').getByRole('button', { name: '创建', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '快速创建事项' });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('标题').fill('U11 快速创建事项一');
  await dialog.getByLabel('继续创建').check();
  await dialog.getByRole('button', { name: '创建事项' }).click();
  await expect(dialog.getByLabel('标题')).toHaveValue('');
  await expect(dialog).toBeVisible();

  await dialog.getByLabel('标题').fill('U11 快速创建事项二');
  await dialog.getByLabel('继续创建').uncheck();
  await dialog.getByRole('button', { name: '创建事项' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole('status')).toContainText('已创建');
  await page.getByRole('button', { name: '打开事项' }).click();
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await expect(page.getByTestId('detail-title-input')).toHaveValue('U11 快速创建事项二');
});

test('command palette jumps to an item by key and project sequences navigate', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const headers = { Authorization: `Bearer ${token}` };
  const projects = await (await request.get(`${backendBaseUrl()}/api/v1/projects`, { headers })).json();
  const project = projects.find((candidate: { name: string }) => candidate.name === 'E2E Project');
  const createdResponse = await request.post(`${backendBaseUrl()}/api/v1/work-items`, {
    headers,
    data: { project_id: project.id, title: 'U11 命令面板编号跳转' },
  });
  expect(createdResponse.ok()).toBeTruthy();
  const created = await createdResponse.json();

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId, projectKey }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
    localStorage.setItem('selectedProjectKey', projectKey);
  }, { accessToken: token, projectId: String(project.id), projectKey: project.key });
  await page.goto('/work-items');
  await expect(page.getByRole('heading', { name: '事项池', exact: true })).toBeVisible();

  await page.keyboard.press('Control+k');
  const palette = page.getByRole('dialog', { name: '命令面板' });
  await expect(palette).toBeVisible();
  const search = page.getByRole('textbox', { name: '搜索事项或输入事项编号' });
  await search.fill(created.key);
  await expect(palette.getByRole('button', { name: new RegExp('U11 命令面板编号跳转') })).toBeVisible();
  await search.press('Enter');
  await expect(page.getByTestId('work-item-detail-page')).toBeVisible();
  await expect(page.getByTestId('detail-key')).toHaveText(created.key);
  await expect(page.getByTestId('detail-title-input')).toHaveValue(created.title);
  await expect(palette).toBeHidden();
  const projectSwitcher = page.getByRole('banner').getByLabel('切换项目');
  await expect(projectSwitcher).toBeEnabled();
  await expect(projectSwitcher).toHaveValue(String(project.id));

  // Leave the palette's input focus and observe the global shortcut listener
  // before sending the two-key sequence; DOM visibility alone is not readiness.
  await page.getByTestId('detail-key').click();
  await page.keyboard.press('?');
  const shortcutsHeading = page.getByRole('heading', { name: '键盘快捷键', exact: true });
  await expect(shortcutsHeading).toBeVisible();
  await page.keyboard.press('?');
  await expect(shortcutsHeading).toBeHidden();

  await page.keyboard.press('g');
  await page.keyboard.press('b');
  await expect(page).toHaveURL(new RegExp(`/projects/${project.key}/board$`));
});

test('the global project switcher keeps the scoped reports page open', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const headers = { Authorization: `Bearer ${token}` };
  const suffix = Date.now().toString(36).toUpperCase();
  const firstResponse = await request.post(`${backendBaseUrl()}/api/v1/projects`, {
    headers,
    data: { name: `U11 报表项目一 ${suffix}`, key: `U11A${suffix.slice(-5)}` },
  });
  const secondResponse = await request.post(`${backendBaseUrl()}/api/v1/projects`, {
    headers,
    data: { name: `U11 报表项目二 ${suffix}`, key: `U11B${suffix.slice(-5)}` },
  });
  expect(firstResponse.ok()).toBeTruthy();
  expect(secondResponse.ok()).toBeTruthy();
  const first = await firstResponse.json();
  const second = await secondResponse.json();

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId, projectKey }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
    localStorage.setItem('selectedProjectKey', projectKey);
  }, { accessToken: token, projectId: String(first.id), projectKey: first.key });
  await page.goto(`/sprint-reports?project_id=${first.id}`);
  await expect(page.getByLabel('项目', { exact: true })).toHaveValue(String(first.id));

  await page.getByLabel('切换项目').selectOption(String(second.id));

  await expect(page).toHaveURL(new RegExp(`/sprint-reports\\?project_id=${second.id}`));
  await expect(page.getByLabel('项目', { exact: true })).toHaveValue(String(second.id));
});
