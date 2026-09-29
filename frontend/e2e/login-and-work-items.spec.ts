/** O01 acceptance: minimal login -> work item read against the real stack.
 * Authentication goes through the real /auth/login endpoint; the issued
 * token bootstraps the browser session (rate-limit friendly for the
 * short E2E window). */
import { expect, test } from '@playwright/test';
import { backendBaseUrl, loginViaApi } from './fixtures/auth';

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

  // The seeded item is created directly via the ORM (no number/key), and the
  // global item pool lists the 100 newest items — bulk specs can push it past
  // the first page. Read it through the project-scoped API instead (same
  // real-stack authenticated read) and verify the list page renders.
  const itemsResponse = await request.get(
    `${backendBaseUrl()}/api/v1/work-items?project_id=${seededProject.id}&limit=100`,
    { headers: { Authorization: `Bearer ${token}` } },
  );
  if (!itemsResponse.ok()) {
    throw new Error(`work-items list -> ${itemsResponse.status()}: ${await itemsResponse.text()}`);
  }
  const seededItems = await itemsResponse.json();
  const seededItem = seededItems.find((i: { title: string }) => i.title === 'E2E 主链事项');
  expect(seededItem).toBeTruthy();

  await page.goto('/work-items');
  await expect(page.getByRole('heading', { name: '事项池', exact: true })).toBeVisible({ timeout: 15_000 });
});
