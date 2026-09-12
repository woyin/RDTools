/** Auth + navigation fixtures: log in through the real API with the seeded
 * admin identity, then drive the app as that user in the browser. */
import { APIRequestContext, Page } from '@playwright/test';

export function backendBaseUrl(): string {
  const port = process.env.E2E_BACKEND_PORT ?? '8000';
  return `http://127.0.0.1:${port}`;
}

export function seededAdmin(): { username: string; password: string } {
  return { username: 'e2e-admin', password: 'e2e-password' };
}

export async function loginViaApi(request: APIRequestContext): Promise<string> {
  const response = await request.post(`${backendBaseUrl()}/api/v1/auth/login`, {
    data: seededAdmin(),
  });
  if (!response.ok()) {
    throw new Error(`E2E login failed: ${response.status()}`);
  }
  const body = await response.json();
  return body.access_token as string;
}

/** Establish a session in the browser via the real login UI API path. */
export async function loginAsAdmin(page: Page, request: APIRequestContext): Promise<void> {
  const token = await loginViaApi(request);
  await page.goto('/');
  await page.evaluate((token) => {
    localStorage.setItem('token', token);
  }, token);
}
