# Architecture & Design

Updated: 2026-11-20. RDTools is a Go-backed, AI-native R&D project management platform targeting everyday traditional and agile project management (work items, time tracking, capacity planning, dependencies, custom workflows, boards, sprints, defects, reports, MCP tools, and controlled AI workflows). Jira data import is excluded.

For the full Go migration completion status, route/MCP coverage, and remaining external verification boundaries, see [final-acceptance.md](plans/2026-11-18-full-go/final-acceptance.md) and [backend-go/README.md](../backend-go/README.md).

## 1. Tech Stack

| Layer | Technology |
|-------|------------|
| Backend Language | Go 1.26 (`backend-go/go.mod`) |
| HTTP Server | Go standard `net/http` (`http.ServeMux`) |
| Database Driver | `github.com/jackc/pgx/v5` (`pgxpool`) |
| Migrations | Native Go/SQL engine (`backend-go/internal/migrate`, 88 revisions through `20261120_0041`) |
| Frontend | React 19 + TypeScript + Vite + Tailwind CSS 4 + Recharts + React Router v7 |
| Database | PostgreSQL 17 (isolated per-test schemas for Go integration & Playwright E2E) |
| Cache / Event Hints | Redis 7 (optional; database polling remains source of truth) |
| AI Providers | Multi-provider native adapters: `openai` (and OpenAI-compatible gateways), `anthropic`, `google`, `local` |
| MCP Server | Native Go JSON-RPC 2.0 (`backend-go/internal/mcp` & `cmd/mcp`, 103 tools over HTTP, SSE, and stdio) |

---

## 2. Backend Module & Binary Architecture

### Binaries (`backend-go/cmd/`)

```
backend-go/cmd/
  server/          # Single multi-role binary: api | worker | scheduler | readiness
  migrate/         # Native Go/SQL schema migration CLI (up / down / status; honors alembic_version)
  admin/           # Administrator bootstrap CLI (create-admin)
  mcp/             # Standalone MCP server (stdio / HTTP / SSE)
  e2e-bootstrap/   # Isolated-schema Go E2E fixture & server runner for Playwright
  core-journey/    # Go-only core journey verification CLI
  codecheck/       # Zero-dependency Go AST cyclomatic complexity (<= 25) & GoDoc gate
```

### Internal Packages (`backend-go/internal/`)

```
backend-go/internal/
  api/             # HTTP handlers, Server.Handler() ServeMux, SPA FrontendHandler, embedded openapi.json
  store/           # PostgreSQL persistence, transactions, CAS, receipts, workitem write side effects
  authz/           # Role & project permission matrix enforcement
  security/        # Password hashing, JWT (auth_epoch/ver), TOTP MFA
  config/          # RDTOOLS_* environment variable configuration and production guards
  ai/              # OpenAI/Local/Anthropic/Google native clients, budget math, JSON schema guards
  aicomplete/      # Compatibility adapter delegating to internal/ai
  mcp/             # 103 MCP tools, default-deny tool policy registry, HTTP/SSE/stdio transports
  execution/       # Durable job leasing, recovery, AI automation, report draft & agent/code-agent handlers
  scheduler/       # Daily snapshot, AI health, workspace sweep, and integration delivery loops
  emailoutbox/     # Persistent SMTP outbox worker managed by API lifecycle
  outboundhttp/    # SSRF / DNS-rebinding-safe outbound HTTP client (OAuth, webhooks, open_pr)
  rql/             # Recursive-descent RQL lexer/parser -> parameterized PostgreSQL compiler
  migrate/         # 88 embedded SQL/Go revisions with advisory lock and non-destructive downgrade guards
```

### Router Registration & OpenAPI

All HTTP routes are mounted in `backend-go/internal/api/server.go` (`(*Server).Handler()`), normalizing trailing slashes on top-level `/api/v1/<resource>` paths, resolving `GET /api/v1/work-items/by-key/{key}` before generic item tails, and serving embedded OpenAPI 3 routes (`GET|HEAD /openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`). `api.FrontendHandler` serves built Vite assets from `./static` with SPA fallback while bypassing API, MCP, OpenAPI, `/health*`, and `/metrics` paths.

---

## 3. Database Design

### Overview

The core management domain uses `work_items` as the single issue entity (legacy `/requirements` and `/issues` CRUD routes return authenticated `410`). `WorkItem` carries project key/number (`{KEY}-{N}` with retained aliases on cross-project moves), fractional `rank`, story points, labels, resolution, estimates, source context, and optimistic `revision`. `SprintItem` stores sprint membership plus executor/reviewer separately from `WorkItem.owner_id`.

### Native PostgreSQL Types & EAV

- Primary/foreign keys use native PostgreSQL `UUID`.
- Custom fields use an Entity-Attribute-Value (`custom_fields` + `custom_field_values`) schema with typed columns (`value_text`, `value_number`, `value_date`, `value_json`).
- Migrations recognize existing `alembic_version` tables, run under a session advisory lock, and enforce data-loss guards on downgrades (for example, refusing `20261120_0041` downgrade while NULL-project jobs exist and refusing `20261117_0040` downgrade while receipts, evidence, or feedback exist).

---

## 4. Authentication & Authorization

### JWT Tokens & MFA

Authentication uses JWT tokens signed and verified via `github.com/golang-jwt/jwt/v5`:

- Default lifetime: `1440` minutes (`RDTOOLS_AUTH__JWT_EXPIRE_MINUTES`).
- Tokens carry `ver` (`auth_epoch`); changing password increments `auth_epoch` and invalidates prior tokens. Missing `ver` is rejected.
- MFA-enabled accounts receive a limited MFA pending token on password login until `POST /api/v1/auth/mfa/verify` completes; pending tokens cannot access ordinary APIs.
- Public registration is controlled by `RDTOOLS_AUTH__ALLOW_REGISTRATION` (disabled in production Compose).

