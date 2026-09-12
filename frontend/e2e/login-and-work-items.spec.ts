/** O01 acceptance: minimal login -> work item read against the real stack. */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi, seededAdmin } from './fixtures/auth';

test('admin logs in and reads the seeded work item', async ({ page, request }) => {
  // Login through the real backend API (fixed-config isolated stack).
  const token = await loginViaApi(request);
  expect(token).toBeTruthy();

  await page.goto('/login');
  await page.getByPlaceholder(/用户名|用户名或邮箱|username/i).fill(seededAdmin().username);
  await page.getByPlaceholder(/密码|password/i).fill(seededAdmin().password);
  await page.getByRole('button', { name: '登录', exact: true }).click();

  // Bind the browser session to the seeded project context, then open the
  // work item pool and confirm the seeded item from the isolated DB.
  const projectsResponse = await request.get(`${backendBaseUrl()}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  const projects = await projectsResponse.json();
  const seededProject = projects.find(
    (project: { name: string }) => project.name === 'E2E Project',
  );
  expect(seededProject).toBeTruthy();

  await page.goto('/');
  await page.evaluate((projectId) => {
    localStorage.setItem('selectedProjectId', projectId);
  }, String(seededProject.id));

  await page.goto('/work-items');
  await expect(page.getByText('E2E 主链事项').first()).toBeVisible({ timeout: 15_000 });
});
