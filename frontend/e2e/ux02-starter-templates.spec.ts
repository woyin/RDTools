/** UX02 acceptance: blank projects preview and apply a starter template once
 * through the real UI and API; non-empty, repeated and member cases are
 * rejected without modifying existing data. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl } from './fixtures/auth';
import { adminApi, expectOk, expectOkList, uniqueSuffix, useToken } from './fixtures/e21-28';
import { createBlankProject, newDeveloper, parseStarterApply, parseStarterPreview, processRows } from './fixtures/ux';

test('UX02 空白项目在详情页预览并初始化研发流程模板', async ({ page, request }) => {
  const pageErrors: string[] = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  const admin = await adminApi(request);
  const project = await createBlankProject(admin, 'u2a');

  const anonGet = await request.get(`${backendBaseUrl()}/api/v1/projects/${project.id}/starter-templates`);
  expect(anonGet.status()).toBe(401);
  const anonPost = await request.post(`${backendBaseUrl()}/api/v1/projects/${project.id}/starter-templates`, { data: { template_id: 'x' } });
  expect(anonPost.status()).toBe(401);

  const preview = parseStarterPreview(expectOk(await admin.get(`projects/${project.id}/starter-templates`), 'starter preview'));
  expect(preview.eligible).toBe(true);
  expect(preview.templates.length).toBeGreaterThan(0);
  for (const tpl of preview.templates) {
    expect(tpl.id.length).toBeGreaterThan(0);
    expect(tpl.name.length).toBeGreaterThan(0);
  }
  const chosen = preview.templates[0];
  const beforeProcesses = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'processes before'));
  expect(beforeProcesses.length).toBe(0);

  await useToken(page, admin.token);
  await page.goto(`/projects/${project.id}`);
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible({ timeout: 15_000 });
  const card = page.getByTestId('starter-templates');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.getByRole('heading', { name: '研发流程模板' })).toBeVisible();
  for (const tpl of preview.templates) {
    await expect(page.getByTestId(`starter-template-${tpl.id}`)).toBeVisible();
  }
  await page.getByTestId(`starter-template-${chosen.id}`).click();
  const previewBox = page.getByTestId('starter-preview');
  await expect(previewBox).toBeVisible();
  await expect(previewBox.getByRole('heading', { name: `预览：${chosen.name}` })).toBeVisible();
  for (const item of chosen.items) {
    await expect(previewBox.getByText(item, { exact: true })).toBeVisible();
  }
  await page.getByTestId('starter-apply').click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: '确认初始化研发流程？' })).toBeVisible();
  await dialog.getByRole('button', { name: '确认初始化', exact: true }).click();
  const result = page.getByTestId('starter-result');
  await expect(result).toBeVisible({ timeout: 15_000 });
  await expect(result.getByRole('heading', { name: '研发流程初始化完成' })).toBeVisible();
  await expect(page.getByTestId('starter-templates')).toHaveCount(0);

  const afterPreview = parseStarterPreview(expectOk(await admin.get(`projects/${project.id}/starter-templates`), 'starter preview after apply'));
  expect(afterPreview.eligible).toBe(false);
  const afterProcesses = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'processes after apply'));
  expect(afterProcesses.length).toBeGreaterThan(0);
  const processDetail = expectOk(await admin.get(`processes/${String(afterProcesses[0].id)}`), 'process detail after apply');
  expect(((processDetail.stages as unknown[]) ?? []).length).toBeGreaterThan(0);

  await page.reload();
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('starter-templates')).toHaveCount(0);
  await expect(page.getByTestId('starter-result')).toHaveCount(0);

  const repeat = await admin.post(`projects/${project.id}/starter-templates`, { template_id: chosen.id });
  expect(repeat.status).toBe(200);
  expect(parseStarterApply(repeat.body).template_id).toBe(chosen.id);
  const afterRepeat = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'processes after repeat'));
  expect(afterRepeat.length).toBe(afterProcesses.length);

  let alternative = preview.templates.find((tpl) => tpl.id !== chosen.id)?.id;
  if (!alternative) {
    const active = expectOkList(await admin.get('project-templates?active_only=true'), 'active project templates');
    alternative = active.map((tpl) => String(tpl.id)).find((id) => id !== chosen.id);
  }
  expect(alternative, 'an alternate active template must exist').toBeTruthy();
  const conflict = await admin.post(`projects/${project.id}/starter-templates`, { template_id: alternative });
  expect(conflict.status).toBe(409);
  expect(conflict.body).toBeTruthy();
  const afterConflict = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'processes after conflict'));
  expect(afterConflict.length).toBe(afterProcesses.length);
  expect(pageErrors).toEqual([]);
});

test('UX02 非空项目不显示初始化入口且 API 返回 409', async ({ page, request }) => {
  const admin = await adminApi(request);
  const project = await createBlankProject(admin, 'u2b');
  const seedTitle = `UX02 既有事项 ${uniqueSuffix()}`;
  expectOk(await admin.post('work-items', { title: seedTitle, type: 'requirement', project_id: project.id }), 'seed work item');

  const preview = parseStarterPreview(expectOk(await admin.get(`projects/${project.id}/starter-templates`), 'non-empty preview'));
  expect(preview.eligible).toBe(false);
  const reference = parseStarterPreview(expectOk(await admin.get(`projects/${project.id}/starter-templates`), 'non-empty preview repeat'));
  expect(Array.isArray(reference.templates)).toBe(true);

  const blank = await createBlankProject(admin, 'u2c');
  const blankPreview = parseStarterPreview(expectOk(await admin.get(`projects/${blank.id}/starter-templates`), 'blank reference preview'));
  expect(blankPreview.eligible).toBe(true);
  const templateId = blankPreview.templates[0].id;

  const before = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'non-empty processes before'));
  const rejected = await admin.post(`projects/${project.id}/starter-templates`, { template_id: templateId });
  expect(rejected.status).toBe(409);
  const after = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'non-empty processes after'));
  expect(after.length).toBe(before.length);

  const items = expectOkList(await admin.get(`work-items?project_id=${project.id}`), 'non-empty work items');
  expect(items.some((item) => item.title === seedTitle)).toBe(true);

  await useToken(page, admin.token);
  await page.goto(`/projects/${project.id}`);
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('starter-templates')).toHaveCount(0);
});

test('UX02 项目 member 可预览但提交返回 403 且表单不丢失', async ({ page, request }) => {
  const admin = await adminApi(request);
  const project = await createBlankProject(admin, 'u2d');
  const member = await newDeveloper(request, 'u2mem');
  expectOk(await admin.post(`teams/projects/${project.id}/members`, { user_id: member.id, role: 'member' }), 'add member');

  const preview = parseStarterPreview(expectOk(await member.api.get(`projects/${project.id}/starter-templates`), 'member preview'));
  expect(preview.eligible).toBe(true);
  expect(preview.templates.length).toBeGreaterThan(0);
  const templateId = preview.templates[0].id;

  const forbidden = await member.api.post(`projects/${project.id}/starter-templates`, { template_id: templateId });
  expect(forbidden.status).toBe(403);
  const processes = processRows(expectOk(await admin.get(`processes?project_id=${project.id}`), 'processes after member attempt'));
  expect(processes.length).toBe(0);

  await useToken(page, member.api.token);
  await page.goto(`/projects/${project.id}`);
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible({ timeout: 15_000 });
  const card = page.getByTestId('starter-templates');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await page.getByTestId(`starter-template-${templateId}`).click();
  await expect(page.getByTestId('starter-preview')).toBeVisible();
  await page.getByTestId('starter-apply').click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '确认初始化', exact: true }).click();
  const alert = page.getByTestId('starter-error');
  await expect(alert).toBeVisible({ timeout: 15_000 });
  await expect(alert).toContainText('初始化失败');
  await expect(page.getByTestId('starter-preview')).toBeVisible();
  await expect(page.getByTestId(`starter-template-${templateId}`)).toHaveAttribute('aria-checked', 'true');
});
