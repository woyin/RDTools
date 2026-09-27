# Architecture & Design

AI delivery capability status (2026-09-26, baseline `672c329`): domain models and
independent review are present, but the durable worker, isolated coding executor,
external PR publication, CI evidence, and work-item acceptance are not yet an
accepted end-to-end workflow. `open_pr` currently creates a local sandbox commit;
the lifecycle benchmark is a function-composition simulation, not a deployment test.
See the [current gap evidence](plans/2026-09-26-ai-native-gap-closure/00-gap-analysis.md)
and [implementation plan](plans/2026-09-26-ai-native-gap-closure/README.md).

## 1. Tech Stack

| Layer | Technology |
|-------|------------|
| Backend Language | Python 3.14 |
| Web Framework | FastAPI |
| ORM | SQLAlchemy 2.0 (async) |
| Migrations | Alembic |
| Validation | Pydantic v2 |
| Frontend | React 19 |
| Styling | Tailwind CSS 4 |
| Charts | Recharts |
| Routing | React Router v7 |
| Database (dev) | SQLite |
| Database (prod) | PostgreSQL |
| AI | Multi-provider: OpenAI, Anthropic, Google, Local/Ollama |

---

## 2. Domain Module Architecture

### Directory Pattern

Each domain lives under `backend/app/<domain>/` with the following files:

```
backend/app/<domain>/
  __init__.py      # Package init
  schemas.py       # Pydantic request/response models
  service.py       # Business logic
  router.py        # FastAPI route handlers
```

### Router Registration

All routers are registered in `backend/app/main.py` with a shared prefix:

```python
API_PREFIX = "/api/v1"
app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(work_items_router, prefix=API_PREFIX)
# ... etc
```

### Dependency Injection

Two primary dependencies are injected across routers:

- `get_db` — Provides an `AsyncSession` managed via `async_sessionmaker` with automatic commit/rollback.
- `get_current_user` — Extracts and validates the JWT from `Authorization: Bearer <token>`, returning the `User` model.

---

## 3. Database Design

### Overview

The schema spans 20+ tables across five sub-projects (SP1–SP5):

- **SP1**: Work item extensions, custom fields, saved filters, time logs
- **SP2**: AI schedule suggestions, risk alerts
- **SP3**: Sprint snapshots, dashboards, dashboard widgets
- **SP4**: Integrations, integration events, outbound webhooks, webhook delivery logs
- **SP5**: Attachments, notification preferences, audit logs

### GUID Type

A portable `GUID` TypeDecorator is used for primary and foreign keys:

```python
class GUID(TypeDecorator):
    impl = String(32)

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(String(32))
```

- PostgreSQL: native `UUID` type
- SQLite: `CHAR(32)` stored as hex strings

### EAV Pattern for Custom Fields

Custom fields use an Entity-Attribute-Value (EAV) pattern:

- **`custom_fields`** — Defines fields per project (name, key, type, options, required, etc.)
- **`custom_field_values`** — Stores actual values per work item with typed columns:
  - `value_text`, `value_number`, `value_date`, `value_json`

### WorkItem Extensions

The `work_items` table was extended in SP1 with:

- `start_date` (Date)
- `original_estimate` (Float)
- `remaining_estimate` (Float)
- `completion_percentage` (Float, default `0.0`)

---

## 4. Authentication & Authorization

### JWT Tokens

Authentication uses JWT tokens generated and verified via `python-jose`:

- Token lifetime is configurable.
- Returned as `{access_token: string, token_type: "bearer"}` after login or OAuth callback.
- Passed in the `Authorization: Bearer <token>` header.

### Role Hierarchy

Roles are ordered by privilege level:

```
owner > admin > member > viewer
```

### Permission Matrix

Fine-grained permissions are stored in the `RolePermission` table with:

- `role` (string)
- `resource` (enum: project, work_item, requirement, etc.)
- `action` (enum: create, read, update, delete, manage)

### Project Context

Membership is enforced via:

