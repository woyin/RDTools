/** E21: project initialisation wizard + enterprise process templates, against
 * the real Go API and a fresh migrated schema. Persisted rows are verified
 * through the same API after each UI action. */
import { expect, test } from '@playwright/test';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken, type Json } from './fixtures/e21-28';

test('wizard previews a system template and creates a project with persisted stages', async ({ page, request }) => {
  const api = await adminApi(request);
  const templates = expectOkList(await api.get('project-templates?active_only=true'), 'list project templates');
  expect(Array.isArray(templates)).toBeTruthy();
  const template = templates.find((row) => row.is_system) ?? templates[0];
  expect(template?.id).toBeTruthy();

  const preview = expectOk(await api.post('projects/preview-template', { template_id: template.id }), 'preview template');
  expect((preview.workflow_statuses || []).length).toBeGreaterThan(0);
  expect((preview.process?.stages || []).length).toBeGreaterThan(0);

  await useToken(page, api.token);
  await page.goto('/projects');
  await expect(page.getByRole('heading', { name: '项目列表', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'E2E Project' })).toBeVisible();
  await page.getByRole('button', { name: '初始化向导' }).click();
  await expect(page).toHaveURL(/\/projects\/wizard$/);
  await expect(page.getByRole('heading', { name: '项目初始化向导', exact: true })).toBeVisible();

  await page.locator('button', { hasText: template.name }).first().click();
  await expect(page.getByRole('heading', { name: /模板预览：/ })).toBeVisible();
  for (const section of ['工作流状态', '看板列', '研发流程', '门禁策略', '角色权限覆盖']) {
    await expect(page.getByText(section, { exact: true })).toBeVisible();
  }
  await page.getByRole('button', { name: /下一步/ }).click();

  const suffix = uniqueSuffix();
  const name = `E2E 向导项目 ${suffix}`;
  const key = `WZ${suffix.toUpperCase()}`.slice(0, 12);
  await page.locator('#wizard-name').fill(name);
  await page.locator('#wizard-key').fill(key);
  await page.getByRole('button', { name: '创建项目' }).click();
  await expect(page.getByText('项目已创建')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/工作流状态：\d+ 个/)).toBeVisible();
  await expect(page.getByText(/流程阶段：\d+ 个/)).toBeVisible();

  // Persisted through the real API: project row plus its generated process.
  const projects = expectOkList(await api.get('projects'), 'list projects after create');
  const created = projects.find((row) => row.name === name);
  expect(created, 'created project must be persisted').toBeTruthy();
  const processes = expectOk(await api.get(`processes?project_id=${created.id}`), 'list project processes');
  const rows = Array.isArray(processes) ? processes : (processes.processes ?? processes.items ?? []);
  expect(rows.length).toBeGreaterThan(0);
  const detail = expectOk(await api.get(`processes/${rows[0].id}`), 'get process detail');
  const stages = detail.stages || [];
  expect(stages.length).toBeGreaterThan(0);
  expect(stages.some((stage: Json) => Boolean(stage.gate_role))).toBeTruthy();

  await page.getByRole('button', { name: '进入项目' }).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${created.id}$`));
});

test('process templates CRUD persists and system templates stay read-only', async ({ page, request }) => {
  const api = await adminApi(request);
  const suffix = uniqueSuffix();
  const name = `E2E 流程模板 ${suffix}`;
  const renamed = `${name} 改`;

  await useToken(page, api.token);
  await page.goto('/process-templates');
  await expect(page.getByRole('heading', { name: '企业流程模板', exact: true })).toBeVisible();
  const existing = expectOkList(await api.get('process-templates?active_only=false'), 'list process templates');
  const systemTemplate = existing.find((row) => row.is_system);
  expect(systemTemplate).toBeTruthy();
  await expect(page.getByText('系统模板（只读）').first()).toBeVisible();

  // Read-only system template rejects deletion on the backend (409).
  const forbidden = await api.del(`process-templates/${systemTemplate.id}`);
  expect(forbidden.status).toBe(409);

  await page.getByRole('button', { name: '新建模板' }).click();
  await page.locator('#pt-name').fill(name);
  await page.locator('#pt-description').fill('E2E 门禁模板');
  await page.getByLabel('阶段 1 名称').fill('开发阶段');
  await page.getByLabel('阶段 1 门禁角色').selectOption('admin');
  await page.getByLabel('独立代码评审').check();
  await page.locator('#pt-max_pending_reviews_warn').fill('3');
  await page.getByRole('button', { name: '保存' }).click();
  await expect(page.getByText('模板已创建')).toBeVisible({ timeout: 15_000 });

  const createdList = expectOkList(await api.get('process-templates?active_only=false'), 'list after create');
  const created = createdList.find((row) => row.name === name);
  expect(created, 'created template must be persisted').toBeTruthy();
  expect(created.stages?.[0]?.gate_role).toBe('admin');
  expect(created.gate_config?.enabled_clauses).toContain('independent_code_review');
  expect(created.gate_config?.max_pending_reviews_warn).toBe(3);

  const card = page.locator('article', { hasText: name });
  await card.getByRole('button', { name: '编辑' }).click();
  await page.locator('#pt-name').fill(renamed);
  await page.getByRole('button', { name: '保存' }).click();
  await expect(page.getByText('模板已更新')).toBeVisible({ timeout: 15_000 });

  const afterEdit = expectOk(await api.get(`process-templates/${created.id}`), 'get template after edit');
  expect(afterEdit.name).toBe(renamed);
  expect(afterEdit.version).toBeGreaterThan(created.version ?? 1);

  const renamedCard = page.locator('article', { hasText: renamed });
  await renamedCard.getByRole('button', { name: '停用' }).click();
  await expect(page.getByText('模板已停用')).toBeVisible({ timeout: 15_000 });
  const afterToggle = expectOk(await api.get(`process-templates/${created.id}`), 'get template after toggle');
  expect(afterToggle.is_active).toBe(false);

  page.once('dialog', (dialog) => void dialog.accept());
  await renamedCard.getByRole('button', { name: `删除模板 ${renamed}` }).click();
  await expect(page.getByText('模板已删除')).toBeVisible({ timeout: 15_000 });
  const afterDelete = expectOkList(await api.get('process-templates?active_only=false'), 'list after delete');
  expect(afterDelete.some((row) => row.id === created.id)).toBe(false);
});

test('processes page creates a process from an enterprise template with gate roles', async ({ page, request }) => {
  const api = await adminApi(request);
  const features = expectOk(await api.get('features/'), 'features');
  const projects = expectOkList(await api.get('projects'), 'list projects');
  const project = projects[0];
  expect(project?.id).toBeTruthy();
  const templates = expectOkList(await api.get('process-templates?active_only=true'), 'list active process templates');
  const template = templates[0];
  expect(template?.id).toBeTruthy();
  const suffix = uniqueSuffix();
  const name = `E2E 模板流程 ${suffix}`;

  await useToken(page, api.token);
  await page.goto('/processes');

  // /processes is behind the optional "processes" feature flag (off by default).
  if (!features.processes) {
    await expect(page.getByText('模块未启用')).toBeVisible();
    const created = expectOk(await api.post('processes/from-template', {
      project_id: project.id, template_id: template.id, name,
    }), 'create process from template via API');
    const detail = expectOk(await api.get(`processes/${created.id}`), 'get process detail');
    expect((detail.stages || []).length).toBeGreaterThan(0);
    expect((detail.stages || []).some((stage: Json) => Boolean(stage.gate_role))).toBeTruthy();
    return;
  }

  await expect(page.getByRole('heading', { name: '研发流程管理', exact: true })).toBeVisible();
  await page.getByLabel('选择项目').selectOption(project.id);
  await page.getByRole('button', { name: '使用模板' }).click();
  await page.getByRole('button', { name: '企业流程模板' }).click();
  await page.locator('#process-template-select').selectOption(template.id);
  await page.locator('#process-name').fill(name);
  await page.getByRole('main').getByRole('button', { name: '创建', exact: true }).click();

  await expect(page.getByRole('heading', { name })).toBeVisible({ timeout: 15_000 });
  const created = expectOk(await api.get(`processes?project_id=${project.id}`), 'list processes after create');
  const rows = Array.isArray(created) ? created : (created.processes ?? created.items ?? []);
  const row = rows.find((item: Json) => item.name === name);
  expect(row, 'created process must be persisted').toBeTruthy();
  const detail = expectOk(await api.get(`processes/${row.id}`), 'get process detail');
  expect((detail.stages || []).length).toBeGreaterThan(0);
  expect((detail.stages || []).some((stage: Json) => Boolean(stage.gate_role))).toBeTruthy();
});
