/**
 * Auth routes: login, register, me.
 * Mirrors backend/app/auth/router.py
 */

import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { hashPassword, verifyPassword } from '../../lib/hash.js';
import { sign } from '../../lib/jwt.js';
import { uuid } from '../../lib/uuid.js';
import { conflict, unauthorized } from '../../lib/errors.js';
import { authMiddleware } from '../../middleware/auth.js';

export const authRouter = new Hono<{ Bindings: Bindings }>();

const loginSchema = z.object({
  username: z.string().min(1),
  password: z.string().min(1),
});

const registerSchema = z.object({
  username: z.string().min(3).max(100),
  email: z.string().email(),
  password: z.string().min(6).max(255),
  full_name: z.string().max(255).optional(),
  role: z.enum(['admin', 'manager', 'developer', 'tester']).default('developer'),
});

// POST /api/v1/auth/login
authRouter.post('/login', async (c) => {
  const body = parse(loginSchema, await c.req.json());
  const db = c.env.DB;

  const user = await db
    .prepare('SELECT * FROM users WHERE username = ? AND is_active = 1')
    .bind(body.username)
    .first<{ id: string; username: string; email: string; role: string; hashed_password: string | null }>();

  if (!user || !user.hashed_password) throw unauthorized('Invalid credentials');

  const valid = await verifyPassword(body.password, user.hashed_password);
  if (!valid) throw unauthorized('Invalid credentials');

  const token = await sign({ sub: user.id, role: user.role }, c.env.JWT_SECRET);
  return c.json({
    access_token: token,
    token_type: 'bearer',
    user: {
      id: user.id,
      username: user.username,
      email: user.email,
      role: user.role,
    },
  });
});

// POST /api/v1/auth/register
authRouter.post('/register', async (c) => {
  const body = parse(registerSchema, await c.req.json());
  const db = c.env.DB;

  const existing = await db
    .prepare('SELECT id FROM users WHERE username = ? OR email = ?')
    .bind(body.username, body.email)
    .first();
  if (existing) throw conflict('Username or email already exists');

  const userId = uuid();
  const hashed = await hashPassword(body.password);

  await db
    .prepare(
      `INSERT INTO users (id, username, email, hashed_password, full_name, role, is_active)
       VALUES (?, ?, ?, ?, ?, ?, 1)`,
    )
    .bind(userId, body.username, body.email, hashed, body.full_name ?? null, body.role as string)
    .run();

  const token = await sign({ sub: userId, role: body.role as string }, c.env.JWT_SECRET);
  return c.json(
    {
      access_token: token,
      token_type: 'bearer',
      user: { id: userId, username: body.username, email: body.email, role: body.role },
    },
    201,
  );
});

// GET /api/v1/auth/me
authRouter.get('/me', authMiddleware, async (c) => {
  const user = c.get('user');
  return c.json(user);
});
