/** Independent OIDC browser login E2E: real Chromium -> local IdP fixture ->
 * backend callback -> one-time handoff -> persistent bearer session. Run with
 * E2E_OIDC_IDP=1 so e2e-bootstrap starts its loopback identity provider. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl } from './fixtures/auth';

test.skip(!process.env.E2E_OIDC_IDP, '需要 E2E_OIDC_IDP=1 启动本地 OIDC 身份源夹具');

test('OIDC browser login establishes a persistent session through a one-time handoff', async ({ page, request }) => {
  const callbackUrls: string[] = [];
  const handoffBodies: string[] = [];
  const leakedTokenUrls: string[] = [];
  page.on('request', (req) => {
    const url = req.url();
    if (url.includes('/api/v1/auth/oauth/oidc/callback')) callbackUrls.push(url);
    if (url.includes('/api/v1/auth/oidc/handoff') && req.method() === 'POST') handoffBodies.push(req.postData() ?? '');
    if (url.includes('access_token=') || url.includes('id_token=') || /[?&#]eyJ/.test(url)) leakedTokenUrls.push(url);
  });
  page.on('response', (res) => {
    const location = res.headers()['location'];
    if (location && (location.includes('access_token') || location.includes('id_token') || location.includes('eyJ'))) {
      leakedTokenUrls.push(location);
    }
  });

  await page.goto('/login');
  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '使用企业账号登录（SSO）' }).click();

  await expect(page).toHaveURL(/\/$/, { timeout: 30_000 });
  await expect(page.getByText('OIDC E2E 用户')).toBeVisible({ timeout: 20_000 });

  const token = await page.evaluate(() => localStorage.getItem('token'));
  expect(token).toBeTruthy();
  // The one-time handoff code is consumed and stripped; no token reaches a URL.
  expect(page.url()).not.toContain('oidc_handoff');
  expect(leakedTokenUrls).toEqual([]);
  expect(callbackUrls.length).toBeGreaterThan(0);
  expect(callbackUrls[callbackUrls.length - 1]).not.toContain('access_token');
  expect(handoffBodies.length).toBeGreaterThan(0);

  // The session survives a full reload: /auth/me answers 200 with the stored token.
  const meResponse = page.waitForResponse((r) => r.url().includes('/api/v1/auth/me') && r.status() === 200);
  await page.reload();
  await expect(page.getByText('OIDC E2E 用户')).toBeVisible({ timeout: 20_000 });
  await meResponse;
  expect(await page.evaluate(() => localStorage.getItem('token'))).toBe(token);

  // Replaying the consumed handoff code is refused and issues no session.
  const handoff = JSON.parse(handoffBodies[0]) as { code?: string };
  expect(handoff.code).toBeTruthy();
  const replay = await request.post(`${backendBaseUrl()}/api/v1/auth/oidc/handoff`, {
    data: { code: handoff.code },
  });
  expect(replay.status()).toBe(401);
  expect(await replay.text()).not.toContain('access_token');

  // Replaying the consumed callback state is refused as well and keeps the
  // existing browser session untouched.
  const replayedCallback = await page.goto(callbackUrls[callbackUrls.length - 1]);
  expect(replayedCallback?.status()).toBe(401);
  expect(await page.evaluate(() => localStorage.getItem('token'))).toBe(token);
});
