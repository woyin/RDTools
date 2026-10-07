/** 我的工作 (My Work) e2e — cross-project RQL grouping into five mutually
 * exclusive buckets (已逾期 / 本周到期 / 进行中 / 待开始 / 我报告的):
 * exact counts, unassigned-but-reported items, red overdue dates, and the
 * shared detail sidebar; plus the >50-items-per-group truncation behavior
 * (count shows API total, only 50 rows render, "查看全部" deep-links into the
 * work-item search page with the group's RQL). Seeded as a dedicated
 * non-admin user so other specs' items (owned by e2e-admin) cannot leak into
 * the counts. */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

async function makeApi(request: APIRequestContext, token: string) {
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

/** Local calendar day offset as YYYY-MM-DD (server compares date strings). */
function dayOffset(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

async function loginAs(page: Page, token: string, path: string): Promise<void> {
  await page.goto('/');
  await page.evaluate((t) => {
    localStorage.setItem('token', t);
  }, token);
  await page.goto(path);
}

test('我的工作跨项目分组展示并打开详情侧栏', async ({ page, request }) => {
  const adminToken = await loginViaApi(request);
  const admin = await makeApi(request, adminToken);
  const suffix = Date.now().toString(36);

  // 两个真人用户：me（页面身份）与 w2（他人）。e2e-admin 不出现在任何负责人/报告人字段中，
  // 因此此前其他 spec 产生的数据不会污染计数。
  const me = await admin('POST', '/api/v1/admin/users/', {
    username: `mw-me-${suffix}`,
    email: `mw-me-${suffix}@e2e.example.com`,
    password: 'MyWork#2026x',
    full_name: '我的工作E2E甲',
    role: 'developer',
    must_change_password: false,
  }) as { id: string };
  const w2 = await admin('POST', '/api/v1/admin/users/', {
    username: `mw-w2-${suffix}`,
    email: `mw-w2-${suffix}@e2e.example.com`,
    password: 'MyWork#2026x',
    full_name: '我的工作E2E乙',
    role: 'developer',
    must_change_password: false,
  }) as { id: string };

  const p1 = await admin('POST', '/api/v1/projects', { name: `我的工作项目甲 ${suffix}`, key: `MWA${suffix.slice(-6)}` }) as { id: string; key: string };
  const p2 = await admin('POST', '/api/v1/projects', { name: `我的工作项目乙 ${suffix}`, key: `MWB${suffix.slice(-6)}` }) as { id: string; key: string };
  // 负责人必须是项目成员；甲乙各自加入项目甲，me 加入项目乙。
  await admin('POST', `/api/v1/teams/projects/${p1.id}/members`, { user_id: me.id, role: 'member' });
  await admin('POST', `/api/v1/teams/projects/${p1.id}/members`, { user_id: w2.id, role: 'member' });
  await admin('POST', `/api/v1/teams/projects/${p2.id}/members`, { user_id: me.id, role: 'member' });

  const tokenMe = await (async () => {
    const res = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
      data: { username: `mw-me-${suffix}`, password: 'MyWork#2026x' },
    });
    return ((await res.json()) as { access_token: string }).access_token;
  })();
  const api = await makeApi(request, tokenMe);
  const tokenW2 = await (async () => {
    const res = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
      data: { username: `mw-w2-${suffix}`, password: 'MyWork#2026x' },
    });
    return ((await res.json()) as { access_token: string }).access_token;
  })();
  const apiW2 = await makeApi(request, tokenW2);

  type Item = { id: string; key: string; revision: number };
  const create = async (data: Record<string, unknown>): Promise<Item> =>
    api('POST', '/api/v1/work-items', { type: 'task', project_id: p1.id, ...data }) as Promise<Item>;

  const overdue = await create({ title: '已逾期甲', priority: 'high', owner_id: me.id, due_date: dayOffset(-1) });
  const overdueInProgress = await create({ title: '已逾期但进行中', owner_id: me.id, due_date: dayOffset(-2) });
  await api('PATCH', `/api/v1/work-items/${overdueInProgress.id}/status`, { status: 'in_progress', expected_revision: overdueInProgress.revision });
  await create({ title: '本周到期甲', owner_id: me.id, due_date: dayOffset(3) });
  const inProgress = await create({ title: '进行中无截止', owner_id: me.id });
  await api('PATCH', `/api/v1/work-items/${inProgress.id}/status`, { status: 'in_progress', expected_revision: inProgress.revision });
  await create({ title: '待开始甲', owner_id: me.id });
  await create({ title: '我报告的他人事项', owner_id: w2.id });
  await create({ title: '我报告的未分配事项' });
  const doneMine = await create({ title: '我负责但已完成', owner_id: me.id });
  await api('PATCH', `/api/v1/work-items/${doneMine.id}/status`, { status: 'closed', expected_revision: doneMine.revision });
  const foreign = await apiW2(
    'POST', '/api/v1/work-items', { title: '别人负责的事项', type: 'task', project_id: p1.id, owner_id: w2.id },
  ) as Item;
  await api('POST', '/api/v1/work-items', { title: '跨项目本周到期', type: 'task', project_id: p2.id, owner_id: me.id, due_date: dayOffset(5) });

  // 导航入口在最上方，且目标路由存在。
  await loginAs(page, tokenMe, '/my-work');
  const navLink = page.getByRole('link', { name: '我的工作' });
  await expect(navLink).toBeVisible();
  await expect(navLink).toHaveAttribute('href', '/my-work');

  // 精确计数：me 是全新用户，无其他 spec 的数据干扰。互斥 RQL 下各计数与
  // 旧行为一致：逾期组含"纯逾期+逾期但进行中"，进行中只含无截止的那条。
  await expect(page.getByTestId('my-work-page')).toBeVisible();
  await expect(page.getByTestId('group-count-overdue')).toHaveText('2');
  await expect(page.getByTestId('group-count-dueThisWeek')).toHaveText('2');
  await expect(page.getByTestId('group-count-inProgress')).toHaveText('1');
  await expect(page.getByTestId('group-count-todo')).toHaveText('1');
  await expect(page.getByTestId('group-count-reportedByMe')).toHaveText('2');

  // 分组成员：逾期组同时含"纯逾期"与"逾期但进行中"（首组优先去重）。
  const overdueGroup = page.getByTestId('group-overdue');
  await expect(overdueGroup.getByTestId(`my-work-row-${overdue.key}`)).toBeVisible();
  await expect(overdueGroup.getByTestId(`my-work-row-${overdueInProgress.key}`)).toBeVisible();
  // 已完成与他人在我项目里负责的事项不出现在任何分组。
  await expect(page.getByTestId(`my-work-row-${doneMine.key}`)).toHaveCount(0);
  await expect(page.getByTestId(`my-work-row-${foreign.key}`)).toHaveCount(0);

  // 逾期行的截止日期为红色。
  const overdueDate = overdueGroup.getByTestId(`my-work-row-${overdue.key}`).locator('span').last();
  await expect(overdueDate).toHaveClass(/text-red-600/);

  // 点击行打开共用详情侧栏。
  await overdueGroup.getByTestId(`my-work-row-${overdue.key}`).click();
  const detail = page.getByTestId('my-work-detail');
  await expect(detail).toBeVisible();
  await expect(detail.getByTestId('detail-title-input')).toHaveValue(/已逾期甲/);
});

