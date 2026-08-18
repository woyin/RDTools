import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const dashboardsRouter = new Hono<{ Bindings: Bindings }>();
dashboardsRouter.use('*', authMiddleware);

interface DashboardUpdateBody {
  name?: string;
  description?: string;
  widgets?: string;
  project_id?: string;
  is_shared?: boolean;
}

const DASHBOARD_SIMPLE_FIELDS = ['name', 'project_id'] as const;

function dashboardLayout(body: DashboardUpdateBody): [boolean, string | null] {
  const has = body.widgets !== undefined || body.description !== undefined;
  return [has, body.widgets || body.description || null];
}

function buildDashboardUpdate(body: DashboardUpdateBody): { sets: string[]; params: unknown[] } {
  const sets: string[] = [];
  const params: unknown[] = [];
  for (const field of DASHBOARD_SIMPLE_FIELDS) {
    const value = body[field];
    if (value !== undefined) { sets.push(`${field} = ?`); params.push(value); }
  }
  if (body.is_shared !== undefined) { sets.push('is_shared = ?'); params.push(body.is_shared ? 1 : 0); }
  const [hasLayout, layout] = dashboardLayout(body);
  if (hasLayout) { sets.push('layout = ?'); params.push(layout); }
  return { sets, params };
}

dashboardsRouter.get('/', async (c) => {
  const user = c.get('user');
  const { results } = await c.env.DB.prepare(
    `SELECT * FROM dashboards WHERE owner_id = ? ORDER BY updated_at DESC`,
  ).bind(user.id).all();
  return c.json({ items: results });
});

dashboardsRouter.post('/', async (c) => {
  const body = parse(z.object({
    name: z.string().min(1).max(255),
    description: z.string().optional(), // mapped to layout for compatibility
    widgets: z.string().optional(), // mapped to layout
    project_id: z.string().uuid().optional(),
    is_shared: z.boolean().optional(),
  }), await c.req.json());
  const user = c.get('user');
  const id = uuid();
  const layout = body.widgets || body.description || null;
  await c.env.DB.prepare(
    'INSERT INTO dashboards (id, owner_id, project_id, name, is_shared, layout) VALUES (?, ?, ?, ?, ?, ?)',
  ).bind(id, user.id, body.project_id ?? null, body.name, body.is_shared ? 1 : 0, layout).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM dashboards WHERE id = ?').bind(id).first(), 201);
});

dashboardsRouter.put('/:id', async (c) => {
  const body = parse(z.object({
    name: z.string().optional(),
    description: z.string().optional(),
    widgets: z.string().optional(),
    project_id: z.string().uuid().optional(),
    is_shared: z.boolean().optional(),
  }), await c.req.json());
  const existing = await c.env.DB.prepare('SELECT id FROM dashboards WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Dashboard not found');
  const { sets, params } = buildDashboardUpdate(body);
  sets.push('updated_at = unixepoch()'); params.push(c.req.param('id'));
  await c.env.DB.prepare(`UPDATE dashboards SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM dashboards WHERE id = ?').bind(c.req.param('id')).first());
});

dashboardsRouter.delete('/:id', async (c) => {
  await c.env.DB.prepare('DELETE FROM dashboards WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});
