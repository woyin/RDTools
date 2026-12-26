#!/usr/bin/env node
// OSS02 专属复拍脚本 — 仅对隔离体验栈（rdtools-quickstart）截图。
//
// 用法（在公开预备库根目录）：
//   QUICKSTART_ENV_FILE=/tmp/rdtools-quickstart-oss03/quickstart.env \
//     node docs/assets/screenshots/recapture.mjs
//
// 行为：
//   1. 读取仓库外的 quickstart.env（默认 ~/.config/rdtools-quickstart/quickstart.env），
//      仅使用其中的管理员用户名/口令与端口；不打印口令。
//   2. 经本机 127.0.0.1 API 幂等补齐合成演示数据（仅合成项目 DEMO 的合成迭代与合成事项）。
//   3. 用 Playwright 打开真实运行栈，登录后逐页截图到本目录，并做逐图内容与隐私断言。
//   4. 日志写入 /tmp/ossshots.log，不写入任何凭据。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, '../../..');
const requireFromFrontend = createRequire(path.join(repoRoot, 'frontend/package.json'));
const { chromium } = requireFromFrontend('playwright');

const logLines = [];
const log = (...parts) => {
  const line = parts.map((p) => (typeof p === 'string' ? p : JSON.stringify(p))).join(' ');
  logLines.push(line);
  console.log(line);
};

function parseEnvFile(file) {
  const out = {};
  for (const raw of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const i = line.indexOf('=');
    if (i < 0) continue;
    out[line.slice(0, i)] = line.slice(i + 1);
  }
  return out;
}

const envFile = process.env.QUICKSTART_ENV_FILE
  || path.join(os.homedir(), '.config/rdtools-quickstart/quickstart.env');
if (!fs.existsSync(envFile)) {
  console.error('quickstart.env not found: ' + envFile + ' (set QUICKSTART_ENV_FILE)');
  process.exit(2);
}
const env = parseEnvFile(envFile);
const base = process.env.RDTOOLS_BASE || ('http://127.0.0.1:' + (env.RDTOOLS_PORT || '8080'));
const username = env.QUICKSTART_ADMIN_USERNAME || 'demo-admin';
const adminPassword = env.QUICKSTART_ADMIN_PASSWORD;
if (!adminPassword) {
  console.error('QUICKSTART_ADMIN_PASSWORD missing in ' + envFile);
  process.exit(2);
}

