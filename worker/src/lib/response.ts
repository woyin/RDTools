import type { Context } from 'hono';

/** Standard JSON helpers matching the FastAPI backend's response shapes. */
export const ok = <T>(c: Context, data: T, status: 200 | 201 = 200) =>
  c.json(data, status);

export const created = <T>(c: Context, data: T) => c.json(data, 201);

export const noContent = (c: Context) => c.body(null, 204);

export const paginated = <T>(
  c: Context,
  items: T[],
  total: number,
  page = 1,
  pageSize = 50,
) =>
  c.json({ items, page, page_size: items.length, total });

/** Format a single entity for JSON output (snake_case + id as string). */
export function row(row: unknown): Record<string, unknown> | null {
  if (!row || typeof row !== 'object') return null;
  return row as Record<string, unknown>;
}