### Role Hierarchy & Permission Matrix

- Roles: `owner > admin > member > viewer`.
- Fine-grained overrides live in `role_permissions` (`project_id`, `role`, `resource`, `action`) and are evaluated centrally by `backend-go/internal/authz` against built-in role defaults.
- Membership is enforced via `project_members` and `team_members`.

---

## 5. AI Architecture

### Native Providers & Budget Governance

`backend-go/internal/ai` implements native non-streaming HTTP clients for:

- `openai` (OpenAI and OpenAI-compatible gateways via `RDTOOLS_AI__OPENAI__*` or `RDTOOLS_AI__PROVIDERS__OPENAI__*`)
- `anthropic` (Messages API)
- `google` (Gemini `generateContent` API)
- `local` (default `http://localhost:11434/v1`)

Project AI budgets are reserved inside row-locked PostgreSQL transactions (`SELECT ... FOR UPDATE`), settled with actual usage in `ai_usage_records`, or released on upstream/validation failure. Unknown model pricing refuses USD budgets with `429 ai_budget_requires_known_pricing` instead of treating cost as zero.

### Non-Production Stubs & Live Calls

`RDTOOLS_AI_STUB_RESPONSES` / `RDTOOLS_AI__STUB_RESPONSES` are strictly restricted to non-production environments (`config.Load()` refuses startup if enabled when `RDTOOLS_APP__ENVIRONMENT=production`). Real provider clients refuse calls when stub mode is active.

---

## 6. Integration, Execution, Scheduler & MCP

### Inbound Webhooks & Outbound Safety

- Public receiver: `POST /api/v1/integrations/webhooks/{integration_id}/{token}` validates URL token, optional signature, and repository match, persisting deduplicated delivery receipts before async worker/scheduler consumption.
- All outbound HTTP calls (OAuth callbacks/exchanges, outbound webhooks, IM integration, and approved remote `open_pr`) dial through `backend-go/internal/outboundhttp.Client`, blocking non-HTTP(S) schemes, userinfo, redirects, and private/non-global DNS targets with pinned IP dialing against DNS rebinding.

### Durable Execution Worker & Scheduler

- `rdtools-server worker` leases jobs from `execution_jobs` / `execution_attempts` with fencing (`lease_token`), executes maintenance tasks (`daily_snapshot`, `ai_health`, `workspace_sweep`), AI automations, project report drafts, managed agent multi-turn loops, coding agent runs, and approval-gated `approval_resume` effects (`create_test_case`, authorized `remote_publish=true` `open_pr`). Projectless managed agent jobs (`project_id IS NULL`) are supported and recovered safely on lease expiry.
- `rdtools-server scheduler` enqueues periodic maintenance/AI automation intents and runs the integration delivery inbox loop + TTL cleanup.
- `rdtools-server api` also runs the persistent `email_outbox` SMTP sender on a dedicated single connection when `RDTOOLS_EMAIL__SMTP_HOST` and `RDTOOLS_EMAIL__SMTP_FROM` are configured.

### Go MCP Server

`backend-go/internal/mcp` exposes 103 tools mapped 1:1 to `internal/mcp/testdata/tool_catalog.json` over Streamable HTTP (`/mcp`), SSE (`/sse`), and `rdtools-mcp -transport stdio`. Every tool is registered in `policy.go` with default-deny authorization, polymorphic parent checks, and collection project-scope pre-filtering.

---

## 7. Testing & Verification Strategy

- **Go unit & isolated PostgreSQL tests**: Each PG test connects to `RDTOOLS_TEST_DATABASE_URL`, creates a unique temporary schema, runs all 88 revisions via `migrate.Run(ctx, conn, schema, "up", "head")`, and drops the schema in `t.Cleanup`. Never touches `public` or `.env`.
- **Route & contract invariants**: `TestHandlerRegistersWholeMux` guards against Go `http.ServeMux` conflicts; `TestRouteDispatchInventory` asserts 537/537 dispatch coverage against `http-mounted.json`; `TestCatalogParity` asserts 103/103 MCP tools & policies.
- **Code quality gates**: `go run ./cmd/codecheck` enforces Go package docs, 100% exported & `cyc > 15` GoDoc coverage, and max cyclomatic complexity `<= 25` across non-migration packages; `frontend/eslint.config.js` enforces `complexity <= 20`.
- **Frontend**: `npm run generate:api-types` (reads `backend-go/internal/api/openapi.json` without Python), `npm run typecheck`, `npm run lint`, `npm run test` (Vitest), and `npm run test:e2e` (Playwright driven by pure Go `backend-go/cmd/e2e-bootstrap`).
- **Integrated verification**: `docs/plans/2026-09-28-jira-replacement/verify-all.sh`, `docs/ops/full-go/verify-compose.mjs`, and `docs/ops/full-go/verify-live-ai.mjs`.

---

## 8. Observability

The Go API server provides built-in observability without external runtime dependencies:

- **Prometheus Metrics (`GET /metrics`)**: Exposes HTTP request counters, latency histograms, error counters, active connection gauge, and `process_uptime_seconds` (toggleable via `RDTOOLS_OBSERVABILITY__METRICS_ENABLED`, default `true`).
- **Health Checks**: `/healthz` (ok), `/health`, `/health/liveness`, `/health/readiness` (verifies PostgreSQL connectivity when `RDTOOLS_OBSERVABILITY__HEALTH_CHECK_DB=true`), and `/health/version` (reports `RDTOOLS_BUILD_COMMIT`).
- **Native readiness probe**: `rdtools-server readiness` checks `/health/readiness` using Go `net/http` for container `HEALTHCHECK` without needing `curl` or Python.
