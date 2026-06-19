/**
 * Cloudflare bindings + app-wide context types.
 *
 * Mirrors the Python backend's settings/database/session/observability
 * concepts onto Workers-native services:
 *  - DB    -> D1 (SQLite)              replaces SQLAlchemy + Postgres/SQLite
 *  - KV    -> KV namespace            cache, sessions, rate-limit counters
 *  - R2    -> R2 bucket                replaces local uploads/ for attachments
 *  - QUEUE -> Queue producer          replaces scheduler/background tasks
 */

/** All Cloudflare bindings available to the Worker. */
export interface Bindings {
  // --- D1 database (primary data store) ---
  DB: D1Database;

  // --- KV namespace (cache, sessions, idempotency keys, rate limits) ---
  KV: KVNamespace;

  // --- R2 bucket (attachment storage, replacing local uploads/) ---
  R2: R2Bucket;

  // --- Queue producer (async work: AI jobs, notifications, webhooks) ---
  // NOTE: Queue is optional; only present when queue resource is configured.
  QUEUE?: Queue<QueueMessage>;

  // --- Secrets & vars (set via wrangler secret / [vars]) ---
  JWT_SECRET: string;
  AI_DEFAULT_PROVIDER: string;
  LOG_LEVEL: string;

  // AI provider credentials (optional depending on configured provider)
  AI_OPENAI_API_KEY?: string;
  AI_OPENAI_API_BASE?: string;
  AI_OPENAI_MODEL?: string;
  AI_ANTHROPIC_API_KEY?: string;
  AI_ANTHROPIC_API_BASE?: string;
  AI_ANTHROPIC_MODEL?: string;
  AI_GOOGLE_API_KEY?: string;
  AI_GOOGLE_MODEL?: string;

  // GitHub OAuth (optional)
  GITHUB_CLIENT_ID?: string;
  GITHUB_CLIENT_SECRET?: string;
}

/** Messages pushed to the async queue. */
export interface QueueMessage {
  type:
    | 'ai_agent_step'
    | 'send_notification'
    | 'deliver_webhook'
    | 'automation_run'
    | 'sprint_snapshot';
  payload: Record<string, unknown>;
}

/** Per-request app context (injected into Hono context variables). */
export interface AppContext {
  /** Cloudflare bindings. */
  env: Bindings;
  /** Authenticated user, present after auth middleware. */
  user?: AuthUser;
  /** Correlation id for log tracing. */
  requestId: string;
}

/** The authenticated user, decoded from the JWT. */
export interface AuthUser {
  id: string;
  username: string;
  email: string;
  role: string;
}
