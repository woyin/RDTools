/** JR-R01: failed and empty core-page requests never surface demo records. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function createProject(request: import('@playwright/test').APIRequestContext, token: string) {
  const suffix = Date.now().toString(36).toUpperCase();
  const response = await request.post(`${backendBaseUrl()}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: `R01 空态验证 ${suffix}`, key: `R01${suffix.slice(-6)}` },
  });
  if (!response.ok()) throw new Error(`project creation failed: ${response.status()} ${await response.text()}`);
  return response.json() as Promise<{ id: string; key: string; name: string }>;
}

async function startSession(page: import('@playwright/test').Page, token: string, projectId: string) {
  await page.goto('/');
  await page.evaluate(({ accessToken, id }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', id);
  }, { accessToken: token, id: projectId });
}

test('AI 503 leaves the submitted text editable and shows the real error', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const project = await createProject(request, token);
  await startSession(page, token, project.id);

  let submittedRequest: { project_id?: string; messages?: Array<{ content: string }> } = {};
  await page.route('**/api/v1/ai/chat', async (route) => {
    submittedRequest = route.request().postDataJSON();
    await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'AI 服务维护中' }) });
  });
  await page.goto('/ai');
  await page.getByRole('button', { name: '上下文设置' }).click();
  await page.getByLabel('项目', { exact: true }).selectOption(project.id);
  await page.getByPlaceholder('输入需求、测试场景或流程问题...').fill('需要在失败后保留的请求');
  await page.getByPlaceholder('输入需求、测试场景或流程问题...').press('Enter');

  await expect(page.getByRole('alert')).toContainText('AI 服务维护中');
  await expect(page.getByPlaceholder('输入需求、测试场景或流程问题...')).toHaveValue('需要在失败后保留的请求');
  expect(submittedRequest.project_id).toBe(project.id);
  expect(submittedRequest.messages?.at(-1)?.content).toBe('需要在失败后保留的请求');
  await expect(page.getByText('用户注册功能')).toHaveCount(0);
  await expect(page.getByText(/当前需求: 用户注册功能|预估总工时/)).toHaveCount(0);
});

test('project 403 displays an error instead of project demo data', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const project = await createProject(request, token);
  await startSession(page, token, project.id);
  await page.route(`**/api/v1/projects/${project.id}`, (route) => route.fulfill({
    status: 403,
    contentType: 'application/json',
    body: JSON.stringify({ detail: '项目访问已撤销' }),
  }));

  await page.goto(`/projects/${project.id}`);

  await expect(page.getByRole('alert')).toContainText('项目访问已撤销');
  await expect(page.getByText('智能客服系统')).toHaveCount(0);
  await expect(page.getByText('用户登录功能优化')).toHaveCount(0);
});

test('sprint 503 and failed save do not show or add an example sprint', async ({ page, request }) => {
  const token = await loginViaApi(request);
  const project = await createProject(request, token);
  await startSession(page, token, project.id);
  await page.route('**/api/v1/sprints**', async (route) => {
    if (route.request().method() === 'POST') {
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: '迭代保存暂不可用' }) });
      return;
    }
    if (route.request().method() === 'GET' && new URL(route.request().url()).searchParams.get('project_id') === project.id) {
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: '迭代查询暂不可用' }) });
      return;
    }
    await route.continue();
  });

  await page.goto('/sprints');
  await expect(page.getByRole('alert')).toContainText('迭代查询暂不可用');
  await expect(page.getByText('Sprint 1 - 基础功能')).toHaveCount(0);
  await page.getByRole('button', { name: '新建迭代' }).click();
  await page.getByLabel('迭代名称 *').fill('提交失败的迭代');
  await page.getByRole('main').getByRole('button', { name: '创建', exact: true }).click();

  await expect(page.getByText('创建失败：迭代保存暂不可用')).toBeVisible();
  await expect(page.getByLabel('迭代名称 *')).toHaveValue('提交失败的迭代');
  await expect(page.getByRole('heading', { name: '新建迭代' })).toBeVisible();
  await expect(page.getByText('提交失败的迭代', { exact: true })).toHaveCount(0);
});
