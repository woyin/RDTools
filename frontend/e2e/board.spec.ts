/** JR-U03: kanban board e2e — cross-column drag = status flow (with backend
 * rejection rebound), in-column drag = rank persistence across reload,
 * swimlanes, quick filters, and a 500-card performance measurement.
 * Items are seeded via the API; drags happen with real pointer events. */
import { expect, test, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function makeApi(request: import('@playwright/test').APIRequestContext, token: string) {
  return async (method: string, path: string, data?: unknown) => {
    const response = await request.fetch(`${backendBaseUrl()}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}` },
      data,
    });
    if (!response.ok()) {
      throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    }
    return response.json();
  };
}

async function openBoard(page: Page, token: string, projectKey: string): Promise<void> {
  await page.addInitScript((t) => {
    localStorage.setItem('token', t);
  }, token);
  await page.goto(`/projects/${projectKey}/board`);
  await expect(page.getByTestId('board-mode-backlog')).toBeVisible();
}

test('governance: blocked drag opens spec, saves and permits a deliberate retry', async ({page,request}) => {
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const project = await api('POST','/api/v1/projects',{name:'规格门禁验收',key:`GT${Date.now().toString(36).toUpperCase()}`});
  await api('PUT',`/api/v1/ai-governance/projects/${project.id}/policy`,{require_spec_gate_on_start:true});
  const item = await api('POST','/api/v1/work-items',{title:'补齐规格后重试',project_id:project.id});
  await openBoard(page,token,project.key);
  await dragCard(page,item.key,'board-column-in_progress');
  const dialog=page.getByRole('dialog');
  await expect(dialog).toContainText('补齐规格');
  await dialog.getByRole('button',{name:'补充规格'}).click();
  for(const label of ['问题陈述','可测验收标准','明确不做项','成功指标与埋点','上下文链接']) await dialog.getByLabel(label).fill(label==='上下文链接'?'https://example.org/spec':label);
  await dialog.getByRole('button',{name:/确认/}).click();
  await expect(dialog).toContainText('已保存');
  expect((await api('GET',`/api/v1/work-items/${item.id}`)).status).toBe('needs_triage');
  await dialog.getByRole('button',{name:'关闭'}).click();
  await dragCard(page,item.key,'board-column-in_progress');
  await expect(page.getByTestId('board-toast')).toContainText('已移动');
  expect((await api('GET',`/api/v1/work-items/${item.id}`)).status).toBe('in_progress');
  await api('PUT',`/api/v1/ai-governance/projects/${project.id}/policy`,{enforce_on_done:true,enabled_clauses:['contract_verified']});
  await api('PATCH',`/api/v1/work-items/${item.id}/status`,{status:'needs_validation'});
  await page.goto(`/browse/${item.key}`);
  const status=page.getByTestId('detail-status-select');
  await status.selectOption('done');
  await expect(dialog).toContainText('接口契约校验');
  await dialog.getByLabel('验证证据链接').fill('https://example.org/contract');
  await dialog.getByRole('button',{name:'确认验证通过'}).click();
  await expect(dialog).toContainText('证据已保存');
  await dialog.getByRole('button',{name:'关闭'}).click();
  await expect(status).toHaveValue('needs_validation');
  await status.selectOption('done');
  await expect(status).toHaveValue('done');
  expect((await api('GET',`/api/v1/work-items/${item.id}`)).status).toBe('done');
});

async function cardKeysIn(page: Page, columnKey: string): Promise<string[]> {
  return page
    .getByTestId(`board-column-${columnKey}`)
    .locator('[data-testid^="board-card-"]')
    .evaluateAll((els) => els.map((e) => e.getAttribute('data-testid')!.replace('board-card-', '')));
}

/** Drag a card onto another card / column with real pointer events. */
async function dragCard(page: Page, fromKey: string, toTestId: string): Promise<void> {
  const from = page.getByTestId(`board-card-${fromKey}`);
  const to = page.getByTestId(toTestId);
  const fromBox = await from.boundingBox();
  const toBox = await to.boundingBox();
  if (!fromBox || !toBox) throw new Error('missing bounding box for drag');
  const startX = fromBox.x + fromBox.width / 2;
  const startY = fromBox.y + 10;
  const endX = toBox.x + toBox.width / 2;
  const endY = toBox.y + Math.min(toBox.height / 2, 30);
  await page.mouse.move(startX, startY);
  await page.mouse.down();
  await page.mouse.move(startX + 8, startY + 4, { steps: 3 });
  await page.mouse.move(endX, endY, { steps: 12 });
  await page.waitForTimeout(120);
  await page.mouse.up();
}