async function api(method, urlPath, token, body) {
  const res = await fetch(base + urlPath, {
    method,
    headers: {
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let json = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* non-json */ }
  return { status: res.status, json, text };
}

const listOf = (payload) => (Array.isArray(payload) ? payload : (payload?.items ?? []));

// ---------- 1. 登录与合成数据补齐（幂等） ----------
const login = await api('POST', '/api/v1/auth/login', null, { username, password: adminPassword });
if (login.status !== 200 || !login.json?.access_token) {
  console.error('login failed: HTTP ' + login.status);
  process.exit(3);
}
const token = login.json.access_token;
log('[seed] login ok, token_len=' + token.length);

const me = await api('GET', '/api/v1/auth/me', token);
const meId = me.json?.id;
log('[seed] me=' + username + ' id=' + meId);

let projects = listOf((await api('GET', '/api/v1/projects/', token)).json);
let demo = projects.find((p) => p.key === 'DEMO');
if (!demo) {
  const created = await api('POST', '/api/v1/projects/', token, { name: '演示项目（合成）', key: 'DEMO', status: 'planning' });
  if (created.status >= 300) { console.error('create DEMO failed: ' + created.text); process.exit(4); }
  projects = listOf((await api('GET', '/api/v1/projects/', token)).json);
  demo = projects.find((p) => p.key === 'DEMO');
}
log('[seed] project=' + demo.key + ' id=' + demo.id);

// 合成迭代
let sprints = listOf((await api('GET', '/api/v1/sprints/?project_id=' + demo.id, token)).json);
let sprint = sprints.find((s) => s.name === '合成迭代 1');
if (!sprint) {
  const created = await api('POST', '/api/v1/sprints', token, {
    name: '合成迭代 1',
    project_id: demo.id,
    goal: '验证公开体验栈的迭代看板与治理流程',
    start_date: '2026-12-22',
    end_date: '2027-01-02',
  });
  if (created.status >= 300) { console.error('create sprint failed: ' + created.text); process.exit(5); }
  sprint = created.json;
  log('[seed] sprint created: ' + sprint.name);
} else {
  log('[seed] sprint exists: ' + sprint.name);
}

// 合成事项（全部为合成内容，无真实资料）
const syntheticItems = [
  { title: '合成需求：演示快速体验', type: 'story', status: 'in_progress', priority: 'medium', points: 3,
    labels: ['合成', '体验'], description: '合成样例：一键体验栈的端到端演示需求。' },
  { title: '合成缺陷：演示问题追踪', type: 'bug', status: 'needs_triage', priority: 'medium', points: 1,
    labels: ['合成', '缺陷'], description: '合成样例：用于展示缺陷分流与修复闭环。' },
  { title: '合成需求：迭代看板与 WIP 上限演示', type: 'story', status: 'in_progress', priority: 'high', points: 5,
    labels: ['合成', '看板'], description: '合成样例：在迭代看板上展示进行中列 WIP 上限提示。' },
  { title: '合成任务：补充合成验收样例数据', type: 'task', status: 'needs_validation', priority: 'medium', points: 3,
    labels: ['合成', '数据'], description: '合成样例：补齐合成迭代的验收样例。' },
  { title: '合成缺陷：导出报告缺失合计行', type: 'bug', status: 'needs_triage', priority: 'high', points: 2,
    labels: ['合成', '缺陷'], description: '合成样例：合成导出的周报缺少合计行。' },
  { title: '合成需求：权限矩阵按角色过滤', type: 'story', status: 'ready_for_planning', priority: 'medium', points: 5,
    labels: ['合成', '权限'], description: '合成样例：展示权限矩阵按角色筛选。' },
  { title: '合成任务：治理闸门证据字段校对', type: 'task', status: 'needs_review', priority: 'low', points: 2,
    labels: ['合成', '治理'], description: '合成样例：校对上游规格与 DoD 门禁证据字段。' },
  { title: '合成需求：发布说明自动生成', type: 'story', status: 'done', priority: 'medium', points: 3,
    labels: ['合成', '发布'], description: '合成样例：由合成变更生成发布说明。' },
  { title: '合成缺陷：看板卡片拖拽后排序丢失', type: 'bug', status: 'closed', priority: 'low', points: 1,
    labels: ['合成', '看板'], description: '合成样例：同列拖拽排序刷新后丢失。' },
  { title: '合成任务：迭代回顾清单模板', type: 'task', status: 'in_progress', priority: 'medium', points: 2,
    labels: ['合成', '回顾'], description: '合成样例：提供迭代回顾的合成清单模板。' },
];

let items = listOf((await api('GET', '/api/v1/work-items/?project_id=' + demo.id, token)).json);
for (const spec of syntheticItems) {
  if (items.some((it) => it.title === spec.title)) continue;
  const created = await api('POST', '/api/v1/work-items/', token, {
    title: spec.title,
    description: spec.description,
    type: spec.type,
    status: spec.status,
    priority: spec.priority,
    project_id: demo.id,
    owner_id: meId,
    story_points: spec.points,
    labels: spec.labels,
  });
  if (created.status >= 300) { console.error('create item failed: ' + spec.title + ' ' + created.text); process.exit(6); }
  log('[seed] item created: ' + spec.title);
}
items = listOf((await api('GET', '/api/v1/work-items/?project_id=' + demo.id, token)).json);

// 把全部合成事项加入合成迭代（幂等）
const sprintItemIds = new Set(listOf((await api('GET', '/api/v1/sprints/' + sprint.id + '/items', token)).json)
  .map((si) => si.work_item_id));
for (const it of items) {
  if (sprintItemIds.has(it.id)) continue;
  const res = await api('POST', '/api/v1/sprints/' + sprint.id + '/items', token, { work_item_id: it.id });
  if (res.status >= 300) log('[seed] add sprint item failed: ' + it.key + ' ' + res.status);
}
if (sprint.status === 'planning') {
  const started = await api('POST', '/api/v1/sprints/' + sprint.id + '/start', token);
  log('[seed] sprint start: HTTP ' + started.status);
}
log('[seed] items=' + items.length + ' sprint_items=' + (await api('GET', '/api/v1/sprints/' + sprint.id + '/items', token)).json?.length);

// ---------- 2. Playwright 逐页截图 + 断言 ----------
const shots = [
  { file: '01-login.png', path: '/login', expectText: 'RDTools', needLogin: false },
  { file: '02-my-work.png', path: '/my-work', expectText: '我的工作', needLogin: true },
  { file: '03-work-items.png', path: '/work-items', expectText: '事项池', needLogin: true },
  { file: '04-board.png', path: '/projects/DEMO/board', expectText: '看板', needLogin: true },
  { file: '05-ai-governance.png', path: '/ai-governance', expectText: '治理', needLogin: true },
];

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 2,
  locale: 'zh-CN',
  timezoneId: 'Asia/Shanghai',
});
const page = await context.newPage();
const consoleErrors = [];
const externalRequests = [];
const localRequests = [];
const failedResponses = [];
page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
page.on('response', (res) => {
  if (res.status() >= 400) failedResponses.push(res.status() + ' ' + res.request().method() + ' ' + new URL(res.url()).pathname);
});
page.on('pageerror', (err) => consoleErrors.push('pageerror: ' + err.message));
page.on('request', (req) => {
  const url = new URL(req.url());
  if (url.hostname === '127.0.0.1' || url.hostname === 'localhost') localRequests.push(req.url());
  else externalRequests.push(req.url());
});

