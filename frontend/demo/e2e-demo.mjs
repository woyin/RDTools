#!/usr/bin/env node
/**
 * OSS08 演示站点浏览器验收（专属测试）。
 * 用法：node frontend/demo/e2e-demo.mjs [distDir]
 * - 使用本机 Playwright Chromium，启动临时静态服务器，把 distDir 挂载到 /RDTools/demo/
 * - 断言：0 外部请求、0 控制台错误、过滤/编辑/拖拽/持久化/重置/深链/CSP 拦截
 * - 截图落盘 /tmp/oss08-demo-shots/（不入库）
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const demoDir = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(demoDir, '..');
const distDir = path.resolve(process.argv[2] || process.env.DEMO_OUT || path.join(frontendDir, 'dist-demo'));
const shotsDir = '/tmp/oss08-demo-shots';

const { chromium } = await import('playwright');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
};

function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const url = new URL(req.url, 'http://127.0.0.1');
      const prefix = '/RDTools/demo/';
      if (!url.pathname.startsWith(prefix)) {
        res.writeHead(404);
        res.end('not found');
        return;
      }
      let rel = url.pathname.slice(prefix.length);
      if (rel === '' || rel.endsWith('/')) rel += 'index.html';
      const filePath = path.join(distDir, decodeURIComponent(rel));
      if (!filePath.startsWith(distDir) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404);
        res.end('not found');
        return;
      }
      res.writeHead(200, { 'Content-Type': MIME[path.extname(filePath)] || 'application/octet-stream' });
      fs.createReadStream(filePath).pipe(res);
    });
    server.listen(0, '127.0.0.1', () => resolve(server));
  });
}

const results = [];
function check(name, ok, detail = '') {
  results.push({ name, ok: Boolean(ok), detail });
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' :: ' + detail : ''));
}

fs.mkdirSync(shotsDir, { recursive: true });
const server = await startServer();
const port = server.address().port;
const base = 'http://127.0.0.1:' + port + '/RDTools/demo/';
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 960 } });
const page = await context.newPage();

const external = [];
const consoleErrors = [];
const pageErrors = [];
page.on('request', (req) => {
  const u = req.url();
  if (!u.startsWith('http://127.0.0.1:' + port + '/RDTools/demo/')) external.push(u);
});
page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
page.on('pageerror', (err) => pageErrors.push(String(err)));

try {
  // 1. 首屏
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.waitForSelector('text=公开演示模式');
  check('首屏加载：公开演示模式横幅', await page.locator('text=公开演示模式').count() > 0);
  check('首屏加载：项目概览标题', await page.locator('h2', { hasText: '项目概览' }).count() > 0);
  check('首屏无登录跳转', !page.url().includes('login'), page.url());
  await page.screenshot({ path: path.join(shotsDir, '01-overview.png') });

  // 2. 看板：过滤 + 按钮流转 + 刷新持久化
  await page.click('a[href="#/board"]');
  await page.waitForSelector('[data-testid="board-card-DEMO-1"]');
  await page.fill('[data-testid="board-filter-keyword"]', 'DEMO-4');
  const countText = await page.locator('[data-testid="board-filter-count"]').innerText();
  check('看板关键词过滤', countText.includes('匹配 1 / 10'), countText);
  await page.fill('[data-testid="board-filter-keyword"]', '');
  const beforeCard = await page.locator('[data-testid="board-column-todo"] [data-testid="board-card-DEMO-8"]').count();
  await page.click('[data-testid="move-right-DEMO-8"]');
  const afterCard = await page.locator('[data-testid="board-column-in_progress"] [data-testid="board-card-DEMO-8"]').count();
  check('看板状态流转（下一状态按钮）', beforeCard === 1 && afterCard === 1, 'before=' + beforeCard + ' after=' + afterCard);
  await page.screenshot({ path: path.join(shotsDir, '02-board.png') });
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="board-card-DEMO-8"]');
  const persisted = await page.locator('[data-testid="board-column-in_progress"] [data-testid="board-card-DEMO-8"]').count();
  check('看板状态刷新后持久化', persisted === 1);
  await page.dragAndDrop('[data-testid="board-card-DEMO-8"]', '[data-testid="board-column-review"]');
  const dragged = await page.locator('[data-testid="board-column-review"] [data-testid="board-card-DEMO-8"]').count();
  check('看板拖拽跨列流转', dragged === 1, 'dragged=' + dragged);
  await page.reload({ waitUntil: 'networkidle' });
  const draggedPersisted = await page.locator('[data-testid="board-column-review"] [data-testid="board-card-DEMO-8"]').count();
  check('看板拖拽结果刷新后持久化', draggedPersisted === 1);

  // 3. 事项详情：编辑标题 + 验收勾选 + 持久化
  await page.goto(base + '#/work-items', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="list-item-link-DEMO-5"]');
  await page.click('[data-testid="list-item-link-DEMO-5"]');
  await page.waitForSelector('[data-testid="detail-title-input"]');
  const newTitle = 'AI 建议采纳率看板（演示已编辑）';
  await page.fill('[data-testid="detail-title-input"]', newTitle);
  await page.locator('[data-testid="detail-title-input"]').blur();
  await page.click('[data-testid="acceptance-toggle-a11"]');
  await page.fill('[data-testid="detail-description-input"]', '## 编辑后的合成描述\n\n- 支持实时预览');
  await page.click('[data-testid="detail-description-save"]');
  await page.waitForSelector('[data-testid="detail-saved-flash"]');
  await page.screenshot({ path: path.join(shotsDir, '03-detail.png'), fullPage: false });
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="detail-title-input"]');
  const titleVal = await page.inputValue('[data-testid="detail-title-input"]');
  const accChecked = await page.locator('[data-testid="acceptance-toggle-a11"]').isChecked();
  const previewText = await page.locator('.markdown-view').innerText();
  check('详情标题编辑持久化', titleVal === newTitle, titleVal);
  check('详情验收勾选持久化', accChecked === true);
  check('详情 Markdown 预览', previewText.includes('编辑后的合成描述'), previewText.slice(0, 40));

  // 4. 验收追溯：状态过滤 + 勾选联动
  await page.goto(base + '#/traceability', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="trace-row-DEMO-4"]');
  await page.click('[data-testid="trace-expand-DEMO-4"]');
  await page.waitForSelector('[data-testid="trace-acc-a8"]');
  await page.click('[data-testid="trace-acc-a8"]');
  await page.selectOption('[data-testid="trace-ev-e6"]', 'verified');
  await page.selectOption('[data-testid="trace-filter-status"]', 'traceable');
  const traceCount = await page.locator('[data-testid="trace-filter-count"]').innerText();
  check('验收追溯状态过滤', /匹配 \d+ \/ 6 条/.test(traceCount), traceCount);
  await page.screenshot({ path: path.join(shotsDir, '04-traceability.png') });

  // 5. AI 效能：复核结论编辑 + 过滤 + 持久化
  await page.goto(base + '#/ai-efficiency', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="ai-review-ai4"]');
  await page.selectOption('[data-testid="ai-review-ai4"]', 'accepted');
  await page.selectOption('[data-testid="ai-filter-kind"]', '缺陷根因分析');
  const aiCount = await page.locator('[data-testid="ai-filter-count"]').innerText();
  check('AI 效能类型过滤', aiCount.includes('匹配 2 / 8'), aiCount);
  await page.screenshot({ path: path.join(shotsDir, '05-ai.png') });
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="ai-review-ai4"]');
  const reviewVal = await page.inputValue('[data-testid="ai-review-ai4"]');
  check('AI 复核结论持久化', reviewVal === 'accepted', reviewVal);

  // 6. 报告：切换迭代 + 摘要实时生成
  await page.goto(base + '#/reports', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="report-sprint-select"]');
  await page.selectOption('[data-testid="report-sprint-select"]', 's1');
  const summary1 = await page.locator('.markdown-view').innerText();
  await page.selectOption('[data-testid="report-sprint-select"]', 's2');
  const summary2 = await page.locator('.markdown-view').innerText();
  check('报告切换迭代摘要变化', summary1.includes('迭代 1') && summary2.includes('迭代 2'));
  check('报告含合成声明', summary2.includes('未调用真实 AI') && summary2.includes('合成'));
  await page.screenshot({ path: path.join(shotsDir, '06-reports.png'), fullPage: true });

  const consoleErrorsBeforeCsp = consoleErrors.length;

  // 7. CSP 阻断真实接口请求
  const fetchBlocked = await page.evaluate(async () => {
    try {
      await fetch('/api/v1/work-items');
      return false;
    } catch {
      return true;
    }
  });
  check('CSP connect-src none 阻断 /api/v1 请求', fetchBlocked === true);

  // 8. 深链刷新
  await page.goto(base + '#/work-items', { waitUntil: 'networkidle' });
  check('深链 #/work-items 渲染', await page.locator('h2', { hasText: '事项池' }).count() > 0);
  await page.goto(base + '#/work-items/w4', { waitUntil: 'networkidle' });
  check('深链 #/work-items/w4 渲染', await page.inputValue('[data-testid="detail-title-input"]').then((v) => v.includes('验收证据追溯矩阵')));

  // 9. 重置：恢复初始快照
  await page.click('[data-testid="reset-demo"]');
  await page.goto(base + '#/work-items', { waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="list-item-link-DEMO-5"]');
  const resetTitle = await page.locator('[data-testid="list-item-link-DEMO-5"]').innerText();
  check('重置后标题恢复初始', resetTitle === 'AI 建议采纳率看板', resetTitle);
  await page.click('[data-testid="reset-demo"]');
  const storageAfterReset = await page.evaluate(() => window.localStorage.getItem('rdtools-demo:v1'));
  check('重置清除命名空间后写入初始快照', storageAfterReset !== null && !storageAfterReset.includes('演示已编辑'));
  await page.screenshot({ path: path.join(shotsDir, '07-after-reset.png') });

  // 10. 回归（W4）：新建事项 → 详情 → 重置，路由自动回到有效页面（不停留在失效详情）
  await page.goto(base + '#/work-items', { waitUntil: 'networkidle' });
  await page.click('[data-testid="toggle-create-item"]');
  await page.fill('[data-testid="create-item-title"]', '回归合成事项（重置路由）');
  await page.click('[data-testid="create-item-submit"]');
  await page.waitForSelector('[data-testid="list-item-link-DEMO-11"]');
  await page.click('[data-testid="list-item-link-DEMO-11"]');
  await page.waitForSelector('[data-testid="detail-title-input"]');
  const newItemUrl = page.url();
  await page.fill('[data-testid="detail-title-input"]', '回归合成事项（已编辑）');
  await page.locator('[data-testid="detail-title-input"]').blur();
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="detail-title-input"]');
  const editedPersisted = await page.inputValue('[data-testid="detail-title-input"]');
  check('回归：新建事项编辑后刷新持久化', editedPersisted === '回归合成事项（已编辑）', editedPersisted);
  await page.click('[data-testid="reset-demo"]');
  await page.waitForTimeout(150);
  check('回归：详情页重置后离开失效路由', !page.url().includes('/work-items/w-') && page.url() !== newItemUrl, page.url());
  check('回归：重置后显示事项池列表而非未找到事项', await page.locator('h2', { hasText: '事项池' }).count() > 0 && (await page.locator('text=未找到该演示事项').count()) === 0);
  check('回归：重置后新建事项已移除', (await page.locator('[data-testid="list-item-link-DEMO-11"]').count()) === 0);
  const savedAfterReset = await page.locator('text=当前为初始合成快照（尚未修改）').count();
  const storageAfterReset2 = await page.evaluate(() => window.localStorage.getItem('rdtools-demo:v1'));
  check('回归：重置后保存状态回到初始快照', savedAfterReset > 0 && storageAfterReset2 !== null && JSON.parse(storageAfterReset2).savedAt === null, String(storageAfterReset2).slice(0, 80));
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('[data-testid="list-item-link-DEMO-1"]');
  const afterResetReloadCount = await page.locator('[data-testid^="list-item-link-"]').count();
  check('回归：重置后刷新仍为初始 10 条', afterResetReloadCount === 10, 'count=' + afterResetReloadCount);
  await page.click('[data-testid="reset-demo"]');
  await page.waitForTimeout(100);
  const storageAfterSecondReset = await page.evaluate(() => window.localStorage.getItem('rdtools-demo:v1'));
  check('回归：连续重置结果一致', storageAfterSecondReset === storageAfterReset2);

  // 11. 回归（W2）：多宽度无横向溢出（概览页及全部路由）
  const widthRoutes = ['#/', '#/board', '#/work-items', '#/work-items/w1', '#/traceability', '#/ai-efficiency', '#/reports'];
  const overflow = [];
  for (const width of [320, 360, 375, 390, 414, 430, 768, 1024, 1440]) {
    const wctx = await browser.newContext({ viewport: { width, height: 800 } });
    const wpage = await wctx.newPage();
    for (const route of widthRoutes) {
      await wpage.goto(base + route, { waitUntil: 'networkidle' });
      await wpage.waitForTimeout(60);
      const m = await wpage.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      if (m.sw > m.cw) overflow.push(width + ' ' + route + ' ' + m.sw + '>' + m.cw);
    }
    await wctx.close();
  }
  check('回归：320-1440 全宽度 7 路由无横向溢出', overflow.length === 0, overflow.slice(0, 6).join(' | '));

  // 11b. W5：移动端主要操作触控目标 >= 44px（桌面密度不变）
  for (const touchWidth of [320, 390]) {
    const mctx = await browser.newContext({ viewport: { width: touchWidth, height: 844 }, hasTouch: true, isMobile: true });
    const mp = await mctx.newPage();
    const small = [];
    const collect = async (label) => {
      const bad = await mp.evaluate(() => {
        const sels = [
          'button', 'select', 'input:not([type="checkbox"]):not([type="radio"])',
          'nav[aria-label="演示导航"] a', 'table a', 'a[data-testid^="list-item-link-"]', '.demo-check-label',
        ];
        const out = [];
        for (const el of document.querySelectorAll(sels.join(','))) {
          const r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) continue;
          if (r.width < 43.5 || r.height < 43.5) {
            out.push((el.getAttribute('data-testid') || el.tagName + ':' + (el.textContent || '').trim().slice(0, 12)) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
          }
        }
        return out;
      });
      for (const b of bad) small.push(label + ' ' + b);
    };
    for (const route of ['#/', '#/board', '#/work-items', '#/work-items/w1', '#/traceability', '#/ai-efficiency', '#/reports']) {
      await mp.goto(base + route, { waitUntil: 'networkidle' });
      await mp.waitForTimeout(60);
      if (route === '#/traceability') await mp.click('[data-testid="trace-expand-DEMO-4"]');
      await collect(route);
    }
    check('W5 移动端 ' + touchWidth + 'px 主要操作触控目标 >=44px', small.length === 0, small.slice(0, 6).join(' | '));
    await mctx.close();
  }
  {
    const mctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    const mp = await mctx.newPage();

    // 移动端点击交互：导航、看板流转按钮、过滤清空、验收勾选、重置
    await mp.goto(base + '#/', { waitUntil: 'networkidle' });
    await mp.click('nav[aria-label="演示导航"] a[href="#/board"]');
    await mp.waitForSelector('[data-testid="board-card-DEMO-8"]');
    check('W5 移动端导航点击跳转看板', mp.url().includes('#/board'), mp.url());
    await mp.click('[data-testid="move-right-DEMO-8"]');
    const movedMobile = await mp.locator('[data-testid="board-column-in_progress"] [data-testid="board-card-DEMO-8"]').count();
    check('W5 移动端看板状态按钮可点击', movedMobile === 1, 'moved=' + movedMobile);
    await mp.fill('[data-testid="board-filter-keyword"]', 'DEMO-4');
    await mp.click('[data-testid="board-filter-clear"]');
    const clearedMobile = await mp.locator('[data-testid="board-filter-count"]').innerText();
    check('W5 移动端清空过滤可点击', clearedMobile.includes('匹配 10 / 10'), clearedMobile);
    await mp.goto(base + '#/work-items/w5', { waitUntil: 'networkidle' });
    await mp.waitForSelector('[data-testid="acceptance-toggle-a11"]');
    const beforeToggle = await mp.locator('[data-testid="acceptance-toggle-a11"]').isChecked();
    await mp.locator('label.demo-check-label', { has: mp.locator('[data-testid="acceptance-toggle-a11"]') }).click();
    const afterToggle = await mp.locator('[data-testid="acceptance-toggle-a11"]').isChecked();
    check('W5 移动端验收勾选标签可点击', beforeToggle !== afterToggle, beforeToggle + '->' + afterToggle);
    await mp.click('[data-testid="reset-demo"]');
    check('W5 移动端重置按钮可点击', (await mp.locator('text=当前为初始合成快照（尚未修改）').count()) > 0);
    await mctx.close();

    // 桌面密度保持：1440 下重置/导航仍为紧凑尺寸（<44px）
    const dctx = await browser.newContext({ viewport: { width: 1440, height: 960 } });
    const dp = await dctx.newPage();
    await dp.goto(base + '#/', { waitUntil: 'networkidle' });
    await dp.waitForSelector('[data-testid="reset-demo"]');
    const desktop = await dp.evaluate(() => {
      const r = document.querySelector('[data-testid="reset-demo"]').getBoundingClientRect();
      const n = document.querySelector('nav[aria-label="演示导航"] a').getBoundingClientRect();
      return { reset: Math.round(r.height), nav: Math.round(n.height) };
    });
    check('W5 桌面 1440px 密度不变（重置/导航 <44px）', desktop.reset < 44 && desktop.nav < 44, JSON.stringify(desktop));
    await dctx.close();
  }

  // 12. 外发与错误
  check('全程 0 个外部请求', external.length === 0, external.slice(0, 3).join(', '));
  check('全程 0 个控制台错误（不含 CSP 阻断测试自身日志）', consoleErrorsBeforeCsp === 0, consoleErrors.slice(0, consoleErrorsBeforeCsp).join(' | '));
  check('全程 0 个页面异常', pageErrors.length === 0, pageErrors.slice(0, 3).join(' | '));
} catch (err) {
  check('测试执行异常', false, String(err && err.stack ? err.stack : err));
} finally {
  await browser.close();
  server.close();
}

const failed = results.filter((r) => !r.ok);
console.log('---');
console.log('总计 ' + results.length + ' 项，通过 ' + (results.length - failed.length) + '，失败 ' + failed.length);
fs.writeFileSync('/tmp/oss08-demo-e2e.json', JSON.stringify({ results, external, consoleErrors, pageErrors }, null, 2));
process.exit(failed.length ? 1 : 0);
