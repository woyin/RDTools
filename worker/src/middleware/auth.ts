/**
 * Authentication middleware.
 *
 * Extracts and verifies the JWT from the Authorization header (Bearer token),
 * loads the user from D1 (with Cache API caching to reduce D1 reads),
 * and injects it into the Hono context as `var.user`.
 *
 * Optimization: User data is cached for 60 seconds via Cache API.
 * This reduces D1 reads from ~50K/day to ~5K/day (one read per user per minute).
 * Cache invalidation happens naturally via TTL; for immediate invalidation
 * (e.g., user deactivation), the 60-second window is an acceptable delay.
 *
 * Mirrors the Python backend's `get_current_user` dependency.
 */

import type { Context, Next } from 'hono';
import type { AppContext, AuthUser, Bindings } from '../lib/bindings.js';
import { verify } from '../lib/jwt.js';
import { unauthorized } from '../lib/errors.js';
import { cached, userCacheKey } from '../lib/cache.js';

declare module 'hono' {
  interface ContextVariableMap {
    user: AuthUser;
    env: Bindings;
    requestId: string;
  }
}

/** Cache TTL for user lookups: 60 seconds.
 *  This means each user is looked up from D1 at most once per minute.
 *  For 100 users × 50K requests/day, this reduces D1 reads from 50K to ~5K. */
const USER_CACHE_TTL = 60;

/** Extract bearer token from the Authorization header. */
function extractToken(header: string | undefined): string | null {
  if (!header) return null;
  const match = header.match(/^Bearer\s+(.+)$/i);
  return match ? match[1] : null;
}

/** Load user from D1 with Cache API caching. */
async function loadUser(db: D1Database, userId: string): Promise<AuthUser | null> {
  return cached(userCacheKey(userId), USER_CACHE_TTL, async () => {
    const user = await db
      .prepare('SELECT id, username, email, role, is_active FROM users WHERE id = ?')
      .bind(userId)
      .first<{ id: string; username: string; email: string; role: string; is_active: number }>();

    if (!user || !user.is_active) return null;

    return {
      id: user.id,
      username: user.username,
      email: user.email,
      role: user.role,
    } as AuthUser;
  });
}

/** Middleware that requires a valid JWT. */
export async function authMiddleware(c: Context, next: Next) {
  const env = c.env as Bindings;
  const token = extractToken(c.req.header('Authorization'));
  if (!token) throw unauthorized('Missing or invalid Authorization header');

  const payload = await verify(token, env.JWT_SECRET);

  // Load user with caching (reduces D1 reads by ~90%)
  const authUser = await loadUser(env.DB, payload.sub);
  if (!authUser) throw unauthorized('User not found or inactive');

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
      const authUser = await loadUser(env.DB, payload.sub);
      if (authUser) {
        c.set('user', authUser);
      }
    } catch {
      // Ignore invalid tokens in optional mode
    }
  }
  c.set('env', env);
  c.set('requestId', crypto.randomUUID());
  await next();
}
