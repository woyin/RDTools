/**
 * Generic CRUD factory for simple D1-backed resources.
 *
 * Many RDTools domains follow the same pattern: list with optional filters,
 * get by id, create, update, delete. This factory produces a Hono sub-app
 * implementing all five, keeping route definitions concise.
 */

import { Hono } from 'hono';
import type { z } from 'zod';
import type { Bindings } from './bindings.js';
import { parse } from './validate.js';
import { uuid } from './uuid.js';
import { notFound } from './errors.js';
import { authMiddleware } from '../middleware/auth.js';

export interface CrudConfig {
  table: string;
  prefix: string;
  /** Column names that can be set on create/update. */
  writable: string[];
  /** Columns exposed as list filters (query params). */
  filterable?: string[];
  /** Optional join clause for list/get to enrich rows. */
  listJoin?: { select: string; join: string };
  getJoin?: { select: string; join: string };
  /** Default order-by clause. */
  orderBy?: string;
  /** Map create body fields to columns that differ in name. */
  columnMap?: Record<string, string>;
  /** Fields that should default to current user id on create. */
  userDefaults?: string[];
}

export function createCrudRouter(cfg: CrudConfig, createSchema: z.ZodObject<any>, updateSchema?: z.ZodObject<any>) {
  const router = new Hono<{ Bindings: Bindings }>();
  router.use('*', authMiddleware);
  const orderBy = cfg.orderBy ?? 'created_at DESC';
  const upSchema = updateSchema ?? createSchema.partial();
  const extraSelect = cfg.listJoin ? ', ' + cfg.listJoin.select : '';
  const extraJoin = cfg.listJoin?.join ?? '';

  // LIST
  router.get('/', async (c) => {
    const db = c.env.DB;
    const limit = Math.min(Number(c.req.query('limit') ?? 100), 500);
    const conditions: string[] = [];
    const params: unknown[] = [];
    for (const f of cfg.filterable ?? []) {
      const val = c.req.query(f);
      if (val) { conditions.push(`${cfg.table}.${f} = ?`); params.push(val); }
    }
    const where = conditions.length ? 'WHERE ' + conditions.join(' AND ') : '';
    const sql = `SELECT ${cfg.table}.* ${extraSelect}
      FROM ${cfg.table}${extraJoin} ${where}
      ORDER BY ${cfg.table}.${orderBy} LIMIT ?`;
    params.push(limit);
    const { results } = await db.prepare(sql).bind(...params).all();
    return c.json({ items: results });
  });

  // GET
  router.get('/:id', async (c) => {
    const item = await c.env.DB.prepare(
      `SELECT * FROM ${cfg.table} WHERE id = ?`,
    ).bind(c.req.param('id')).first();
    if (!item) throw notFound(`${cfg.table} not found`);
    return c.json(item);
  });

  // CREATE
  router.post('/', async (c) => {
    const body = parse(createSchema, await c.req.json());
    const user = c.get('user');
    const db = c.env.DB;
    const id = uuid();

    const cols: string[] = ['id'];
    const vals: unknown[] = [id];
    for (const field of cfg.writable) {
      const col = cfg.columnMap?.[field] ?? field;
      let val = body[field];
      if (val === undefined && cfg.userDefaults?.includes(field)) val = user.id;
      cols.push(col);
      vals.push(val ?? null);
    }
    const placeholders = cols.map(() => '?').join(', ');
    await db.prepare(
      `INSERT INTO ${cfg.table} (${cols.join(', ')}) VALUES (${placeholders})`,
    ).bind(...vals).run();

    const item = await db.prepare(`SELECT * FROM ${cfg.table} WHERE id = ?`).bind(id).first();
    return c.json(item, 201);
  });

  // UPDATE
  router.put('/:id', async (c) => {
    const body = parse(upSchema, await c.req.json());
    const db = c.env.DB;
    const existing = await db.prepare(`SELECT id FROM ${cfg.table} WHERE id = ?`)
      .bind(c.req.param('id')).first();
    if (!existing) throw notFound(`${cfg.table} not found`);

    const sets: string[] = [];
    const params: unknown[] = [];
    for (const field of cfg.writable) {
      if (body[field] !== undefined) {
        const col = cfg.columnMap?.[field] ?? field;
        sets.push(`${col} = ?`);
        params.push(body[field]);
      }
    }
    if (sets.length) {
      sets.push('updated_at = unixepoch()');
      params.push(c.req.param('id'));
      await db.prepare(`UPDATE ${cfg.table} SET ${sets.join(', ')} WHERE id = ?`).bind(...params).run();
    }
    const item = await db.prepare(`SELECT * FROM ${cfg.table} WHERE id = ?`).bind(c.req.param('id')).first();
    return c.json(item);
  });

  // DELETE
  router.delete('/:id', async (c) => {
    const db = c.env.DB;
    const existing = await db.prepare(`SELECT id FROM ${cfg.table} WHERE id = ?`)
      .bind(c.req.param('id')).first();
    if (!existing) throw notFound(`${cfg.table} not found`);
    await db.prepare(`DELETE FROM ${cfg.table} WHERE id = ?`).bind(c.req.param('id')).run();
    return c.body(null, 204);
  });

  return router;
}