test('组内超过 50 条：数量显示 total，只渲染 50 行，查看全部进入事项搜索页', async ({ page, request }) => {
  test.setTimeout(120_000);
  const adminToken = await loginViaApi(request);
  const admin = await makeApi(request, adminToken);
  const suffix = Date.now().toString(36);

  const me = await admin('POST', '/api/v1/admin/users/', {
    username: `mw50-me-${suffix}`,
    email: `mw50-me-${suffix}@e2e.example.com`,
    password: 'MyWork#2026x',
    full_name: '截断E2E甲',
    role: 'developer',
    must_change_password: false,
  }) as { id: string };
  const p1 = await admin('POST', '/api/v1/projects', { name: `截断项目甲 ${suffix}`, key: `MWC${suffix.slice(-6)}` }) as { id: string; key: string };
  await admin('POST', `/api/v1/teams/projects/${p1.id}/members`, { user_id: me.id, role: 'member' });

  const tokenMe = await (async () => {
    const res = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
      data: { username: `mw50-me-${suffix}`, password: 'MyWork#2026x' },
    });
    return ((await res.json()) as { access_token: string }).access_token;
  })();
  const api = await makeApi(request, tokenMe);

  // 55 个无截止、默认状态（待开始）的事项：RQL 不互斥依赖，全量落在一个组。
  const create = (i: number) =>
    api('POST', '/api/v1/work-items', { type: 'task', project_id: p1.id, title: `批量待开始 ${i}`, owner_id: me.id });
  for (let start = 1; start <= 55; start += 10) {
    await Promise.all(Array.from({ length: Math.min(10, 56 - start) }, (_, k) => create(start + k)));
  }

  await loginAs(page, tokenMe, '/my-work');
  await expect(page.getByTestId('my-work-page')).toBeVisible();

  // 数量以接口 total 为准（55），而不是已拉取的条数。
  await expect(page.getByTestId('group-count-todo')).toHaveText('55');

  // 组内最多渲染 50 行，超出时出现"共 N 条，查看全部"。
  const todoGroup = page.getByTestId('group-todo');
  await expect(todoGroup.locator('li')).toHaveCount(50);
  const more = page.getByTestId('group-more-todo');
  await expect(more).toHaveText('共 55 条，查看全部');

  // 点击后进入事项搜索页，携带该组 RQL 并已执行搜索。
  await more.click();
  await expect(page).toHaveURL(/\/work-items\?q=/);
  await expect(page.getByTestId('rql-input')).toHaveValue(/statusCategory = todo/);
  await expect(page.getByTestId('results-total')).toHaveText('共 55 条');
});
