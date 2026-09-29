/** D19: real browser + isolated backend draft review and adoption flows.
 * AI generation uses the E2E-only fixed provider; no live model is contacted.
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

type DraftItem = {
  item_id: string;
  title: string;
  steps: string | null;
  expected_result: string | null;
};

type TestCaseDraft = {
  id: string;
  work_item_id: string;
  revision: number;
  accepted: boolean | null;
  feedback: string | null;
  payload: { test_cases: DraftItem[] };
};

async function api<T>(
  request: APIRequestContext,
  token: string,
  method: string,
  path: string,
  data?: unknown,
): Promise<T> {
  const response = await request.fetch(`${backendBaseUrl()}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}` },
    data,
  });
  if (!response.ok()) {
    throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
  }
  return await response.json() as T;
}

async function establishProjectSession(page: Page, request: APIRequestContext) {
  const token = await loginViaApi(request);
  const projects = await api<Array<{ id: string; name: string }>>(
    request, token, 'GET', '/api/v1/projects',
  );
  const project = projects.find((entry) => entry.name === 'E2E Project');
  expect(project, 'isolated E2E project is seeded').toBeTruthy();

  await page.goto('/');
  await page.evaluate(({ accessToken, projectId }) => {
    localStorage.setItem('token', accessToken);
    localStorage.setItem('selectedProjectId', projectId);
  }, { accessToken: token, projectId: project!.id });
  return { token, projectId: project!.id };
}

async function createRequirement(
  request: APIRequestContext,
  token: string,
  projectId: string,
) {
  // JR-M08: requirements merged into work items (requirement_kind non-null).
  return api<{ id: string }>(request, token, 'POST', '/api/v1/work-items/', {
    project_id: projectId,
    title: `D19 source ${crypto.randomUUID()}`,
    description: 'Browser test source for persisted draft review',
    type: 'requirement',
    requirement_kind: 'functional',
  });
}

async function generateDraftInBrowser(
  page: Page,
  request: APIRequestContext,
  token: string,
  projectId: string,
): Promise<TestCaseDraft> {
  const requirement = await createRequirement(request, token, projectId);
  await page.goto('/test-cases');
  await page.getByRole('button', { name: 'AI生成测试用例' }).click();
  await page.getByLabel('选择需求').selectOption(requirement.id);
  await page.getByRole('button', { name: '生成测试用例', exact: true }).click();
  await expect(page.getByTestId('draft-review-panel')).toBeVisible({ timeout: 15_000 });

  const drafts = await api<TestCaseDraft[]>(
    request, token, 'GET', `/api/v1/test-cases/drafts?project_id=${projectId}`,
  );
  const draft = drafts.find((entry) => entry.work_item_id === requirement.id);
  expect(draft, 'generated draft persists in the backend').toBeTruthy();
  return draft!;
}

test('generation survives refresh and workspace navigation; reviewed adoption replays one receipt', async ({ page, request }) => {
  const { token, projectId } = await establishProjectSession(page, request);
  const draft = await generateDraftInBrowser(page, request, token, projectId);
  const reviewedTitle = `D19 reviewed ${draft.id.slice(0, 8)}`;

  // A transient save failure keeps the edited text in the dialog; retrying
  // writes the new revision instead of losing the review.
  let failFirstSave = true;
  const draftUrl = `**/api/v1/test-cases/drafts/${draft.id}`;
  await page.route(draftUrl, async (route) => {
    if (route.request().method() === 'PUT' && failFirstSave) {
      failFirstSave = false;
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'temporary test outage' }),
      });
      return;
    }
    await route.continue();
  });
  const titleInput = page.getByRole('textbox', { name: '条目 1 标题' });
  await titleInput.fill(reviewedTitle);
  await page.getByTestId('draft-save').click();
  await expect(page.getByTestId('draft-error')).toContainText('保存失败');
  await page.getByTestId('draft-save').click();
  await expect.poll(async () => {
    const persisted = await api<TestCaseDraft>(
      request, token, 'GET', `/api/v1/test-cases/drafts/${draft.id}`,
    );
    return persisted.revision;
  }).toBe(2);
  await page.unroute(draftUrl);

  // Full refresh restores the saved edit from the pending-draft list.
  await page.reload();
  await page.getByTestId(`pending-draft-${draft.id}`).click();
  await expect(page.getByRole('textbox', { name: '条目 1 标题' })).toHaveValue(reviewedTitle);
  await page.getByRole('button', { name: '关闭草稿对话框' }).click();

  // The cross-page workspace queue deep-links back into the same review.
  await page.goto('/');
  const queueLink = page.getByTestId(`queue-item-to_adopt-${draft.id}`);
  await expect(queueLink).toBeVisible({ timeout: 15_000 });
  await queueLink.click();
  await expect(page.getByTestId('draft-review-panel')).toBeVisible();
  await expect(page.getByRole('textbox', { name: '条目 1 标题' })).toHaveValue(reviewedTitle);

  const metricsBefore = await api<{ decision_count: number }>(
    request, token, 'GET', `/api/v1/ai/decision-metrics?project_id=${projectId}`,
  );
  const adoptionRequestPromise = page.waitForRequest((candidate) =>
    candidate.url().includes(`/api/v1/test-cases/drafts/${draft.id}/adopt`)
    && candidate.method() === 'POST',
  );
  const adoptionResponsePromise = page.waitForResponse((response) =>
    response.url().includes(`/api/v1/test-cases/drafts/${draft.id}/adopt`)
    && response.request().method() === 'POST',
  );
  await page.getByTestId('draft-adopt').click();
  const [adoptionRequest, adoptionResponse] = await Promise.all([
    adoptionRequestPromise,
    adoptionResponsePromise,
  ]);
  const adoptionBody = adoptionRequest.postDataJSON();
  const adoption = await adoptionResponse.json() as {
    adopted_case_ids: string[];
    receipt_id: string;
    replayed: boolean;
  };
  expect(adoption.adopted_case_ids).toHaveLength(1);
  expect(adoption.replayed).toBe(false);
  await expect(page.getByTestId('draft-decision')).toContainText('已采纳 1 条用例');

  // Retry the identical operation as an old in-flight client might do after
  // losing its response. The API returns the same formal ID and receipt.
  const replay = await api<typeof adoption>(
    request, token, 'POST', `/api/v1/test-cases/drafts/${draft.id}/adopt`, adoptionBody,
  );
  expect(replay.replayed).toBe(true);
  expect(replay.receipt_id).toBe(adoption.receipt_id);
  expect(replay.adopted_case_ids).toEqual(adoption.adopted_case_ids);

  const afterReplay = await api<{ decision_count: number }>(
    request, token, 'GET', `/api/v1/ai/decision-metrics?project_id=${projectId}`,
  );
  expect(afterReplay.decision_count).toBe(metricsBefore.decision_count + 1);
  const formalCase = await api<{ id: string; title: string }>(
    request, token, 'GET', `/api/v1/test-cases/${adoption.adopted_case_ids[0]}`,
  );
  expect(formalCase.title).toBe(reviewedTitle);
  const testCases = await api<Array<{ id: string; title: string }>>(
    request, token, 'GET', `/api/v1/test-cases/?project_id=${projectId}`,
  );
  expect(testCases.filter((item) => item.title === reviewedTitle)).toHaveLength(1);
  const persistedDraft = await api<TestCaseDraft>(
    request, token, 'GET', `/api/v1/test-cases/drafts/${draft.id}`,
  );
  expect(persistedDraft.accepted).toBe(true);
});

test('stale review surfaces a conflict; reloaded draft can be rejected with its reason', async ({ page, request }) => {
  const { token, projectId } = await establishProjectSession(page, request);
  const draft = await generateDraftInBrowser(page, request, token, projectId);
  const [item] = draft.payload.test_cases;

  // Simulate another reviewer saving a newer revision on an independent API
  // request while this browser still holds revision 1.
  await api(request, token, 'PUT', `/api/v1/test-cases/drafts/${draft.id}`, {
    expected_revision: draft.revision,
    items: [{ ...item, title: `D19 server edit ${draft.id.slice(0, 8)}` }],
  });
  const current = await api<TestCaseDraft>(
    request, token, 'GET', `/api/v1/test-cases/drafts/${draft.id}`,
  );
  const serverTitle = current.payload.test_cases[0].title;

  await page.getByRole('textbox', { name: '条目 1 标题' }).fill('D19 stale browser edit');
  await page.getByTestId('draft-save').click();
  await expect(page.getByTestId('draft-conflict')).toContainText('已被其他人更新');
  await page.getByTestId('draft-reload').click();
  await expect(page.getByRole('textbox', { name: '条目 1 标题' })).toHaveValue(serverTitle);

  const feedback = `D19 reject ${draft.id.slice(0, 8)}`;
  await page.getByRole('textbox', { name: '拒绝原因' }).fill(feedback);
  const metricsBefore = await api<{ decision_count: number }>(
    request, token, 'GET', `/api/v1/ai/decision-metrics?project_id=${projectId}`,
  );
  await page.getByTestId('draft-reject').click();
  await expect(page.getByTestId('draft-decision')).toContainText('草稿已拒绝');
  await expect(page.getByTestId('draft-adopt')).toHaveCount(0);

  const rejected = await api<TestCaseDraft>(
    request, token, 'GET', `/api/v1/test-cases/drafts/${draft.id}`,
  );
  expect(rejected.accepted).toBe(false);
  expect(rejected.feedback).toBe(feedback);
  const metricsAfter = await api<{ decision_count: number; rejected_count: number }>(
    request, token, 'GET', `/api/v1/ai/decision-metrics?project_id=${projectId}`,
  );
  expect(metricsAfter.decision_count).toBe(metricsBefore.decision_count + 1);
  expect(metricsAfter.rejected_count).toBeGreaterThan(0);
  const formalCases = await api<Array<{ title: string }>>(
    request, token, 'GET', `/api/v1/test-cases/?project_id=${projectId}`,
  );
  expect(formalCases.some((entry) => entry.title === serverTitle)).toBe(false);
});
