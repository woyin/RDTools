import { Hono } from 'hono';
import type { Bindings } from '../../lib/bindings.js';
import { authMiddleware } from '../../middleware/auth.js';

export const notificationsRouter = new Hono<{ Bindings: Bindings }>();
notificationsRouter.use('*', authMiddleware);

notificationsRouter.get('/', async (c) => {
  const user = c.get('user');
  const unread = c.req.query('unread');
  const conds = ['user_id = ?']; const params: unknown[] = [user.id];
  if (unread === '1') { conds.push('is_read = 0'); }
  const { results } = await c.env.DB.prepare(
    `SELECT * FROM notifications WHERE ${conds.join(' AND ')} ORDER BY created_at DESC LIMIT 100`,
  ).bind(...params).all();
  return c.json({ items: results });
});

notificationsRouter.post('/:id/read', async (c) => {
  await c.env.DB.prepare('UPDATE notifications SET is_read = 1 WHERE id = ?').bind(c.req.param('id')).run();
  return c.json({ ok: true });
});

notificationsRouter.post('/read-all', async (c) => {
  const user = c.get('user');
  await c.env.DB.prepare('UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0').bind(user.id).run();
  return c.json({ ok: true });
});
