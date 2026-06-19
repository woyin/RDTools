/**
 * Projects routes: CRUD + list.
 * Mirrors backend/app/projects/router.py
 */

import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { conflict, notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const projectsRouter = new Hono<{ Bindings: Bindings }>();
projectsRouter.use('*', authMiddleware);

const createSchema = z.object({
  name: z.string().min(1).max(255),
  key: z.string().min(1).max(20).regex(/^[A-Z][A-Z0-9]*$/i, 'Key must be alphanumeric'),
  description: z.string().max(65535).optional(),
  portfolio_id: z.string().uuid().optional().nullable(),
});

const updateSchema = createSchema.partial();

// GET /api/v1/projects
projectsRouter.get('/', async (c) => {
  const db = c.env.DB;
  const status = c.req.query('status');
  const portfolioId = c.req.query('portfolio_id');

  let sql = `
    SELECT p.*, u.username AS owner_username, u.email AS owner_email,
           (SELECT COUNT(*) FROM work_items WHERE project_id = p.id) AS work_item_count,
           (SELECT COUNT(*) FROM project_members WHERE project_id = p.id) AS member_count
    FROM projects p
    LEFT JOIN users u ON p.owner_id = u.id
    WHERE 1=1
  `;
  const params: unknown[] = [];
  if (status) { sql += ' AND p.status = ?'; params.push(status); }
  if (portfolioId) { sql += ' AND p.portfolio_id = ?'; params.push(portfolioId); }
  sql += ' ORDER BY p.created_at DESC';

  const { results } = await db.prepare(sql).bind(...params).all();
  return c.json({ items: results, total: results.length });
});

// GET /api/v1/projects/:id
projectsRouter.get('/:id', async (c) => {
  const db = c.env.DB;
  const project = await db
    .prepare(`
      SELECT p.*, u.username AS owner_username, u.email AS owner_email
      FROM projects p LEFT JOIN users u ON p.owner_id = u.id
      WHERE p.id = ?
    `)
    .bind(c.req.param('id'))
    .first();
  if (!project) throw notFound('Project not found');
  return c.json(project);
});

// POST /api/v1/projects
projectsRouter.post('/', async (c) => {
  const body = parse(createSchema, await c.req.json());
  const user = c.get('user');
  const db = c.env.DB;

  // Check key uniqueness
  const existing = await db.prepare('SELECT id FROM projects WHERE key = ?').bind(body.key.toUpperCase()).first();
  if (existing) throw conflict('Project key already exists');

  const projectId = uuid();
  await db.prepare(
    `INSERT INTO projects (id, name, key, description, status, owner_id, portfolio_id)
     VALUES (?, ?, ?, ?, 'active', ?, ?)`,
  ).bind(projectId, body.name, body.key.toUpperCase(), body.description ?? null, user.id, body.portfolio_id ?? null).run();

  // Auto-add owner as project member
  const memberId = uuid();
  await db.prepare(
    'INSERT INTO project_members (id, project_id, user_id, role) VALUES (?, ?, ?, ?)',
  ).bind(memberId, projectId, user.id, 'manager').run();

  const project = await db.prepare('SELECT * FROM projects WHERE id = ?').bind(projectId).first();
  return c.json(project, 201);
});

// PUT /api/v1/projects/:id
projectsRouter.put('/:id', async (c) => {
  const body = parse(updateSchema, await c.req.json());
  const db = c.env.DB;

  const existing = await db.prepare('SELECT * FROM projects WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Project not found');

  const sets: string[] = [];
  const params: unknown[] = [];
  if (body.name !== undefined) { sets.push('name = ?'); params.push(body.name); }
  if (body.key !== undefined) { sets.push('key = ?'); params.push(body.key.toUpperCase()); }
  if (body.description !== undefined) { sets.push('description = ?'); params.push(body.description); }
  if (body.portfolio_id !== undefined) { sets.push('portfolio_id = ?'); params.push(body.portfolio_id); }

  if (sets.length > 0) {
    sets.push('updated_at = unixepoch()');
    params.push(c.req.param('id'));
    await db.prepare(`UPDATE projects SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run();
  }

  const project = await db.prepare('SELECT * FROM projects WHERE id = ?').bind(c.req.param('id')).first();
  return c.json(project);
});

// DELETE /api/v1/projects/:id
projectsRouter.delete('/:id', async (c) => {
  const db = c.env.DB;
  const existing = await db.prepare('SELECT id FROM projects WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Project not found');

  await db.prepare("UPDATE projects SET status = 'archived', updated_at = unixepoch() WHERE id = ?")
    .bind(c.req.param('id')).run();
  return c.body(null, 204);
});

// GET /api/v1/projects/:id/members
projectsRouter.get('/:id/members', async (c) => {
  const db = c.env.DB;
  const { results } = await db.prepare(`
    SELECT pm.*, u.username, u.email, u.full_name
    FROM project_members pm JOIN users u ON pm.user_id = u.id
    WHERE pm.project_id = ?
    ORDER BY pm.created_at
  `).bind(c.req.param('id')).all();
  return c.json({ items: results });
});

// POST /api/v1/projects/:id/members
projectsRouter.post('/:id/members', async (c) => {
  const schema = z.object({ user_id: z.string().uuid(), role: z.string().default('developer') });
  const body = parse(schema, await c.req.json());
  const db = c.env.DB;

  const memberId = uuid();
  await db.prepare(
    'INSERT OR IGNORE INTO project_members (id, project_id, user_id, role) VALUES (?, ?, ?, ?)',
  ).bind(memberId, c.req.param('id'), body.user_id, body.role).run();

  const member = await db.prepare(`
    SELECT pm.*, u.username, u.email FROM project_members pm
    JOIN users u ON pm.user_id = u.id WHERE pm.id = ?
  `).bind(memberId).first();
  return c.json(member, 201);
});
