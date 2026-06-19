import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const wikiRouter = new Hono<{ Bindings: Bindings }>();
wikiRouter.use('*', authMiddleware);

// Spaces
wikiRouter.get('/spaces', async (c) => {
  const projectId = c.req.query('project_id');
  const conds: string[] = []; const params: unknown[] = [];
  if (projectId) { conds.push('project_id = ?'); params.push(projectId); }
  const where = conds.length ? 'WHERE ' + conds.join(' AND ') : '';
  const { results } = await c.env.DB.prepare(`SELECT * FROM wiki_spaces ${where} ORDER BY created_at DESC`).bind(...params).all();
  return c.json({ items: results });
});

wikiRouter.post('/spaces', async (c) => {
  const body = parse(z.object({
    project_id: z.string().uuid(), name: z.string().min(1).max(255),
    description: z.string().optional(), icon: z.string().optional(),
  }), await c.req.json());
  const id = uuid();
  await c.env.DB.prepare('INSERT INTO wiki_spaces (id, project_id, name, description, icon) VALUES (?, ?, ?, ?, ?)')
    .bind(id, body.project_id, body.name, body.description ?? null, body.icon ?? null).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM wiki_spaces WHERE id = ?').bind(id).first(), 201);
});

// Pages
wikiRouter.get('/pages', async (c) => {
  const spaceId = c.req.query('space_id');
  if (!spaceId) return c.json({ items: [] });
  const { results } = await c.env.DB.prepare(`
    SELECT wp.*, u.username AS author_name FROM wiki_pages wp
    LEFT JOIN users u ON wp.author_id = u.id
    WHERE wp.space_id = ? AND wp.is_archived = 0 ORDER BY wp.sort_order, wp.created_at
  `).bind(spaceId).all();
  return c.json({ items: results });
});

wikiRouter.get('/pages/:id', async (c) => {
  const page = await c.env.DB.prepare(`
    SELECT wp.*, u.username AS author_name FROM wiki_pages wp
    LEFT JOIN users u ON wp.author_id = u.id WHERE wp.id = ?
  `).bind(c.req.param('id')).first();
  if (!page) throw notFound('Wiki page not found');
  return c.json(page);
});

wikiRouter.post('/pages', async (c) => {
  const body = parse(z.object({
    space_id: z.string().uuid(), parent_id: z.string().uuid().nullable().optional(),
    title: z.string().min(1).max(500), content: z.string().default(''), sort_order: z.number().int().default(0),
  }), await c.req.json());
  const user = c.get('user');
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT INTO wiki_pages (id, space_id, parent_id, title, content, author_id, sort_order, is_archived) VALUES (?, ?, ?, ?, ?, ?, ?, 0)',
  ).bind(id, body.space_id, body.parent_id ?? null, body.title, body.content, user.id, body.sort_order).run();
  // Save initial version
  const vid = uuid();
  await c.env.DB.prepare(
    'INSERT INTO wiki_page_versions (id, page_id, content, version_number, edited_by, edit_summary) VALUES (?, ?, ?, 1, ?, ?)',
  ).bind(vid, id, body.content, user.id, 'initial').run();
  return c.json(await c.env.DB.prepare('SELECT * FROM wiki_pages WHERE id = ?').bind(id).first(), 201);
});

wikiRouter.put('/pages/:id', async (c) => {
  const body = parse(z.object({
    title: z.string().optional(), content: z.string().optional(),
    parent_id: z.string().uuid().nullable().optional(), sort_order: z.number().int().optional(),
    is_archived: z.number().int().optional(),
  }), await c.req.json());
  const existing = await c.env.DB.prepare('SELECT * FROM wiki_pages WHERE id = ?').bind(c.req.param('id')).first<{ content: string }>();
  if (!existing) throw notFound('Wiki page not found');
  const user = c.get('user');
  const sets: string[] = []; const params: unknown[] = [];
  for (const [k, v] of Object.entries(body)) { if (v !== undefined) { sets.push(`${k} = ?`); params.push(v); } }
  sets.push('updated_at = unixepoch()'); params.push(c.req.param('id'));
  await c.env.DB.prepare(`UPDATE wiki_pages SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run();
  // Record a new version if content changed
  if (body.content !== undefined && body.content !== existing.content) {
    const vid = uuid();
    const cnt = await c.env.DB.prepare('SELECT COUNT(*) as n FROM wiki_page_versions WHERE page_id = ?').bind(c.req.param('id')).first<{ n: number }>();
    const nextVersion = (cnt?.n ?? 0) + 1;
    await c.env.DB.prepare(
      'INSERT INTO wiki_page_versions (id, page_id, content, version_number, edited_by, edit_summary) VALUES (?, ?, ?, ?, ?, ?)',
    ).bind(vid, c.req.param('id'), body.content, nextVersion, user.id, 'update').run();
  }
  return c.json(await c.env.DB.prepare('SELECT * FROM wiki_pages WHERE id = ?').bind(c.req.param('id')).first());
});

wikiRouter.get('/pages/:id/versions', async (c) => {
  const { results } = await c.env.DB.prepare(`
    SELECT v.*, u.username AS editor_name FROM wiki_page_versions v
    LEFT JOIN users u ON v.edited_by = u.id WHERE v.page_id = ? ORDER BY v.version_number DESC
  `).bind(c.req.param('id')).all();
  return c.json({ items: results });
});

wikiRouter.get('/search', async (c) => {
  const q = c.req.query('q');
  if (!q) return c.json({ items: [] });
  const { results } = await c.env.DB.prepare(`
    SELECT * FROM wiki_pages WHERE is_archived = 0 AND (title LIKE ? OR content LIKE ?) LIMIT 50
  `).bind(`%${q}%`, `%${q}%`).all();
  return c.json({ items: results });
});

wikiRouter.delete('/pages/:id', async (c) => {
  await c.env.DB.prepare('UPDATE wiki_pages SET is_archived = 1, updated_at = unixepoch() WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});
