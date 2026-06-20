/**
 * RDTools — Cloudflare Workers entry point.
 *
 * Mounts all domain routers under /api/v1, matching the FastAPI backend's
 * route structure. Includes health, error handling, CORS, rate limiting,
 * and idempotency middleware.
 *
 * Middleware stack (order matters):
 *  1. Logger — request logging
 *  2. CORS — cross-origin support
 *  3. Rate Limiting — in-memory token bucket (no KV)
 *  4. Idempotency — KV-based write deduplication (minimal KV usage)
 *  5. Auth (per-route) — JWT verification with cached user lookups
 */

import { Hono } from 'hono';
import { cors } from 'hono/cors';
import { logger } from 'hono/logger';
import type { Bindings } from './lib/bindings.js';
import { HttpError } from './lib/errors.js';
import { rateLimitMiddleware } from './middleware/rate-limit.js';
import { createIdempotencyMiddleware } from './lib/idempotency.js';

import { authRouter } from './routes/auth/router.js';
import { projectsRouter } from './routes/projects/router.js';
import { workItemsRouter } from './routes/work_items/router.js';
import { requirementsRouter } from './routes/requirements/router.js';
import { issuesRouter } from './routes/issues/router.js';
import { releasesRouter } from './routes/releases/router.js';
import { teamsRouter } from './routes/teams/router.js';
import { sprintsRouter } from './routes/sprints/router.js';
import { wikiRouter } from './routes/wiki/router.js';
import { commentsRouter } from './routes/comments/router.js';
import { notificationsRouter } from './routes/notifications/router.js';
import { dashboardsRouter } from './routes/dashboards/router.js';
import { attachmentsRouter } from './routes/attachments/router.js';
import { aiRouter } from './routes/ai/router.js';

const app = new Hono<{ Bindings: Bindings }>();

// --- Global Middleware ---
app.use('*', logger());
app.use('*', cors({
  origin: '*',
  allowMethods: ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS'],
  allowHeaders: ['Content-Type', 'Authorization', 'Idempotency-Key'],
  credentials: true,
}));

// Rate limiting: in-memory token bucket (0 KV writes)
app.use('*', rateLimitMiddleware());

// Idempotency: KV-based write deduplication (~500 KV writes/day)
// Applied to all API routes; only activates when Idempotency-Key header is present
app.use('/api/v1/*', async (c, next) => {
  const env = c.env as Bindings;
  return createIdempotencyMiddleware(env.KV)(c, next);
});

// --- Health & meta ---
app.get('/health', (c) => c.json({ status: 'ok', timestamp: Date.now() }));
app.get('/', (c) => c.json({
  name: 'RDTools Worker',
  version: '0.1.0',
  docs: '/api/v1',
}));

// --- API v1 routes ---
const api = new Hono<{ Bindings: Bindings }>();
api.route('/auth', authRouter);
api.route('/projects', projectsRouter);
api.route('/work-items', workItemsRouter);
api.route('/requirements', requirementsRouter);
api.route('/issues', issuesRouter);
api.route('/releases', releasesRouter);
api.route('/teams', teamsRouter);
api.route('/sprints', sprintsRouter);
api.route('/wiki', wikiRouter);
api.route('/comments', commentsRouter);
api.route('/notifications', notificationsRouter);
api.route('/dashboards', dashboardsRouter);
api.route('/attachments', attachmentsRouter);
api.route('/ai', aiRouter);

app.route('/api/v1', api);

// --- Global error handler ---
app.onError((err, c) => {
  if (err instanceof HttpError) {
    return c.json(
      {
        error: {
          status: err.status,
          message: err.message,
          detail: err.detail,
        },
      },
      err.status as any,
    );
  }
  console.error('Unhandled error:', err);
  return c.json(
    { error: { status: 500, message: 'Internal Server Error' } },
    500,
  );
});

// --- 404 ---
app.notFound((c) =>
  c.json({ error: { status: 404, message: 'Not Found', path: c.req.path } }, 404),
);

export default app;
