/** O01 acceptance: minimal login -> work item read against the real stack.
 * Authentication goes through the real /auth/login endpoint; the issued
 * token bootstraps the browser session (rate-limit friendly for the
 * short E2E window). */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi, seededAdmin } from './fixtures/auth';

test('admin logs in and reads the seeded work item', async ({ page, request }) => {
  const token = await loginViaApi(request);
  expect(token).toBeTruthy();

  const projectsResponse = await request.get(`${backendBaseUrl()}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  const projects = await projectsResponse.json();
  const seededProject = projects.find(
    (project: { name: string }) => project.name === 'E2E Project',
  );
  expect(seededProject).toBeTruthy();

  await page.goto('/');
  await page.evaluate(
    ({ token, projectId }) => {
      localStorage.setItem('token', token);
      localStorage.setItem('selectedProjectId', projectId);
    },
    { token, projectId: String(seededProject.id) },
  );

  await page.goto('/work-items');
  await expect(page.getByText('E2E 主链事项').first()).toBeVisible({ timeout: 15_000 });
});
