import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { authMiddleware } from '../../middleware/auth.js';

export const commentsRouter = new Hono<{ Bindings: Bindings }>();
commentsRouter.use('*', authMiddleware);

const commentSchema = z.object({
  entity_type: z.string(), entity_id: z.string().uuid(),
  content: z.string().min(1), parent_id: z.string().uuid().nullable().optional(),
});

commentsRouter.get('/', async (c) => {
  const entityType = c.req.query('entity_type');
  const entityId = c.req.query('entity_id');
  const conds: string[] = []; const params: unknown[] = [];
  if (entityType) { conds.push('c.entity_type = ?'); params.push(entityType); }
  if (entityId) { conds.push('c.entity_id = ?'); params.push(entityId); }
  const where = conds.length ? 'WHERE ' + conds.join(' AND ') : '';
  const { results } = await c.env.DB.prepare(`
    SELECT c.*, u.username AS author_name FROM comments c
    LEFT JOIN users u ON c.author_id = u.id ${where} ORDER BY c.created_at ASC
  `).bind(...params).all();
  return c.json({ items: results });
});

commentsRouter.post('/', async (c) => {
  const body = parse(commentSchema, await c.req.json());
  const user = c.get('user');
  const id = uuid();
  await c.env.DB.prepare(
    'INSERT INTO comments (id, entity_type, entity_id, author_id, content, parent_id) VALUES (?, ?, ?, ?, ?, ?)',
  ).bind(id, body.entity_type, body.entity_id, user.id, body.content, body.parent_id ?? null).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM comments WHERE id = ?').bind(id).first(), 201);
});

commentsRouter.put('/:id', async (c) => {
  const body = parse(z.object({ content: z.string().min(1) }), await c.req.json());
  await c.env.DB.prepare('UPDATE comments SET content = ?, updated_at = unixepoch() WHERE id = ?')
    .bind(body.content, c.req.param('id')).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM comments WHERE id = ?').bind(c.req.param('id')).first());
});

commentsRouter.delete('/:id', async (c) => {
  await c.env.DB.prepare('DELETE FROM comments WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});
