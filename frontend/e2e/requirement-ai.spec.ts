/** Requirement AI: browser review + isolated backend writes; fixed E2E provider. */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';
async function api<T>(request: APIRequestContext, token: string, method: string, path: string, data?: unknown): Promise<T> {
  const response = await request.fetch(`${backendBaseUrl()}/api/v1${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy();
  return await response.json() as T;
}
async function session(page: Page, request: APIRequestContext) {
  const token = await loginViaApi(request);
  const projects = await api<Array<{ id: string; key: string; name: string }>>(request, token, 'GET', '/projects');
  const project = projects.find((entry) => entry.name === 'E2E Project')!;
  expect(project).toBeTruthy();
  await page.goto('/');
  await page.evaluate(({ token, project }) => {
    localStorage.setItem('token', token);
    localStorage.setItem('selectedProjectId', project.id);
    localStorage.setItem('selectedProjectKey', project.key);
  }, { token, project });
  await page.goto('/work-items');
  return { token, project };
}
type Item = { id: string; title: string; description: string; acceptance_criteria: string | null; clarification_questions: string[] | null };
async function source(page: Page, request: APIRequestContext, token: string, projectId: string) {
  const item = await api<Item>(request, token, 'POST', '/work-items', { project_id: projectId, type: 'epic', title: `RW06 ${crypto.randomUUID()}`, description: '用户可以切换主题；实现主路径后验证边界。', acceptance_criteria: '原始验收标准' });
  await page.goto(`/work-items?focus=${item.id}`);
  // E19: heavy panels stay unmounted until their section is opened.
  await page.getByTestId('detail-section-toggle-ai').click();
  await expect(page.getByTestId('detail-section-toggle-ai')).toHaveAttribute('aria-expanded', 'true');
  const panel = page.getByTestId('detail-ai-placeholder');
  await expect(panel.getByRole('button', { name: '完善需求', exact: true })).toBeVisible();
  return { item, panel };
}
test('batch draft creation preserves failed input and writes two reviewed items only after confirmation', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  await page.getByRole('banner').getByRole('button', { name: '创建', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '快速创建事项' });
  await dialog.getByRole('button', { name: 'AI 填写', exact: true }).click();
  const text = `两项需求 ${crypto.randomUUID()}`;
  await dialog.getByLabel('AI 需求文本').fill(text);
  let fail = true;
  await page.route('**/api/v1/work-items/intake/drafts/batch', async (route) => {
    if (fail) { fail = false; await route.fulfill({ status: 503, json: { detail: 'temporary generation outage' } }); return; }
    // The fixed provider emits one item. Combine two genuinely persisted
    // generations to exercise multi-draft review against the real atomic writer.
    const first = await route.fetch();
    const second = await route.fetch();
    expect(first.ok()).toBeTruthy(); expect(second.ok()).toBeTruthy();
    await route.fulfill({ response: first, json: [...await first.json(), ...await second.json()] });
  });
  await dialog.getByRole('button', { name: '生成可审阅草稿' }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await expect(dialog.getByLabel('AI 需求文本')).toHaveValue(text);
  await dialog.getByRole('button', { name: '生成可审阅草稿' }).click();
  const titles = [`RW06 first ${crypto.randomUUID()}`, `RW06 second ${crypto.randomUUID()}`];
  await dialog.getByLabel('草稿 1 标题', { exact: true }).fill(titles[0]);
  await dialog.getByLabel('草稿 2 标题', { exact: true }).fill(titles[1]);
  const list = () => api<Item[]>(request, token, 'GET', `/work-items?project_id=${project.id}`);
  expect((await list()).filter((item) => titles.includes(item.title))).toHaveLength(0);
  const adopted = page.waitForResponse((response) => response.url().endsWith('/intake/drafts/batch/adopt') && response.request().method() === 'POST');
  await dialog.getByRole('button', { name: '确认创建 2 条事项' }).click();
  expect((await adopted).ok()).toBeTruthy();
  await expect(dialog).toHaveCount(0);
  expect((await list()).filter((item) => titles.includes(item.title))).toHaveLength(2);
  for (const title of titles) {
    const item = (await list()).find((entry) => entry.title === title)!;
    await page.goto(`/work-items?focus=${item.id}`);
    await expect(page.getByTestId('detail-title-input')).toHaveValue(title);
  }
});
test('refinement adopts only selected fields and preserves edited suggestions after save failure', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item, panel } = await source(page, request, token, project.id);
  await panel.getByRole('button', { name: '完善需求', exact: true }).click();
  await expect(panel.getByLabel('验收标准建议内容')).toBeVisible();
  const read = () => api<Item>(request, token, 'GET', `/work-items/${item.id}`);
  expect((await read()).acceptance_criteria).toBe(item.acceptance_criteria);
  await panel.getByLabel('采纳澄清问题', { exact: true }).uncheck();
  const reviewed = '用户切换主题后页面展示所选主题。';
  await panel.getByLabel('验收标准建议内容').fill(reviewed);
  let fail = true;
  await page.route('**/api/v1/work-items/ai-drafts/*/refinement', async (route) => {
    if (fail && route.request().method() === 'PUT') { fail = false; await route.fulfill({ status: 503, json: { detail: 'temporary review outage' } }); }
    else await route.continue();
  });
  await panel.getByRole('button', { name: '采纳所选字段' }).click();
  await expect(panel.getByRole('alert')).toBeVisible();
  await expect(panel.getByLabel('验收标准建议内容')).toHaveValue(reviewed);
  expect((await read()).acceptance_criteria).toBe(item.acceptance_criteria);
  await panel.getByRole('button', { name: '采纳所选字段' }).click();
  await expect.poll(async () => (await read()).acceptance_criteria).toBe(reviewed);
  const updated = await read();
  expect(updated.title).toBe(item.title); expect(updated.description).toBe(item.description);
  expect(updated.clarification_questions).toEqual(item.clarification_questions);
});
test('decomposition enforces dependency selection atomically and repeated adoption creates no duplicates', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item, panel } = await source(page, request, token, project.id);
  const children = () => api<Item[]>(request, token, 'GET', `/work-items/${item.id}/children`);
  await panel.getByRole('button', { name: '生成草稿', exact: true }).click();
  await expect(panel.getByLabel('子项 2 标题')).toHaveValue('验证边界情况');
  await expect(panel.getByText('依赖草稿：item-1')).toBeVisible();
  expect(await children()).toHaveLength(0);
  await panel.getByLabel('选择子项 1', { exact: true }).uncheck();
  await panel.getByRole('button', { name: '创建所选子项' }).click();
  await expect(panel.getByRole('alert')).toContainText('缺少其依赖子项');
  expect(await children()).toHaveLength(0);
  await expect(panel.getByLabel('子项 2 标题')).toHaveValue('验证边界情况');
  await panel.getByLabel('选择子项 1', { exact: true }).check();
  const sentPromise = page.waitForRequest((candidate) => candidate.url().endsWith('/decomposition/decision') && candidate.method() === 'POST');
  const responsePromise = page.waitForResponse((candidate) => candidate.url().endsWith('/decomposition/decision') && candidate.request().method() === 'POST');
  await panel.getByRole('button', { name: '创建所选子项' }).click();
  const [sent, response] = await Promise.all([sentPromise, responsePromise]);
  expect(response.ok()).toBeTruthy();
  const created = await children(); expect(created).toHaveLength(2);
  const first = created.find((child) => child.title === '实现主要路径')!;
  const second = created.find((child) => child.title === '验证边界情况')!;
  const links = await api<Array<{ link_type: string; source_id: string; target_id: string }>>(request, token, 'GET', `/work-items/${first.id}/links`);
  expect(links.some((link) => link.link_type === 'blocks' && link.source_id === first.id && link.target_id === second.id)).toBe(true);
  const replay = await request.post(sent.url(), { headers: { Authorization: `Bearer ${token}` }, data: sent.postDataJSON() });
  expect(replay.ok()).toBeTruthy(); expect((await replay.json()).result.replayed).toBe(true);
  expect((await children()).map((child) => child.id).sort()).toEqual(created.map((child) => child.id).sort());
  await page.reload();
  await expect(page.getByText('实现主要路径', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('验证边界情况', { exact: true }).first()).toBeVisible();
});

test('duplicate suggestion links a real item and remains visible in formal relationships after refresh', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const target = await api<Item & { key: string }>(request, token, 'POST', '/work-items', { project_id: project.id, title: `RW06 duplicate ${crypto.randomUUID()}`, type: 'task' });
  await page.route('**/api/v1/ai/detect-duplicates', async (route) => {
    await route.fulfill({ json: { status: 'success', data: { duplicates: [{ id: target.id, key: target.key, title: target.title, reason: '固定候选用于验证显式关联流程' }], total_checked: 1 } } });
  });
  const { item } = await source(page, request, token, project.id);
  const readLinks = () => api<Array<{ link_type: string; target_id: string }>>(request, token, 'GET', `/work-items/${item.id}/links`);
  await expect(page.getByRole('button', { name: '关联为重复', exact: true })).toBeVisible();
  expect(await readLinks()).toHaveLength(0);
  await page.getByRole('button', { name: '关联为重复', exact: true }).click();
  const relationships = page.getByTestId('detail-links');
  await expect(relationships.getByText(target.title, { exact: true })).toBeVisible();
  expect((await readLinks()).some((link) => link.link_type === 'duplicates' && link.target_id === target.id)).toBe(true);
  await page.reload();
  await expect(relationships.getByText(target.title, { exact: true })).toBeVisible();
  await expect(relationships.getByRole('link', { name: target.key, exact: true })).toBeVisible();
});

test('v2 source review leaves assumptions unselected and invalidates support after editing', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item, panel } = await source(page, request, token, project.id);
  await panel.getByRole('button', { name: '完善需求', exact: true }).click();
  await expect(panel.getByText('模型提供的来源引用，请核对含义与适用条件。')).toBeVisible();
  await expect(panel.getByLabel('采纳范围与约束', { exact: true })).not.toBeChecked();
  await expect(panel.getByLabel('采纳澄清问题', { exact: true })).not.toBeChecked();
  await panel.getByLabel('验收标准建议内容').fill('人工确认：只在当前访问切换主题。');
  await expect(panel.getByText('已人工编辑，原引用不再证明当前内容。')).toBeVisible();
  const responsePromise = page.waitForResponse((response) => response.url().endsWith('/refinement/decision') && response.request().method() === 'POST');
  await panel.getByRole('button', { name: '采纳所选字段' }).click();
  expect((await responsePromise).ok()).toBeTruthy();
  const updated = await api<Item & { execution_constraints: string | null }>(request, token, 'GET', `/work-items/${item.id}`);
  expect(updated.execution_constraints).toBeNull();
  expect(updated.acceptance_criteria).toBe('人工确认：只在当前访问切换主题。');
});

test('duplicate check failure shows an explicit error and preserves input (R4-D01)', async ({ page, request }) => {
  await session(page, request);
  await page.getByRole('banner').getByRole('button', { name: '创建', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '快速创建事项' });
  // 离线场景：直接掐断查重接口，模拟查重服务不可用。
  await page.route('**/api/v1/ai/detect-duplicates', (route) => route.abort());
  const title = `R4D01 查重离线 ${crypto.randomUUID()}`;
  await dialog.getByLabel('标题', { exact: true }).fill(title);
  await expect(dialog.getByRole('alert')).toContainText('查重暂不可用');
  // 绝不能把失败当作“无重复”隐藏，用户输入必须原样保留。
  await expect(dialog.getByText(/检测到可能重复的/)).toHaveCount(0);
  await expect(dialog.getByLabel('标题', { exact: true })).toHaveValue(title);
});

test('a failed PO generation shows the explicit error code and creates no draft (R6-F01)', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  // Keep the real HTTP error contract: the model answered but the payload was
  // not a usable PO draft. The UI must surface the code, never a template draft.
  await page.route('**/api/v1/work-items/intake/drafts', (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    return route.fulfill({
      status: 502,
      json: {
        code: 'ai_invalid_po_response',
        message: '上游 AI 返回的验收规格少于 3 条，未生成草稿；原始输入已保留，请重试。',
        raw_input_preserved: true,
      },
    });
  });
  const drafts = () => api<Array<{ id: string }>>(
    request, token, 'GET', `/work-items/intake/drafts?project_id=${project.id}&pending_only=false`,
  );
  const before = (await drafts()).length;
  const raw = `R6F01 失败不能降级 ${crypto.randomUUID()}`;
  await page.getByRole('button', { name: '展开或收起多入口粘贴整理' }).click();
  await page.getByPlaceholder(/粘贴需求/).fill(raw);
  await page.getByRole('button', { name: '生成并审阅 PO 草稿', exact: true }).click();
  const error = page.getByTestId('intake-error');
  await expect(error).toBeVisible();
  await expect(error).toContainText('ai_invalid_po_response');
  await expect(error).toContainText('原始输入已保留');
  // No reviewable draft appears — no template was substituted.
  await expect(page.getByTestId('intake-draft-review')).toHaveCount(0);
  await expect(page.getByPlaceholder(/粘贴需求/)).toHaveValue(raw);
  expect((await drafts()).length).toBe(before);
});
