import { Hono } from 'hono';
import { z } from 'zod';
import type { Bindings } from '../../lib/bindings.js';
import { parse } from '../../lib/validate.js';
import { authMiddleware } from '../../middleware/auth.js';
import { AIService, getProvider, type ChatMessage } from '../../services/ai.js';

export const aiRouter = new Hono<{ Bindings: Bindings }>();
aiRouter.use('*', authMiddleware);

function ai(c: { env: Bindings }) {
  return new AIService(getProvider(c.env));
}

// --- Requirement analysis ---
aiRouter.post('/clarify', async (c) => {
  const body = parse(z.object({ requirement_text: z.string().min(1) }), await c.req.json());
  return c.json({ result: await ai(c).clarifyRequirement(body.requirement_text) });
});

aiRouter.post('/split', async (c) => {
  const body = parse(z.object({ requirement_text: z.string().min(1), type: z.string().optional() }), await c.req.json());
  return c.json({ result: await ai(c).splitRequirement(body.requirement_text, body.type) });
});

aiRouter.post('/analyze', async (c) => {
  const body = parse(z.object({ text: z.string().min(1) }), await c.req.json());
  return c.json({ result: await ai(c).analyzeRequirement(body.text) });
});

aiRouter.post('/generate-test-cases', async (c) => {
  const body = parse(z.object({ requirement_text: z.string().min(1), test_type: z.string().optional() }), await c.req.json());
  return c.json({ result: await ai(c).generateTestCases(body.requirement_text, body.test_type) });
});

// --- Chat ---
aiRouter.post('/chat', async (c) => {
  const body = parse(z.object({
    messages: z.array(z.object({ role: z.string(), content: z.string() })),
  }), await c.req.json());
  const result = await ai(c).chat(body.messages as ChatMessage[]);
  return c.json({ result });
});

// --- Brainstorm (free-form) ---
aiRouter.post('/brainstorm', async (c) => {
  const body = parse(z.object({ topic: z.string().min(1), context: z.string().optional() }), await c.req.json());
  const messages: ChatMessage[] = [
    { role: 'system', content: '你是一个研发团队的AI助手，帮助用户进行头脑风暴。请用中文回答。' },
    { role: 'user', content: body.context ? `背景：${body.context}\n\n话题：${body.topic}` : body.topic },
  ];
  const result = await ai(c).chat(messages);
  return c.json({ result });
});

// --- Effort estimation ---
aiRouter.post('/estimate-effort', async (c) => {
  const body = parse(z.object({ text: z.string().min(1) }), await c.req.json());
  const messages: ChatMessage[] = [
    { role: 'system', content: '你是一个经验丰富的项目经理。估算完成此任务所需的工作量。以JSON返回 {story_points, hours_low, hours_high, complexity, assumptions:[]}。' },
    { role: 'user', content: body.text },
  ];
  return c.json({ result: await ai(c).chat(messages) });
});
