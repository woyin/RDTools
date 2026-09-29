/** JR-B01 acceptance: the default navigation only exposes core modules and
 * direct visits to optional module routes show "模块未启用".
 *
 * The flag-on path (RDTOOLS_FEATURES__* restores nav + route) is covered by
 * backend tests/test_features.py and the vitest filterNavigation/FeatureGate
 * suites; Playwright here takes the default-navigation snapshot against the
 * shared seeded stack, per the task card. */
import { expect, test } from '@playwright/test';
import { loginViaApi } from './fixtures/auth';

const CORE_ITEMS = ['事项池', '计划', '发布', '知识', '项目', '审批中心'];
const HIDDEN_ITEMS = ['洞察', '追踪矩阵', '五问法', '代码'];

async function openApp(page, request) {
  const token = await loginViaApi(request);
  await page.goto('/');
  await page.evaluate((t) => {
    localStorage.setItem('token', t);
  }, token);
  await page.goto('/');
  await expect(page.locator('aside').getByText('RDTools', { exact: true })).toBeVisible({
    timeout: 15_000,
  });
}

test('default navigation shows only core modules', async ({ page, request }) => {
  await openApp(page, request);

  const sidebar = page.locator('aside');
  for (const name of CORE_ITEMS) {
    await expect(sidebar.getByText(name, { exact: true })).toBeVisible();
  }
  for (const name of HIDDEN_ITEMS) {
    await expect(sidebar.getByText(name, { exact: true })).toHaveCount(0);
  }
});

test('direct visits to hidden module URLs show the disabled page', async ({ page, request }) => {
  await openApp(page, request);

  await page.goto('/insights');
  await expect(page.getByText('模块未启用')).toBeVisible({ timeout: 15_000 });
});
