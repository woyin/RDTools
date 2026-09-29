/** O01: real-browser E2E against an isolated backend stack.
 *
 * The stack is provisioned by backend/scripts/e2e_bootstrap.py: a throwaway
 * SQLite database, fixed AI responses (ai.stub_responses), and seeded
 * admin/project/work items. Production configuration cannot enable the stub
 * (the safety validator refuses it), and the state dir is discarded per run.
 */
import { defineConfig } from '@playwright/test';

// The vite dev proxy targets http://localhost:8000, so the isolated
// backend must listen there for the browser's /api calls to reach it.
const BACKEND_PORT = process.env.E2E_BACKEND_PORT ?? '8000';
const FRONTEND_PORT = 3100;

export default defineConfig({
  testDir: './e2e',
  // The stack is a single shared seeded backend — run the chain serially.
  workers: 1,
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'e2e-report' }]],
  use: {
    baseURL: `http://127.0.0.1:${FRONTEND_PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  outputDir: 'e2e-artifacts',
  webServer: [
    {
      command: `cd ../backend && RDTOOLS_DISABLE_RATE_LIMITING=1 uv run --extra dev python scripts/e2e_bootstrap.py --state-dir "${process.env.E2E_STATE_DIR ?? '../frontend/e2e-state'}" --port ${BACKEND_PORT}`,
      url: `http://127.0.0.1:${BACKEND_PORT}/health/readiness`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `npx vite --host 127.0.0.1 --port ${FRONTEND_PORT} --strictPort`,
      url: `http://127.0.0.1:${FRONTEND_PORT}`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
