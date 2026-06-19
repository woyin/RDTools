import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const sprintsRouter = new Hono<{ Bindings: Bindings }>();
sprintsRouter.use('*', authMiddleware);

const sprintSchema = z.object({
  project_id: z.string().uuid(),
  name: z.string().min(1).max(255),
  goal: z.string().nullable().optional(),
  status: z.string().default('planning'),
  start_date: z.number().int().nullable().optional(),
  end_date: z.number().int().nullable().optional(),
});

sprintsRouter.get('/', async (c) => {
  const projectId = c.req.query('project_id');
  const status = c.req.query('status');
  const conds: string[] = []; const params: unknown[] = [];
  if (projectId) { conds.push('project_id = ?'); params.push(projectId); }
  if (status) { conds.push('status = ?'); params.push(status); }
  const where = conds.length ? 'WHERE ' + conds.join(' AND ') : '';
  const { results } = await c.env.DB.prepare(
    `SELECT * FROM sprints ${where} ORDER BY created_at DESC`,
  ).bind(...params).all();
  return c.json({ items: results });
});

sprintsRouter.get('/:id', async (c) => {
  const sprint = await c.env.DB.prepare(`
    SELECT s.*, (SELECT COUNT(*) FROM sprint_items WHERE sprint_id = s.id) AS item_count
    FROM sprints s WHERE s.id = ?
  `).bind(c.req.param('id')).first();
  if (!sprint) throw notFound('Sprint not found');
  return c.json(sprint);
});

sprintsRouter.post('/', async (c) => {
  const body = parse(sprintSchema, await c.req.json());
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT INTO sprints (id, project_id, name, goal, status, start_date, end_date) VALUES (?, ?, ?, ?, ?, ?, ?)',
  ).bind(id, body.project_id, body.name, body.goal ?? null, body.status, body.start_date ?? null, body.end_date ?? null).run();
  const sprint = await c.env.DB.prepare('SELECT * FROM sprints WHERE id = ?').bind(id).first();
  return c.json(sprint, 201);
});

sprintsRouter.put('/:id', async (c) => {
  const body = parse(sprintSchema.partial(), await c.req.json());
  const existing = await c.env.DB.prepare('SELECT id FROM sprints WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Sprint not found');
  const sets: string[] = []; const params: unknown[] = [];
  for (const [k, v] of Object.entries(body)) { if (v !== undefined) { sets.push(`${k} = ?`); params.push(v); } }
  if (sets.length) { sets.push('updated_at = unixepoch()'); params.push(c.req.param('id'));
    await c.env.DB.prepare(`UPDATE sprints SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run(); }
  const sprint = await c.env.DB.prepare('SELECT * FROM sprints WHERE id = ?').bind(c.req.param('id')).first();
  return c.json(sprint);
});

sprintsRouter.delete('/:id', async (c) => {
  await c.env.DB.prepare('DELETE FROM sprints WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});

// Sprint items
sprintsRouter.get('/:id/items', async (c) => {
  const { results } = await c.env.DB.prepare(`
    SELECT si.*, u.username AS assignee_name FROM sprint_items si
    LEFT JOIN users u ON si.assignee_id = u.id WHERE si.sprint_id = ?
    ORDER BY si.created_at
  `).bind(c.req.param('id')).all();
  return c.json({ items: results });
});

const itemSchema = z.object({
  requirement_id: z.string().uuid().nullable().optional(),
  work_item_id: z.string().uuid().nullable().optional(),
  item_type: z.string().default('requirement'),
  title: z.string().min(1).max(500),
  description: z.string().nullable().optional(),
  status: z.string().default('todo'),
  assignee_id: z.string().uuid().nullable().optional(),
  story_points: z.number().int().nullable().optional(),
});

sprintsRouter.post('/:id/items', async (c) => {
  const body = parse(itemSchema, await c.req.json());
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT INTO sprint_items (id, sprint_id, requirement_id, work_item_id, item_type, title, description, status, assignee_id, story_points) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
  ).bind(id, c.req.param('id'), body.requirement_id ?? null, body.work_item_id ?? null,
    body.item_type, body.title, body.description ?? null, body.status, body.assignee_id ?? null, body.story_points ?? null).run();
  const item = await c.env.DB.prepare('SELECT * FROM sprint_items WHERE id = ?').bind(id).first();
  return c.json(item, 201);
});
