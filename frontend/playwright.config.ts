/** Browser E2E against the Go API and a disposable PostgreSQL schema. */
import { defineConfig } from '@playwright/test';

// The isolated backend and Vite proxy share this configurable port.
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
      command: 'mkdir -p "$E2E_STATE_DIR" && go build -o "$E2E_STATE_DIR/e2e-bootstrap" ./cmd/e2e-bootstrap && exec "$E2E_STATE_DIR/e2e-bootstrap" --state-dir "$E2E_STATE_DIR" --port "$E2E_BACKEND_PORT"',
      cwd: '../backend-go',
      env: {
        E2E_STATE_DIR: process.env.E2E_STATE_DIR ?? '../frontend/e2e-state',
        E2E_BACKEND_PORT: BACKEND_PORT,
      },
      gracefulShutdown: { signal: 'SIGTERM', timeout: 15_000 },
      url: `http://127.0.0.1:${BACKEND_PORT}/health/readiness`,
      reuseExistingServer: false,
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
