import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const teamsRouter = new Hono<{ Bindings: Bindings }>();
teamsRouter.use('*', authMiddleware);

teamsRouter.get('/', async (c) => {
  const { results } = await c.env.DB.prepare(`
    SELECT t.*, COUNT(tm.id) AS member_count
    FROM teams t LEFT JOIN team_members tm ON tm.team_id = t.id
    GROUP BY t.id ORDER BY t.created_at DESC
  `).all();
  return c.json({ items: results });
});

teamsRouter.get('/:id', async (c) => {
  const item = await c.env.DB.prepare('SELECT * FROM teams WHERE id = ?').bind(c.req.param('id')).first();
  if (!item) throw notFound('Team not found');
  return c.json(item);
});

teamsRouter.post('/', async (c) => {
  const body = parse(z.object({
    name: z.string().min(1).max(255),
    key: z.string().min(1).max(40),
    description: z.string().optional(),
    portfolio_id: z.string().uuid().optional(),
  }), await c.req.json());
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT INTO teams (id, name, key, description, portfolio_id, status) VALUES (?, ?, ?, ?, ?, ?)',
  ).bind(id, body.name, body.key.toUpperCase(), body.description ?? null, body.portfolio_id ?? null, 'active').run();
  const team = await c.env.DB.prepare('SELECT * FROM teams WHERE id = ?').bind(id).first();
  return c.json(team, 201);
});

teamsRouter.put('/:id', async (c) => {
  const body = parse(z.object({
    name: z.string().optional(), description: z.string().optional(), status: z.string().optional(),
  }), await c.req.json());
  const existing = await c.env.DB.prepare('SELECT id FROM teams WHERE id = ?').bind(c.req.param('id')).first();
  if (!existing) throw notFound('Team not found');
  const sets: string[] = []; const params: unknown[] = [];
  for (const [k, v] of Object.entries(body)) { if (v !== undefined) { sets.push(`${k} = ?`); params.push(v); } }
  if (sets.length) { sets.push('updated_at = unixepoch()'); params.push(c.req.param('id'));
    await c.env.DB.prepare(`UPDATE teams SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run(); }
  const team = await c.env.DB.prepare('SELECT * FROM teams WHERE id = ?').bind(c.req.param('id')).first();
  return c.json(team);
});

teamsRouter.delete('/:id', async (c) => {
  await c.env.DB.prepare('DELETE FROM teams WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});

// Team members
teamsRouter.get('/:id/members', async (c) => {
  const { results } = await c.env.DB.prepare(`
    SELECT tm.*, u.username, u.email, u.full_name FROM team_members tm
    JOIN users u ON tm.user_id = u.id WHERE tm.team_id = ?
  `).bind(c.req.param('id')).all();
  return c.json({ items: results });
});

teamsRouter.post('/:id/members', async (c) => {
  const body = parse(z.object({ user_id: z.string().uuid(), role: z.string().default('member') }), await c.req.json());
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT OR IGNORE INTO team_members (id, team_id, user_id, role) VALUES (?, ?, ?, ?)',
  ).bind(id, c.req.param('id'), body.user_id, body.role).run();
  const member = await c.env.DB.prepare('SELECT * FROM team_members WHERE id = ?').bind(id).first();
  return c.json(member, 201);
});

teamsRouter.delete('/:id/members/:userId', async (c) => {
  await c.env.DB.prepare('DELETE FROM team_members WHERE team_id = ? AND user_id = ?')
    .bind(c.req.param('id'), c.req.param('userId')).run();
  return c.body(null, 204);
});
