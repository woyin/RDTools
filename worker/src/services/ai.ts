/**
 * AI service — multi-provider LLM access.
 *
 * Mirrors backend/app/ai/service.py + providers/. Uses fetch() for HTTP,
 * which is native to the Workers runtime. Supports OpenAI-compatible,
 * Anthropic, and Google (Gemini) providers.
 */

import type { Bindings } from '../lib/bindings.js';

export interface ChatMessage {
  role: 'system' | 'user' | 'assistant';
  content: string;
}

export interface AIProvider {
  chat(messages: ChatMessage[], opts?: { temperature?: number; maxTokens?: number }): Promise<string>;
}

/** OpenAI-compatible provider (also covers local/Ollama + OpenRouter). */
class OpenAIProvider implements AIProvider {
  constructor(
    private apiKey: string,
    private apiBase: string,
    private model: string,
  ) {}

  async chat(messages: ChatMessage[], opts: { temperature?: number; maxTokens?: number } = {}): Promise<string> {
    const res = await fetch(`${this.apiBase}/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify({
        model: this.model,
        messages,
        temperature: opts.temperature ?? 0.7,
        max_tokens: opts.maxTokens ?? 4096,
      }),
    });
    if (!res.ok) throw new Error(`OpenAI error ${res.status}: ${await res.text()}`);
    const data = (await res.json()) as any;
    return data.choices?.[0]?.message?.content ?? '';
  }
}

/** Anthropic Claude provider. */
class AnthropicProvider implements AIProvider {
  constructor(
    private apiKey: string,
    private apiBase: string,
    private model: string,
  ) {}

  async chat(messages: ChatMessage[], opts: { temperature?: number; maxTokens?: number } = {}): Promise<string> {
    const system = messages.filter((m) => m.role === 'system').map((m) => m.content).join('\n\n');
    const conv = messages.filter((m) => m.role !== 'system');
    const res = await fetch(`${this.apiBase}/v1/messages`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': this.apiKey,
        'anthropic-version': '2023-06-01',
      },
      body: JSON.stringify({
        model: this.model,
        system: system || undefined,
        messages: conv.map((m) => ({ role: m.role, content: m.content })),
        temperature: opts.temperature ?? 0.7,
        max_tokens: opts.maxTokens ?? 4096,
      }),
    });
    if (!res.ok) throw new Error(`Anthropic error ${res.status}: ${await res.text()}`);
    const data = (await res.json()) as any;
    return data.content?.[0]?.text ?? '';
  }
}

/** Google Gemini provider. */
class GoogleProvider implements AIProvider {
  constructor(private apiKey: string, private model: string) {}

  async chat(messages: ChatMessage[], opts: { temperature?: number; maxTokens?: number } = {}): Promise<string> {
    const system = messages.filter((m) => m.role === 'system').map((m) => m.content).join('\n\n');
    const conv = messages.filter((m) => m.role !== 'system');
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${this.model}:generateContent?key=${this.apiKey}`;
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        systemInstruction: system || undefined,
        contents: conv.map((m) => ({
          role: m.role === 'assistant' ? 'model' : 'user',
          parts: [{ text: m.content }],
        })),
        generationConfig: {
          temperature: opts.temperature ?? 0.7,
          maxOutputTokens: opts.maxTokens ?? 4096,
        },
      }),
    });
    if (!res.ok) throw new Error(`Google error ${res.status}: ${await res.text()}`);
    const data = (await res.json()) as any;
    return data.candidates?.[0]?.content?.parts?.[0]?.text ?? '';
  }
}

const PROVIDER_FACTORIES: Record<string, (env: Bindings) => AIProvider> = {
  anthropic: (env) => new AnthropicProvider(
    env.AI_ANTHROPIC_API_KEY!, env.AI_ANTHROPIC_API_BASE || 'https://api.anthropic.com', env.AI_ANTHROPIC_MODEL || 'claude-sonnet-4-20250514',
  ),
  google: (env) => new GoogleProvider(env.AI_GOOGLE_API_KEY!, env.AI_GOOGLE_MODEL || 'gemini-1.5-pro'),
  openai: (env) => new OpenAIProvider(
    env.AI_OPENAI_API_KEY || '', env.AI_OPENAI_API_BASE || 'https://api.openai.com/v1', env.AI_OPENAI_MODEL || 'gpt-4o',
  ),
};

/** Resolve the configured provider from bindings. */
export function getProvider(env: Bindings): AIProvider {
  const name = env.AI_DEFAULT_PROVIDER || 'openai';
  return (PROVIDER_FACTORIES[name] ?? PROVIDER_FACTORIES.openai)(env);
}

/** Parse a JSON response from the LLM, with fallback to raw. */
export function parseJson(raw: string): Record<string, unknown> {
  try {
    return JSON.parse(raw);
  } catch {
    return { raw_response: raw };
  }
}

/** Common AI operations mirroring backend AIService methods. */
export class AIService {
  constructor(private provider: AIProvider) {}

  async clarifyRequirement(text: string): Promise<unknown> {
    const messages: ChatMessage[] = [
      { role: 'system', content: '你是一个专业的需求分析师。分析给定需求描述，找出模糊、不完整或可能产生歧义的部分，提出澄清建议。以JSON返回 {questions:[...], suggestions:[...]}。' },
      { role: 'user', content: text },
    ];
    return parseJson(await this.provider.chat(messages, { temperature: 0.3 }));
  }

  async splitRequirement(text: string, type = 'feature'): Promise<unknown> {
    const messages: ChatMessage[] = [
      { role: 'system', content: `你是一个敏捷教练。将以下${type}需求拆分为更小、可交付的子任务/故事。以JSON返回 {items:[{title, description, acceptance_criteria}]}。` },
      { role: 'user', content: text },
    ];
    return parseJson(await this.provider.chat(messages, { temperature: 0.3 }));
  }

  async generateTestCases(text: string, testType = 'functional'): Promise<unknown> {
    const messages: ChatMessage[] = [
      { role: 'system', content: `你是测试工程师。根据需求生成${testType}测试用例。以JSON返回 {test_cases:[{title, steps, expected_result, priority}]}。` },
      { role: 'user', content: text },
    ];
    return parseJson(await this.provider.chat(messages, { temperature: 0.4 }));
  }

  async analyzeRequirement(text: string): Promise<unknown> {
    const messages: ChatMessage[] = [
      { role: 'system', content: '你是需求分析专家。从完整性/一致性/可测性/可行性评估需求。以JSON返回 {completeness:0-10, consistency:0-10, testability:0-10, feasibility:0-10, issues:[...], recommendations:[...]}。' },
      { role: 'user', content: text },
    ];
    return parseJson(await this.provider.chat(messages, { temperature: 0.3 }));
  }

  async chat(messages: ChatMessage[]): Promise<string> {
    return this.provider.chat(messages);
  }
}
