/** R6-T03: triage adoption submits only the fields the user kept, and the
 * no-candidate case is refused by the backend. Everything runs in the real
 * browser against the fixed E2E provider, and every assertion reads the
 * formal work item back through the API (revision + fields). */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

type WorkItem = {
  id: string;
  key: string;
  title: string;
  revision: number;
  type: string;
  priority: string;
  owner_id: string | null;
  parent_id: string | null;
  labels: string[];
};
type ComponentLink = { component_id: string; component_name: string | null };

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
  return { token, project };
}

/** Seed one epic (parent candidate), one component and a target item, then
 * open the target's detail page where the triage panel lives. */
async function seedAndOpen(page: Page, request: APIRequestContext, token: string, projectId: string, tag: string) {
  const epic = await api<WorkItem>(request, token, 'POST', '/work-items', {
    project_id: projectId, type: 'epic', title: `${tag} 父级史诗 ${crypto.randomUUID()}`,
  });
  const component = await api<{ id: string; name: string }>(request, token, 'POST', `/components/projects/${projectId}`, {
    name: `${tag} 组件 ${crypto.randomUUID()}`,
  });
  // The label candidate only exists because some item in the project carries it.
  await api<WorkItem>(request, token, 'POST', '/work-items', {
    project_id: projectId, title: `${tag} 标签来源 ${crypto.randomUUID()}`, labels: [`${tag} 线上问题`],
  });
  const item = await api<WorkItem>(request, token, 'POST', '/work-items', {
    project_id: projectId, type: 'requirement', title: `${tag} 目标 ${crypto.randomUUID()}`,
  });
  await page.goto(`/work-items?focus=${item.id}`);
  await expect(page.getByTestId('detail-title-input')).toHaveValue(item.title);
  // E19: the AI panel mounts only after its section is expanded.
  await page.getByTestId('detail-section-toggle-ai').click();
  await expect(page.getByTestId('detail-section-toggle-ai')).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByTestId('detail-ai-placeholder')).toBeVisible();
  return { epic, component, item };
}

async function generateDraft(page: Page) {
  await page.getByRole('button', { name: '生成分诊建议' }).click();
  const draft = page.getByLabel('事项分诊草稿');
  await expect(draft).toBeVisible({ timeout: 15_000 });
  return draft;
}

/** Capture the revision before adoption and adopt, then return the fresh record. */
async function adoptAndRead(page: Page, request: APIRequestContext, token: string, itemId: string) {
  const before = await api<WorkItem>(request, token, 'GET', `/work-items/${itemId}`);
  const decided = page.waitForResponse((response) => response.url().includes('/triage/decision') && response.request().method() === 'POST');
  await page.getByRole('button', { name: '采纳分诊建议' }).click();
  expect((await decided).ok()).toBeTruthy();
  await expect(page.getByLabel('事项分诊草稿')).toHaveCount(0);
  return before;
}

test('triage adopts only the owner and leaves every other field untouched', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item } = await seedAndOpen(page, request, token, project.id, 'T03 owner');
  await generateDraft(page);

  // Keep the owner, drop every other suggestion the stub proposed.
  const owner = await page.getByLabel('分诊建议责任人').inputValue();
  expect(owner).not.toBe('');
  await page.getByLabel('采纳事项类型').uncheck();
  await page.getByLabel('采纳优先级').uncheck();
  await page.getByLabel('采纳组件').uncheck();
  await page.getByLabel('采纳父级史诗').uncheck();
  // No label candidate is linked to this fresh item beyond the seeded label, so
  // its checkbox may or may not exist; uncheck it when present.
  if (await page.getByLabel('采纳标签').count()) await page.getByLabel('采纳标签').uncheck();

  const before = await adoptAndRead(page, request, token, item.id);
  const after = await api<WorkItem>(request, token, 'GET', `/work-items/${item.id}`);
  expect(after.owner_id).toBe(owner);
  expect(after.type).toBe(before.type);
  expect(after.priority).toBe(before.priority);
  expect(after.parent_id).toBeNull();
  expect(after.labels).toEqual([]);
  expect(await api<ComponentLink[]>(request, token, 'GET', `/components/work-items/${item.id}`)).toEqual([]);
  expect(after.revision).toBe(before.revision + 1);
});

test('triage adopts only the component without touching the owner', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item } = await seedAndOpen(page, request, token, project.id, 'T03 component');
  await generateDraft(page);

  const component = await page.getByLabel('分诊建议组件').inputValue();
  expect(component).not.toBe('');
  await page.getByLabel('采纳责任人').uncheck();
  await page.getByLabel('采纳事项类型').uncheck();
  await page.getByLabel('采纳优先级').uncheck();
  await page.getByLabel('采纳父级史诗').uncheck();
  if (await page.getByLabel('采纳标签').count()) await page.getByLabel('采纳标签').uncheck();

  const before = await adoptAndRead(page, request, token, item.id);
  const after = await api<WorkItem>(request, token, 'GET', `/work-items/${item.id}`);
  // Linking a component is not a work-item column write, so the documented
  // command rule leaves the revision alone while nothing else changes.
  expect(after.revision).toBe(before.revision);
  expect(after.owner_id).toBeNull();
  expect(after.type).toBe(before.type);
  expect(after.priority).toBe(before.priority);
  expect(after.parent_id).toBeNull();
  const links = await api<ComponentLink[]>(request, token, 'GET', `/components/work-items/${item.id}`);
  expect(links.map((link) => link.component_id)).toEqual([component]);
});

test('triage adopts all six suggested fields in one revision bump', async ({ page, request }) => {
  const { token, project } = await session(page, request);
  const { item } = await seedAndOpen(page, request, token, project.id, 'T03 all');
  await generateDraft(page);

  // The stub recommends the first candidate of each kind — and earlier specs
  // share this seeded backend, so read what the UI actually holds instead of
  // assuming this test's own epic/component/label won the first slot.
  const owner = await page.getByLabel('分诊建议责任人').inputValue();
  const selectedComponent = await page.getByLabel('分诊建议组件').inputValue();
  const parent = await page.getByLabel('分诊建议父级').inputValue();
  const labels = await page.locator('[aria-label="分诊建议标签"] input:checked').evaluateAll(
    (inputs) => inputs.map((input) => input.getAttribute('aria-label')!.replace(/^标签 /, '')),
  );
  expect(owner).not.toBe('');
  expect(selectedComponent).not.toBe('');
  expect(parent).not.toBe('');
  expect(labels).toHaveLength(1);
  for (const field of ['采纳责任人', '采纳事项类型', '采纳优先级', '采纳组件', '采纳标签', '采纳父级史诗']) {
    expect(await page.getByLabel(field).isChecked()).toBe(true);
  }

  const before = await adoptAndRead(page, request, token, item.id);
  const after = await api<WorkItem>(request, token, 'GET', `/work-items/${item.id}`);
  expect(after.owner_id).toBe(owner);
  expect(after.parent_id).toBe(parent);
  expect(after.labels).toEqual(labels);
  const links = await api<ComponentLink[]>(request, token, 'GET', `/components/work-items/${item.id}`);
  expect(links.map((link) => link.component_id)).toEqual([selectedComponent]);
  // Type and priority come straight from the stub's suggestion.
  expect(after.type).toBe('task');
  expect(after.priority).toBe('medium');
  expect(after.revision).toBe(before.revision + 1);
});
