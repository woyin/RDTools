/**
 * D1 database access layer.
 *
 * Provides a thin, typed wrapper around the D1 binding that mirrors the
 * patterns used in the Python backend's SQLAlchemy async session.
 */

import type { Bindings } from './bindings.js';

export class Database {
  constructor(private db: D1Database) {}

  /** Run a write/UPDATE/DELETE statement, return metadata. */
  async exec(sql: string, ...params: unknown[]): Promise<D1Result> {
    return this.db.prepare(sql).bind(...params.map(serialize)).run();
  }

  /** Fetch a single row (or null). */
  async one<T = Record<string, unknown>>(sql: string, ...params: unknown[]): Promise<T | null> {
    return this.db.prepare(sql).bind(...params.map(serialize)).first<T>();
  }

  /** Fetch all rows. */
  async all<T = Record<string, unknown>>(sql: string, ...params: unknown[]): Promise<T[]> {
    const result = await this.db.prepare(sql).bind(...params.map(serialize)).all<T>();
    return result.results ?? [];
  }

  /** Batch multiple statements in a single round-trip. */
  async batch(statements: { sql: string; params: unknown[] }[]): Promise<D1Result[]> {
    return this.db.batch(
      statements.map((s) => this.db.prepare(s.sql).bind(...s.params.map(serialize))),
    );
  }
}

/** Serialize JS values for D1 binding. */
function serialize(v: unknown): unknown {
  if (v === undefined) return null;
  if (v === null) return null;
  if (v instanceof Date) return Math.floor(v.getTime() / 1000); // unix seconds
  if (typeof v === 'boolean') return v ? 1 : 0;
  if (typeof v === 'object') return JSON.stringify(v);
  return v;
}

/** Create a Database instance from bindings. */
export function getDB(env: Bindings): Database {
  return new Database(env.DB);
}