- `ProjectMember` — Links users to projects with a role.
- `TeamMember` — Links users to teams with a `TeamRole`.

---

## 5. AI Architecture

### Provider Pattern

All AI providers implement a common `AIProvider` base class:

- `OpenAIProvider`
- `AnthropicProvider`
- `GoogleAIProvider`
- `LocalProvider` (Ollama / local models)

The active provider is selected at runtime from `settings.ai.default_provider`.

### Feature-Level Overrides

Individual AI features can override the default provider via config or constructor injection.

### Caching

`AIContextManager` caches project and sprint contexts with a 5-minute TTL to reduce repeated database queries and LLM context preparation.

### Streaming

The `/ai/stream` endpoint returns a `StreamingResponse` with `media_type="text/event-stream"`, yielding SSE chunks from the provider's `stream_completion` method.

### Graceful Degradation

When a JSON response is expected but parsing fails, the system falls back to a `raw_response` wrapper instead of raising an error, ensuring the UI always receives usable data.

---

## 6. Integration Architecture

### Inbound Webhooks

- Public endpoint: `POST /integrations/webhooks/{id}/{token}`
- No authentication header required; security is via the URL token.
- The token is compared against `Integration.webhook_token` in the database.
- A configured `webhook_secret` additionally verifies the provider signature; a configured repository is matched before the receipt is stored.
- The endpoint stores a deduplicated, redacted delivery receipt and returns without running Git/CI/IM handlers. The execution worker processes inbox rows with retryable and dead-letter states; expired leases recover after worker interruption.
- Set `RDTOOLS_EXECUTION__WEBHOOK_PROCESSING_ENABLED=false` to pause only the inbox consumer while preserving received rows; normal execution jobs continue.

### Git Integration

Commit messages can reference work items using the pattern:

```
RD-123 #resolve description
```

The Git integration service parses push and pull request events to update linked work items.

### CI/CD Integration

Build events from GitHub Actions and Jenkins are normalized into a `BuildStatusEvent` before processing, providing a unified internal representation regardless of source platform.

### IM Integration

Instant messaging platforms receive platform-specific card formats:

- **Feishu**: card format
- **DingTalk**: markdown
- **Slack**: block kit

Commands embedded in messages are parsed and routed to the appropriate handler.

### Outbound Webhooks

- **Signing**: HMAC-SHA256 signature in the `X-Webhook-Signature` header.
- **Retry**: Up to 3 delivery attempts.
- **Logging**: All delivery attempts are recorded in `WebhookDeliveryLog` with payload, status code, response body, and success flag.

---

## 7. Audit Log Design

### Append-Only Model

`AuditLog` inherits from `Base` directly, **not** `BaseModelMixin`. This means:

- No `updated_at` column (append-only by design)
- No in-place updates allowed

### Fields

| Field | Type | Description |
|-------|------|-------------|
| `id` | GUID | Primary key |
| `user_id` | GUID | Acting user (nullable) |
| `action` | String(100) | Action performed |
| `entity_type` | String(50) | Target entity type |
| `entity_id` | String(36) | Target entity ID |
| `changes` | Text | JSON diff of changes |
| `ip_address` | String(45) | Client IP |
| `user_agent` | String(500) | Client user agent |
| `created_at` | DateTime | Timestamp |

### Access Control

Audit log endpoints (`GET /audit-logs`, `GET /audit-logs/{id}`) are **admin-only** (`role == "admin"`).

---

## 8. Testing Strategy

### Test Infrastructure

| Component | Approach |
|-----------|----------|
| Database | SQLite in-memory via `create_async_engine("sqlite+aiosqlite:///:memory:")` |
| AI Provider | `MockProvider` (no real API calls) |
| HTTP Client | `httpx.ASGITransport` for router-level integration tests |
| Async Tests | `pytest-asyncio` |

### Shared Fixtures

`conftest.py` provides reusable fixtures:

- `db_session` — Fresh in-memory database per test
- `seed_user` — Pre-created user for authentication overrides
- `seed_project` — Pre-created project linked to the seed user
- `app_client` — FastAPI app with `get_db` and `get_current_user` overridden

