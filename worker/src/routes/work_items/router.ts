/**
 * Work items routes: unified item pool CRUD + filtering.
 * Mirrors backend/app/work_items/router.py
 */

import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const workItemsRouter = new Hono<{ Bindings: Bindings }>();
workItemsRouter.use('*', authMiddleware);

const createSchema = z.object({
  portfolio_id: z.string().uuid().optional().nullable(),
  team_id: z.string().uuid().optional().nullable(),
  project_id: z.string().uuid().optional().nullable(),
  parent_id: z.string().uuid().optional().nullable(),
  title: z.string().min(1).max(500),
  description: z.string().max(65535).optional().nullable(),
  type: z.enum(['requirement', 'task', 'bug', 'epic', 'feature', 'improvement']).default('requirement'),
  status: z.enum(['needs_triage', 'todo', 'in_progress', 'in_review', 'done', 'blocked', 'cancelled']).default('needs_triage'),
  priority: z.enum(['low', 'medium', 'high', 'urgent', 'critical']).default('medium'),
  owner_id: z.string().uuid().optional().nullable(),
  acceptance_criteria: z.string().optional().nullable(),
  risk: z.string().optional().nullable(),
  tags: z.string().optional().nullable(),
  due_date: z.number().int().optional().nullable(),
  start_date: z.number().int().optional().nullable(),
  original_estimate: z.number().optional().nullable(),
  remaining_estimate: z.number().optional().nullable(),
  completion_percentage: z.number().min(0).max(100).default(0),
});

type QueryReader = { req: { query: (name: string) => string | undefined } };

function nullish<T>(value: T | null | undefined): T | null {
  return value ?? null;
}

const WORK_ITEM_FILTER_FIELDS = [
  'portfolio_id', 'team_id', 'project_id', 'parent_id',
  'type', 'status', 'priority', 'owner_id',
] as const;

function buildWorkItemFilters(c: QueryReader): { where: string; params: unknown[] } {
  const conditions: string[] = [];
  const params: unknown[] = [];
  for (const f of WORK_ITEM_FILTER_FIELDS) {
    const val = c.req.query(f) ?? c.req.query(f.replace('_', '-'));
    if (val) { conditions.push(`wi.${f} = ?`); params.push(val); }
  }
  const where = conditions.length ? 'WHERE ' + conditions.join(' AND ') : '';
  return { where, params };
}

// GET /api/v1/work-items
workItemsRouter.get('/', async (c) => {
  const db = c.env.DB;
  const limit = Math.min(Number(c.req.query('limit') ?? 100), 500);
  const offset = Number(c.req.query('offset') ?? 0);

  const { where, params } = buildWorkItemFilters(c);
  const sql = `
    SELECT wi.*,
      u_owner.username AS owner_username,
      u_reporter.username AS reporter_username,
      p.key AS project_key, p.name AS project_name
    FROM work_items wi
    LEFT JOIN users u_owner ON wi.owner_id = u_owner.id
    LEFT JOIN users u_reporter ON wi.reporter_id = u_reporter.id
    LEFT JOIN projects p ON wi.project_id = p.id
    ${where}
    ORDER BY wi.created_at DESC LIMIT ? OFFSET ?
  `;
  params.push(limit, offset);
  const { results } = await db.prepare(sql).bind(...params).all();

  const countSql = `SELECT COUNT(*) as total FROM work_items wi ${where}`;
  const countParams = params.slice(0, -2);
  const { total } = await db.prepare(countSql).bind(...countParams).first<{ total: number }>() ?? { total: 0 };

  return c.json({ items: results, page: Math.floor(offset / limit) + 1, page_size: results.length, total });
});

// GET /api/v1/work-items/:id
workItemsRouter.get('/:id', async (c) => {
  const db = c.env.DB;
  const item = await db.prepare(`
    SELECT wi.*, u_owner.username AS owner_username, u_reporter.username AS reporter_username
    FROM work_items wi
    LEFT JOIN users u_owner ON wi.owner_id = u_owner.id
    LEFT JOIN users u_reporter ON wi.reporter_id = u_reporter.id
    WHERE wi.id = ?
  `).bind(c.req.param('id')).first();
  if (!item) throw notFound('Work item not found');
  return c.json(item);
});

// POST /api/v1/work-items
workItemsRouter.post('/', async (c) => {
  const body = parse(createSchema, await c.req.json());
  const user = c.get('user');
  const db = c.env.DB;
  const id = uuid();

  await db.prepare(`
    INSERT INTO work_items (id, portfolio_id, team_id, project_id, parent_id, title, description,
      type, status, priority, owner_id, reporter_id, acceptance_criteria, risk, tags,
      due_date, start_date, original_estimate, remaining_estimate, completion_percentage)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).bind(
    id, nullish(body.portfolio_id), nullish(body.team_id), nullish(body.project_id), nullish(body.parent_id),
    body.title, nullish(body.description), body.type, body.status, body.priority,
    nullish(body.owner_id), user.id, nullish(body.acceptance_criteria), nullish(body.risk), nullish(body.tags),
    nullish(body.due_date), nullish(body.start_date), nullish(body.original_estimate),
    nullish(body.remaining_estimate), body.completion_percentage,
  ).run();

  const item = await db.prepare('SELECT * FROM work_items WHERE id = ?').bind(id).first();
  return c.json(item, 201);
});

// PUT /api/v1/work-items/:id
workItemsRouter.put('/:id', async (c) => {
  const schema = createSchema.partial();
  const body = parse(schema, await c.req.json());
  const db = c.env.DB;

  const existing = await db.prepare('SELECT * FROM work_items WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Work item not found');

  const fields = ['portfolio_id','team_id','project_id','parent_id','title','description','type','status','priority','owner_id','acceptance_criteria','risk','tags','due_date','start_date','original_estimate','remaining_estimate','completion_percentage'];
  const sets: string[] = [];
  const params: unknown[] = [];
  for (const f of fields) {
    if (body[f as keyof typeof body] !== undefined) {
      sets.push(`${f} = ?`);
      params.push(body[f as keyof typeof body]);
    }
  }
  if (sets.length > 0) {
    sets.push('updated_at = unixepoch()');
    params.push(c.req.param('id'));
    await db.prepare(`UPDATE work_items SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run();
  }

  const item = await db.prepare('SELECT * FROM work_items WHERE id = ?').bind(c.req.param('id')).first();
  return c.json(item);
});

// DELETE /api/v1/work-items/:id
workItemsRouter.delete('/:id', async (c) => {
  const db = c.env.DB;
  const existing = await db.prepare('SELECT id FROM work_items WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Work item not found');
  await db.prepare('DELETE FROM work_items WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});

// POST /api/v1/work-items/:id/links
workItemsRouter.post('/:id/links', async (c) => {
  const schema = z.object({ target_id: z.string().uuid(), link_type: z.string().default('relates_to') });
  const body = parse(schema, await c.req.json());
  const db = c.env.DB;
  const linkId = uuid();
  await db.prepare(
    'INSERT INTO work_item_links (id, source_id, target_id, link_type) VALUES (?, ?, ?, ?)',
  ).bind(linkId, c.req.param('id'), body.target_id, body.link_type).run();
  return c.json({ id: linkId, source_id: c.req.param('id'), target_id: body.target_id, link_type: body.link_type }, 201);
});
