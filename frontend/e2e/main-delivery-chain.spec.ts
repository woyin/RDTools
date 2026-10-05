/** O02: the daily development chain in one real browser pass:
 *   来源/事项 → 人工排期 → 测试草稿编辑采纳 → 测试失败 → 缺陷回链 → 人工发布记录
 * Key states move through real UI/API actions only — never direct DB writes.
 * AI steps run against the fixed-response test stub; the manual-acceptance
 * checklist in docs/verification/main-chain.md covers the live-model path.
 */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

test('one work item travels from source to release record', async ({ page, request }) => {
  // One login per chain: repeated logins trip the auth rate limiter.
  let cachedToken: string | null = null;
  const token = async () => {
    cachedToken ??= await loginViaApi(request);
    return cachedToken;
  };
  const api = async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${await token()}` },
      data,
    });
    if (!response.ok()) {
      throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    }
    return response.json();
  };

  const browserToken = await token();
  const projects = await api('GET', '/api/v1/projects');
  const project = projects.find((p: { name: string }) => p.name === 'E2E Project');

  // Establish the browser session for the UI legs of the chain.
  await page.goto('/');
  await page.evaluate(({ token, projectId }) => {
    localStorage.setItem('token', token);
    localStorage.setItem('selectedProjectId', projectId);
  }, { token: browserToken, projectId: String(project.id) });

  // 1. 事项来源：把粘贴文本持久化为 PO 草稿，经人工审阅后采纳。
  await page.goto('/work-items');
  // The intake form auto-collapses when items exist — expand it, paste the
  // source text, review the fixed-response draft, and adopt the saved revision.
  const sourceText = 'O02 主链事项：完成登录功能并验证发布';
  await page.getByRole('button', { name: '展开或收起多入口粘贴整理' }).click();
  await page.getByPlaceholder(/粘贴需求/).fill(sourceText);
  const intakeDraftResponsePromise = page.waitForResponse((response) =>
    response.url().includes('/api/v1/work-items/intake/drafts')
    && response.request().method() === 'POST',
  );
  await page.getByRole('button', { name: '生成并审阅 PO 草稿', exact: true }).click();
  const intakeDraftResponse = await intakeDraftResponsePromise;
  const intakeDraft = await intakeDraftResponse.json() as { id: string };
  await expect(page.getByTestId('intake-draft-review')).toBeVisible({ timeout: 15_000 });
  const reviewResponsePromise = page.waitForResponse((response) =>
    response.url().includes(`/api/v1/work-items/intake/drafts/${intakeDraft.id}`)
    && response.request().method() === 'PUT',
  );
  await page.getByTestId('intake-draft-save').click();
  const reviewResponse = await reviewResponsePromise;
  expect(reviewResponse.ok(), await reviewResponse.text()).toBe(true);
  await expect(page.getByTestId('intake-draft-revision')).toHaveText('v2');
  const intakeAdoptionResponsePromise = page.waitForResponse((response) =>
    response.url().includes(`/api/v1/work-items/intake/drafts/${intakeDraft.id}/adopt`)
    && response.request().method() === 'POST',
  );
  await page.getByTestId('intake-draft-adopt').click();
  const adoptedItem = await (await intakeAdoptionResponsePromise).json() as {
    id: string;
    title: string;
    status: string;
  };
  const item = adoptedItem;

  // 2. 人工排期：通过共用事项详情的真实状态选择器推进到待排期。
  // Use the adoption receipt's ID (never a title substring, which can match
  // seeded items) so only the item created by this test can be selected.
  await page.goto(`/work-items?focus=${item.id}`);
  await expect(page.getByTestId('detail-title-input')).toHaveValue(item.title, { timeout: 15_000 });
  await page.getByTestId('detail-status-select').selectOption('ready_for_planning');
  await expect.poll(async () => (await api('GET', `/api/v1/work-items/${item.id}`)).status).toBe('ready_for_planning');

  // 刷新后状态仍在（服务器事实，非本地内存）。
  await page.reload();
  await expect(page.getByTestId('detail-title-input')).toHaveValue(item.title);
  const persisted = await api('GET', `/api/v1/work-items/${item.id}`);
  expect(persisted.status).toBe('ready_for_planning');

  // 3. 测试草稿：固定 AI 生成 → UI 编辑采纳。
  // JR-M08: requirements merged into work items (requirement_kind non-null).
  const requirement = await api('POST', '/api/v1/work-items/', {
    project_id: project.id,
    title: 'O02 登录功能',
    description: '支持账号密码登录',
    type: 'requirement',
    requirement_kind: 'functional',
  });
  const draftResponse = await api('POST', '/api/v1/test-cases/drafts/generate', {
    work_item_id: requirement.id,
    test_type: 'functional',
  });
  const draftId = draftResponse.id;

  await page.goto(`/test-cases?draft_id=${draftId}`);
  await expect(page.getByTestId('draft-review-panel')).toBeVisible({ timeout: 15_000 });
  await page.getByTestId('draft-adopt').click();
  await expect(page.getByTestId('draft-decision')).toContainText('已采纳 1 条用例');

  // 4. 测试失败 → 缺陷回链。
  const testRun = await api('POST', '/api/v1/test-runs/', {
    project_id: project.id,
    name: 'O02 主链执行',
    work_item_id: item.id,
  });
  const failedResult = await api('POST', `/api/v1/test-runs/${testRun.id}/results`, {
    status: 'failed',
    actual_result: '登录返回 500',
    create_bug_on_failure: true,
  });
  const bugId = failedResult.bug_work_item_id;
  expect(bugId).toBeTruthy();

  await page.goto(`/test-runs?run_id=${testRun.id}`);
  const defectLink = page.getByTestId(/^defect-link-/).first();
  await expect(defectLink).toBeVisible({ timeout: 15_000 });
  await defectLink.click();
  await expect(page.getByTestId('detail-title-input')).toHaveValue('测试失败：O02 主链执行');
  const defect = await api('GET', `/api/v1/work-items/${bugId}`);
  expect(defect.key).toMatch(new RegExp(`^${project.key}-[0-9]+$`));
  expect(defect.parent_id).toBeNull();

  // 5. 人工发布记录：发布 + 发布项关联同一条事项。
  const release = await api('POST', '/api/v1/releases/', {
    project_id: project.id,
    name: 'O02 首次发布',
    version: '0.1.0-e2e',
  });
  await api('POST', `/api/v1/releases/${release.id}/items`, {
    work_item_id: item.id,
    title: item.title,
    status: 'released',
  });
  await page.goto('/releases');
  await expect(page.getByText('O02 首次发布')).toBeVisible({ timeout: 15_000 });

  // 6. 追溯闭环：来源执行 ↔ 缺陷 ↔ 事项 ↔ 发布记录均可从 UI 到达。
  const trace = await api('GET', `/api/v1/test-runs/by-defect/${bugId}`);
  expect(trace.run_id).toBe(testRun.id);
});