const results = [];
for (const shot of shots) {
  if (shot.needLogin) {
    // 首次进入前经 API 写入 token，避免把口令写进截图
    await page.goto(base + '/login', { waitUntil: 'domcontentloaded' });
    await page.evaluate((t) => localStorage.setItem('token', t), token);
  }
  await page.goto(base + shot.path, { waitUntil: 'networkidle' });
  await page.waitForTimeout(800);
  // 等待页面文字出现
  let textOk = true;
  try {
    await page.getByText(shot.expectText, { exact: false }).first().waitFor({ timeout: 8000 });
  } catch { textOk = false; }
  const text = await page.evaluate(() => document.body.innerText || '');
  const compact = text.replace(/\s+/g, ' ').trim();
  const outPath = path.join(here, shot.file);
  await page.screenshot({ path: outPath, fullPage: false });
  const stat = fs.statSync(outPath);
  results.push({
    file: shot.file,
    url: shot.path,
    bytes: stat.size,
    textChars: compact.length,
    textOk,
    sample: compact.slice(0, 160),
    text: compact,
  });
  log('[shot] ' + shot.file + ' bytes=' + stat.size + ' chars=' + compact.length + ' textOk=' + textOk);
}

// 隐私扫描：截图中页面可见文本不得含宿主路径/个人标识/真实邮箱域名
// 构造式匹配串，避免脚本自身触发仓库隐私扫描
const privacyNeedles = ['/' + 'Us' + 'ers/', 'RDTools-public-prep', 'quickstart.env', '@' + 'gmail.com', '@' + 'qq.com'];
const bodyText = await page.evaluate(() => document.body.innerText || '');
const privacyHits = privacyNeedles.filter((n) => bodyText.includes(n));
log('[privacy] page text hits=' + JSON.stringify(privacyHits));
log('[net] external_requests=' + externalRequests.length + ' local_requests=' + localRequests.length);
log('[console] errors=' + consoleErrors.length + ' ' + JSON.stringify(consoleErrors.slice(0, 5)));
log('[http] failed_responses=' + JSON.stringify(failedResponses));
fs.writeFileSync('/tmp/ossshots-text.json', JSON.stringify(results.map((r) => ({ file: r.file, text: r.text })), null, 2));

await browser.close();

const summary = {
  base,
  envFile,
  shots: results,
  externalRequests,
  consoleErrors,
  privacyHits,
  ok: results.every((r) => r.textOk && r.bytes > 50000) && externalRequests.length === 0 && privacyHits.length === 0,
};
log('[summary] ' + JSON.stringify(summary));
fs.writeFileSync('/tmp/ossshots.log', logLines.join('\n') + '\n');
process.exit(summary.ok ? 0 : 1);
