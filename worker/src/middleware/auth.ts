/**
 * Authentication middleware.
 *
 * Extracts and verifies the JWT from the Authorization header (Bearer token),
 * loads the user from D1, and injects it into the Hono context as `var.user`.
 * Mirrors the Python backend's `get_current_user` dependency.
 */

import type { Context, Next } from 'hono';
import type { AppContext, AuthUser, Bindings } from '../lib/bindings.js';
import { verify } from '../lib/jwt.js';
import { unauthorized } from '../lib/errors.js';

declare module 'hono' {
  interface ContextVariableMap {
    user: AuthUser;
    env: Bindings;
    requestId: string;
  }
}

/** Extract bearer token from the Authorization header. */
function extractToken(header: string | undefined): string | null {
  if (!header) return null;
  const match = header.match(/^Bearer\s+(.+)$/i);
  return match ? match[1] : null;
}

/** Middleware that requires a valid JWT. */
export async function authMiddleware(c: Context, next: Next) {
  const env = c.env as Bindings;
  const token = extractToken(c.req.header('Authorization'));
  if (!token) throw unauthorized('Missing or invalid Authorization header');

  const payload = await verify(token, env.JWT_SECRET);

  // Load user from D1 to ensure they still exist and are active
  const db = env.DB;
  const user = await db
    .prepare('SELECT id, username, email, role, is_active FROM users WHERE id = ?')
    .bind(payload.sub)
    .first<{ id: string; username: string; email: string; role: string; is_active: number }>();

  if (!user || !user.is_active) throw unauthorized('User not found or inactive');

  const authUser: AuthUser = {
    id: user.id,
    username: user.username,
    email: user.email,
    role: user.role,
  };

  c.set('user', authUser);
  c.set('env', env);
  c.set('requestId', crypto.randomUUID());
  await next();
}

/** Optional auth: attaches user if token present, but doesn't require it. */
export async function optionalAuth(c: Context, next: Next) {
  const env = c.env as Bindings;
  const token = extractToken(c.req.header('Authorization'));
  if (token) {
    try {
      const payload = await verify(token, env.JWT_SECRET);
      const user = await env.DB
        .prepare('SELECT id, username, email, role, is_active FROM users WHERE id = ?')
        .bind(payload.sub)
        .first<{ id: string; username: string; email: string; role: string; is_active: number }>();
      if (user && user.is_active) {
        c.set('user', {
          id: user.id,
          username: user.username,
          email: user.email,
          role: user.role,
        });
      }
    } catch {
      // Ignore invalid tokens in optional mode
    }
  }
  c.set('env', env);
  c.set('requestId', crypto.randomUUID());
  await next();
}