### Test Suite

The suite covers domain services, API routes, MCP tools, and application infrastructure. CI requires the complete `pytest` suite to pass. Run the repository validation commands for the current test total and coverage because those values change with each test addition.

---

## 9. Application Lifecycle

The app uses FastAPI's `lifespan` context manager:

1. On startup: imports all models (for Alembic/SQLAlchemy metadata) and calls `init_db()`.
2. On shutdown: logs shutdown message.

CORS middleware is configured from `settings.app.cors_origins`, allowing cross-origin requests in development.

---

## 10. Observability

### Overview

The system includes a comprehensive, dependency-free observability stack under
`app/core/observability/`:

| Component | Purpose |
|-----------|---------|
| **Structured JSON Logging** | One-line JSON log records with request correlation IDs, user context, and source location |
| **Metrics Collection** | Self-contained Prometheus-compatible metrics (Counter, Gauge, Histogram) with `/metrics` endpoint |
| **Request Tracing Middleware** | X-Request-ID generation/propagation, timing measurement, structured error responses |
| **Database Instrumentation** | SQLAlchemy event hooks for query timing and slow query detection |
| **Health Checks** | `/health`, `/health/liveness`, `/health/readiness` endpoints with DB connectivity |

### Structured Logging

All log records are emitted as single-line JSON with the following fields:

```json
{
  "timestamp": "2026-06-14T06:09:35.390Z",
  "level": "INFO",
  "logger": "app.main",
  "message": "RDTools API started",
  "service": "rdtools",
  "request_id": "3520b90f...",
  "module": "main",
  "line": 88
}
```

Request-scoped context (request_id, correlation_id, user_id) is propagated
via `contextvars` and automatically injected into every log record within
that request's scope.

### Metrics

The `/metrics` endpoint exposes Prometheus-format metrics including:

- `http_requests_total{method, endpoint, status}` — Request count
- `http_request_duration_seconds{method, endpoint}` — Latency histogram
- `http_errors_total{method, endpoint, status}` — Error count (4xx/5xx)
- `unhandled_exceptions_total{exception_type}` — Unhandled exception count
- `db_query_duration_seconds{operation}` — Database query latency
- `db_slow_queries_total{threshold_seconds}` — Slow query count
- `ai_requests_total{provider, operation, status}` — AI provider request count
- `ai_request_duration_seconds{provider, operation}` — AI provider latency
- `ai_tokens_total{provider, type}` — Token consumption
- `active_connections` — Current active connections gauge
- `process_uptime_seconds` — Process uptime

### Configuration

Observability is configured via `settings.observability`:

```python
class ObservabilityConfig(BaseModel):
    log_level: str = "INFO"
    json_logs: bool = True
    slow_query_threshold_seconds: float = 1.0
    log_all_queries: bool = False
    metrics_enabled: bool = True
    health_check_db: bool = True
```

Can be overridden via environment variables with `RDTOOLS_OBSERVABILITY__` prefix.

## 11. AI-Native Implementation Baseline

The task-level implementation plan lives in
[`docs/plans/2026-09-12-ai-native-implementation/`](plans/2026-09-12-ai-native-implementation/README.md)
(128 tasks, 6 work groups). Its [baseline record](plans/2026-09-12-ai-native-implementation/baseline.md)
pins the starting SHA, route/tool inventory, Alembic head, and full-check results.

Three existing compatibility semantics bind later tasks until their own task explicitly changes them:

1. **Work items without a project** keep their current visibility behavior; centralized read
   rules must not add a new gate for `project_id IS NULL` items.
2. **Empty API-key scope lists mean "no additional restriction"**, never "all projects"; effective
   access is the intersection of scope, role, and project/object permissions.
3. **The legacy mixed bulk endpoint** (`POST /work-items/bulk`) keeps its per-item partial-success
   error contract; the dedicated `PUT /work-items/bulk/status` endpoint is the all-or-nothing
   transition protocol. The two are not merged.
