import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { uuid } from '../../lib/uuid.js';
import { notFound } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const attachmentsRouter = new Hono<{ Bindings: Bindings }>();
attachmentsRouter.use('*', authMiddleware);

attachmentsRouter.get('/', async (c) => {
  const entityType = c.req.query('entity_type');
  const entityId = c.req.query('entity_id');
  const conds: string[] = []; const params: unknown[] = [];
  if (entityType) { conds.push('a.entity_type = ?'); params.push(entityType); }
  if (entityId) { conds.push('a.entity_id = ?'); params.push(entityId); }
  const where = conds.length ? 'WHERE ' + conds.join(' AND ') : '';
  const { results } = await c.env.DB.prepare(`
    SELECT a.*, u.username AS uploaded_by_name FROM attachments a
    LEFT JOIN users u ON a.uploaded_by = u.id ${where} ORDER BY a.created_at DESC
  `).bind(...params).all();
  return c.json({ items: results });
});

// Upload to R2, store metadata in D1
attachmentsRouter.post('/', async (c) => {
  const formData = await c.req.formData();
  const entityType = formData.get('entity_type') as string;
  const entityId = formData.get('entity_id') as string;
  const file = formData.get('file') as File | null;
  if (!file || !entityType || !entityId) {
    return c.json({ error: 'Missing required fields' }, 422);
  }
  const user = c.get('user');
  const id = uuid();
  const storagePath = `uploads/${entityType}/${entityId}/${id}/${file.name}`;
  await c.env.R2.put(storagePath, file.stream(), {
    httpMetadata: { contentType: file.type || 'application/octet-stream' },
  });
  await c.env.DB.prepare(
    'INSERT INTO attachments (id, entity_type, entity_id, uploaded_by, filename, content_type, file_size, storage_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
  ).bind(id, entityType, entityId, user.id, file.name, file.type, file.size, storagePath).run();
  return c.json(await c.env.DB.prepare('SELECT * FROM attachments WHERE id = ?').bind(id).first(), 201);
});

attachmentsRouter.get('/:id/download', async (c) => {
  const att = await c.env.DB.prepare('SELECT * FROM attachments WHERE id = ?').bind(c.req.param('id')).first<{ storage_path: string; filename: string; content_type?: string }>();
  if (!att) throw notFound('Attachment not found');
  const obj = await c.env.R2.get(att.storage_path);
  if (!obj) throw notFound('File not found in storage');
  return new Response(obj.body, {
    headers: {
      'Content-Type': att.content_type || 'application/octet-stream',
      'Content-Disposition': `attachment; filename="${att.filename}"`,
    },
  });
});

attachmentsRouter.delete('/:id', async (c) => {
  const att = await c.env.DB.prepare('SELECT storage_path FROM attachments WHERE id = ?').bind(c.req.param('id')).first<{ storage_path: string }>();
  if (!att) throw notFound('Attachment not found');
  await c.env.R2.delete(att.storage_path);
  await c.env.DB.prepare('DELETE FROM attachments WHERE id = ?').bind(c.req.param('id')).run();
  return c.body(null, 204);
});
