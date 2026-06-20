/**
 * AI routes with Cache API response caching.
 *
 * Caches AI responses for identical inputs to reduce:
 *  1. External API costs (fewer calls to OpenAI/Anthropic/Google)
 *  2. Worker CPU time (skip expensive AI calls on cache hit)
 *
 * Cache TTL: 300 seconds (5 minutes) for most operations.
 * Uses Cache API (free, unlimited) instead of KV.
 *
 * KV savings: ~3,000 writes/day → 0 writes/day
 */

import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { authMiddleware } from '../../middleware/auth.js';
import { AIService, getProvider, type ChatMessage } from '../../services/ai.js';
import { cached, aiCacheKey } from '../../lib/cache.js';
import { createRateLimitGuard } from '../../middleware/rate-limit.js';

export const aiRouter = new Hono<{ Bindings: Bindings }>();
aiRouter.use('*', authMiddleware);

// Apply AI-specific rate limiting (30 requests/minute per user)
aiRouter.use('*', createRateLimitGuard('ai_requests'));

function ai(c: { env: Bindings }) {
  return new AIService(getProvider(c.env));
}

/** Cache TTL for AI responses: 5 minutes. */
const AI_CACHE_TTL = 300;

// --- Requirement analysis (cached) ---
aiRouter.post('/clarify', async (c) => {
  const body = parse(z.object({ requirement_text: z.string().min(1) }), await c.req.json());
  const key = aiCacheKey('clarify', body.requirement_text);
  const result = await cached(key, AI_CACHE_TTL, () =>
    ai(c).clarifyRequirement(body.requirement_text),
  );
  return c.json({ result });
});

aiRouter.post('/split', async (c) => {
  const body = parse(
    z.object({ requirement_text: z.string().min(1), type: z.string().optional() }),
    await c.req.json(),
  );
  const key = aiCacheKey('split', `${body.type ?? 'feature'}:${body.requirement_text}`);
  const result = await cached(key, AI_CACHE_TTL, () =>
    ai(c).splitRequirement(body.requirement_text, body.type),
  );
  return c.json({ result });
});

aiRouter.post('/analyze', async (c) => {
  const body = parse(z.object({ text: z.string().min(1) }), await c.req.json());
  const key = aiCacheKey('analyze', body.text);
  const result = await cached(key, AI_CACHE_TTL, () =>
    ai(c).analyzeRequirement(body.text),
  );
  return c.json({ result });
});

aiRouter.post('/generate-test-cases', async (c) => {
  const body = parse(
    z.object({ requirement_text: z.string().min(1), test_type: z.string().optional() }),
    await c.req.json(),
  );
  const key = aiCacheKey('test-cases', `${body.test_type ?? 'functional'}:${body.requirement_text}`);
  const result = await cached(key, AI_CACHE_TTL, () =>
    ai(c).generateTestCases(body.requirement_text, body.test_type),
  );
  return c.json({ result });
});

// --- Chat (NOT cached — conversational, unique each time) ---
aiRouter.post('/chat', async (c) => {
  const body = parse(z.object({
    messages: z.array(z.object({ role: z.string(), content: z.string() })),
  }), await c.req.json());
  const result = await ai(c).chat(body.messages as ChatMessage[]);
  return c.json({ result });
});

// --- Brainstorm (NOT cached — free-form, unique each time) ---
aiRouter.post('/brainstorm', async (c) => {
  const body = parse(
    z.object({ topic: z.string().min(1), context: z.string().optional() }),
    await c.req.json(),
  );
  const messages: ChatMessage[] = [
    { role: 'system', content: '你是一个研发团队的AI助手，帮助用户进行头脑风暴。请用中文回答。' },
    { role: 'user', content: body.context ? `背景：${body.context}\n\n话题：${body.topic}` : body.topic },
  ];
  const result = await ai(c).chat(messages);
  return c.json({ result });
});

// --- Effort estimation (cached — same input = same estimate) ---
aiRouter.post('/estimate-effort', async (c) => {
  const body = parse(z.object({ text: z.string().min(1) }), await c.req.json());
  const key = aiCacheKey('estimate', body.text);
  const result = await cached(key, AI_CACHE_TTL, async () => {
    const messages: ChatMessage[] = [
      { role: 'system', content: '你是一个经验丰富的项目经理。估算完成此任务所需的工作量。以JSON返回 {story_points, hours_low, hours_high, complexity, assumptions:[]}。' },
      { role: 'user', content: body.text },
    ];
    return ai(c).chat(messages);
  });
  return c.json({ result });
});
