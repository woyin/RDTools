import { z } from 'zod';
import { unprocessable } from './errors.js';

/** Validate and parse input against a Zod schema; throw 422 on failure. */
export function parse<T>(schema: z.ZodSchema<T>, data: unknown): T {
  const result = schema.safeParse(data);
  if (!result.success) {
    const detail = result.error.issues.map((i) => ({
      path: i.path.join('.'),
      message: i.message,
    }));
    throw unprocessable('Validation failed', detail);
  }
  return result.data;
}

/** Common Zod helpers matching the Python backend's Pydantic schemas. */
export const id = z.string().uuid();
export const optionalId = id.nullish();
export const text = z.string().min(1).max(65535);
export const shortText = z.string().min(1).max(500);
export const enumVal = <T extends string, U extends [T, ...T[]]>(values: U) =>
  z.enum(values);
export const timestamp = z.string().datetime().optional();