test('board: cross-column flow with rejection rebound, in-column sort, swimlanes, filters', async ({ page, request }) => {
  test.setTimeout(90_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const me = await api('GET', '/api/v1/auth/me');
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 看板 ${suffix}`,
    key: `EB${suffix}`,
  });

  const a = await api('POST', '/api/v1/work-items', { title: '看板流转事项', project_id: project.id, owner_id: me.id });
  const b = await api('POST', '/api/v1/work-items', { title: '看板排序乙', project_id: project.id, owner_id: me.id });
  const c = await api('POST', '/api/v1/work-items', { title: '看板排序丙', project_id: project.id, owner_id: me.id });
  const tagged = await api('POST', '/api/v1/work-items', { title: '带标签事项', project_id: project.id, owner_id: me.id });
  await api('PUT', `/api/v1/work-items/${tagged.id}`, { labels: ['e2e标签'] });

  await openBoard(page, token, project.key);

  // -- Column layout + seeded order (rank tail insertion).
  expect(await cardKeysIn(page, 'todo')).toEqual([a.key, b.key, c.key, tagged.key]);

  // -- In-column drag persists rank across reload (drag 2nd card onto 1st slot).
  let keys = await cardKeysIn(page, 'todo');
  const rankResponse = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && new URL(response.url()).pathname === `/api/v1/work-items/${b.id}/rank`,
  );
  await dragCard(page, b.key, `board-card-${a.key}`);
  expect((await rankResponse).status()).toBe(200);
  keys = await cardKeysIn(page, 'todo');
  expect(keys.indexOf(b.key)).toBeLessThan(keys.indexOf(a.key));
  await page.reload();
  await expect(page.getByTestId('board-mode-backlog')).toBeVisible();
  keys = await cardKeysIn(page, 'todo');
  expect(keys.indexOf(b.key)).toBeLessThan(keys.indexOf(a.key)); // refresh keeps order

  // -- Cross-column drag performs the status transition (needs_triage → in_progress).
  await dragCard(page, a.key, 'board-column-in_progress');
  await expect(page.getByTestId('board-toast')).toContainText('已移动到「进行中」');
  await expect(page.getByTestId(`board-card-${a.key}`)).toBeVisible();
  await page.reload();
  await expect(page.getByTestId(`board-card-${a.key}`)).toBeVisible();
  expect(await cardKeysIn(page, 'in_progress')).toContain(a.key); // refresh keeps status

  // -- Invalid transition: unreachable columns are non-droppable during drag.
  //    Data-driven: only exercise this leg when needs_validation is truly
  //    unreachable from b's current status per the workflow API.
  const columnOf = async (key: string): Promise<string> => {
    for (const col of ['todo', 'in_progress', 'in_review', 'done']) {
      if ((await cardKeysIn(page, col)).includes(key)) return col;
    }
    throw new Error(`card ${key} not found on the board`);
  };
  const transitions = await api('GET', `/api/v1/work-items/${b.id}/transitions`);
  const reachable = new Set<string>(
    (transitions.transitions as Array<{ to_status: string }>).map((t) => t.to_status),
  );
  if (!reachable.has('needs_validation')) {
    // Pointer drops land on the nearest ENABLED droppable, so assert only
    // that the unreachable column never receives the card.
    await dragCard(page, b.key, 'board-column-in_review');
    await page.reload();
    await expect(page.getByTestId('board-mode-backlog')).toBeVisible();
    expect(await cardKeysIn(page, 'in_review')).not.toContain(b.key);
  }

  // -- Backend rejection: intercept the PATCH and force a 422; the board must
  //    rebound the card and surface the reason.
  await page.route(`**/api/v1/work-items/${b.id}/status`, async (route) => {
    await route.fulfill({
      status: 422,
      contentType: 'application/json',
      body: JSON.stringify({ detail: '工作流规则拒绝该状态流转' }),
    });
  });
  const bucketOfStatus: Record<string, string> = {
    needs_triage: 'todo', needs_review: 'todo', ready_for_planning: 'todo',
    in_progress: 'in_progress', needs_validation: 'in_review',
    done: 'done', closed: 'done',
  };
  const beforeCol = await columnOf(b.key);
  const targetStatus = [...reachable].find((s) => bucketOfStatus[s] !== beforeCol);
  if (!targetStatus) throw new Error('no reachable cross-column transition available');
  const targetCol = bucketOfStatus[targetStatus];
  const [patchReq] = await Promise.all([
    page.waitForRequest(
      (r) => r.url().includes(`/api/v1/work-items/${b.id}/status`) && r.method() === 'PATCH',
      { timeout: 15_000 },
    ),
    dragCard(page, b.key, `board-column-${targetCol}`),
  ]);
  const choice = page.getByTestId(`status-choice-${targetStatus}`);
  if (await choice.isVisible().catch(() => false)) await choice.click();
  const patchRes = await patchReq.response();
  if (!patchRes || patchRes.status() !== 422) {
    throw new Error(`intercepted PATCH returned ${patchRes?.status()}: ${await patchRes?.text()}`);
  }
  await expect(page.getByTestId('board-toast')).toContainText('工作流规则拒绝该状态流转', { timeout: 10_000 });
  await page.unroute(`**/api/v1/work-items/${b.id}/status`);
  await page.reload();
  await expect(page.getByTestId('board-mode-backlog')).toBeVisible();
  expect(await columnOf(b.key)).toBe(beforeCol); // rebound to original column

  // -- Swimlane by assignee shows the lane label.
  await page.getByTestId('swimlane-select').selectOption('assignee');
  await expect(page.getByTestId('board-column-todo').getByText('e2e-admin').first()).toBeVisible();

  // -- Label quick filter.
  await page.getByTestId('swimlane-select').selectOption('none');
  await page.getByTestId('filter-label').selectOption('e2e标签');
  await expect(page.getByTestId(`board-card-${tagged.key}`)).toBeVisible();
  expect(await cardKeysIn(page, 'todo')).toEqual([tagged.key]);
  await page.getByTestId('filter-label').selectOption('all');
});

test('board: 500 cards stay interactive (first render + drag latency)', async ({ page, request }) => {
  test.setTimeout(240_000);
  const token = await loginViaApi(request);
  const api = await makeApi(request, token);
  const suffix = Date.now().toString(36).toUpperCase();
  const project = await api('POST', '/api/v1/projects', {
    name: `E2E 大看板 ${suffix}`,
    key: `EB${suffix}`,
  });

  // Seed through serial governed batches: this SQLite stack has one writer.
  // The first two requests keep the drag targets and keys deterministic.
  const first = await api('POST', '/api/v1/work-items', {
    title: '批量事项 1', project_id: project.id,
  });
  const second = await api('POST', '/api/v1/work-items', {
    title: '批量事项 2', project_id: project.id,
  });
  const total = 500;
  for (let offset = 2; offset < total; offset += 50) {
    const count = Math.min(50, total - offset);
    const batch = await api('POST', '/api/v1/work-items/bulk', {
      project_id: project.id,
      create: Array.from({ length: count }, (_, index) => ({ title: `批量事项 ${offset + index + 1}` })),
    });
    expect(batch.errors).toEqual([]);
    expect(batch.created).toHaveLength(count);
  }

  const t0 = Date.now();
  await openBoard(page, token, project.key);
  await page.getByTestId(`board-card-${first.key}`).waitFor({ state: 'visible', timeout: 60_000 });
  const openMs = Date.now() - t0;
  const perfBadge = await page.getByTestId('board-perf').innerText();
  test.info().annotations.push({ type: '500-card board open (ms)', description: String(openMs) });
  test.info().annotations.push({ type: 'board-perf badge', description: perfBadge });
  expect(openMs).toBeLessThan(15_000);

  // Drag latency with 500 cards on the board.
  const dragStart = Date.now();
  await dragCard(page, second.key, `board-card-${first.key}`);
  const dragMs = Date.now() - dragStart;
  test.info().annotations.push({ type: '500-card in-column drag (ms)', description: String(dragMs) });
  expect(dragMs).toBeLessThan(10_000);
  const keys = await cardKeysIn(page, 'todo');
  expect(keys.indexOf(second.key)).toBeLessThan(keys.indexOf(first.key));
});
