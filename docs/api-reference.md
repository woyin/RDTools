# API Reference

Current contract notes (2026-11-20): All 537 mounted HTTP routes (529 application routes plus embedded `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` GET/HEAD routes) and all 103 MCP tools are served by the Go backend (`backend-go`). Project-scoped custom work item statuses, workload planning, dependency governance, the unified WorkItem/Milestone timeline, management reports, AI review drafts, project-scoped AI automation, and the 2026-11-17 AI workflow features are implemented. AI automation creates review drafts only; a person must confirm adoption or publication. The authenticated legacy `/issues` and `/requirements` CRUD endpoints return 410; use unified work items. Jira data import is outside the product scope.

Additional runtime endpoints (non-`/api/v1` prefix):

- `GET|HEAD /openapi.json`, `GET|HEAD /docs`, `GET|HEAD /docs/oauth2-redirect`, `GET|HEAD /redoc` — Embedded OpenAPI 3 schema and API documentation UIs
- `GET /healthz`, `GET /health`, `GET /health/liveness`, `GET /health/readiness`, `GET /health/version` — Liveness, PostgreSQL readiness, and build commit endpoints
- `GET /metrics` — Prometheus exposition endpoint (controlled by `RDTOOLS_OBSERVABILITY__METRICS_ENABLED`)
- `POST|GET /mcp`, `GET|POST /sse` — Go MCP server (103 policy-guarded tools; also available via `rdtools-mcp -transport stdio`)

## Base URL

| Environment | Base URL |
|---|---|
| Development | `http://localhost:8000/api/v1` |
| Production | Varies by deployment |

All endpoints documented below use the base URL as prefix. For example, the login endpoint is `POST http://localhost:8000/api/v1/auth/login`.

---

## Authentication

### JWT Bearer Token

Most endpoints require authentication via a JWT Bearer token in the `Authorization` header:

```
Authorization: Bearer <access_token>
```

### Login

```http
POST /auth/login
```

Request body:
```json
{
  "username": "string",
  "password": "string"
}
```

Response:
```json
{
  "access_token": "string",
  "token_type": "bearer"
}
```

### Public Endpoints

The following endpoint does **not** require authentication:

- `POST /integrations/webhooks/{id}/{token}` — Webhook receiver (validates URL token, configured provider signature/repository, and durably accepts a deduplicated inbox item)

### Admin-Only Endpoints

The following endpoints are restricted to admin users (`role == "admin"`):

- `GET /audit-logs`
- `GET /audit-logs/{audit_log_id}`

---

## Error Responses

Error responses preserve the standard JSON `detail` envelope (including FastAPI-compatible validation error arrays on 422):

```json
{
  "detail": "Error message string"
}
```

Common status codes:

| Status Code | Meaning |
|---|---|
| 400 | Bad Request |
| 401 | Unauthorized |
| 403 | Forbidden |
| 404 | Not Found |
| 409 | Conflict |
| 422 | Unprocessable Entity |
| 501 | Not Implemented |
| 502 | Bad Gateway |

---

## Work Item Workflow Statuses

Statuses are scoped to a project. `WorkItem.status` stores the stable status
key. Built-in statuses are created for each project; custom status keys use
lowercase slugs. Status categories are `todo`, `in_progress`, and `done` and
drive lifecycle behavior such as resolution defaults and sprint completion.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/workflows/statuses?project_id={uuid}` | List built-in and custom statuses in display order |
| `POST` | `/workflows/statuses` | Create a custom status (`project_id`, `key`, `name`, `category`, optional `position`) |
| `PUT` | `/workflows/statuses/{status_id}` | Rename, reorder, or deactivate a custom status |
| `GET` | `/workflows?project_id={uuid}&entity_type=work_item` | List transition rules |
| `POST` | `/workflows/` | Add a transition rule using status keys |

Built-in statuses cannot be deactivated. Custom statuses with work items cannot
be deactivated; the `409` response includes `work_item_count`. A custom status
must have an active transition rule to be used as a transition target. Board
columns accept a `statuses` array to map multiple keys; unmapped statuses are
returned in `GET /work-items/board` and remain visible on the project board.
RQL `status` matches either a key or its project display name, and
`statusCategory` matches the lifecycle category.

---

## Endpoints by Module

### Features

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/features` | Yes | Module feature flags (JR-B01). Returns `{module: bool}` for the 14 optional modules (insights, repos, traceability, gantt, lean_kanban, ai_agent, ai_sdlc, five_whys, value_map, pm_assessment, processes, defect_analysis, custom_dashboard, metrics). All default to `false`; admins enable them via `RDTOOLS_FEATURES__<MODULE>=true`. Hidden modules keep their backend routes; the frontend shows "模块未启用". |

### Auth

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/login` | No | Login with username and password |
| POST | `/auth/register` | No | Register a new user |
| GET | `/auth/me` | Yes | Get current authenticated user |
| GET | `/auth/microsoft/login` | No | Get Microsoft OAuth login URL |
| GET | `/auth/microsoft/callback` | No | Microsoft OAuth callback handler |
| GET | `/auth/oauth/github/callback` | No | GitHub OAuth callback handler |
| POST | `/auth/oauth/oidc/callback` | No | Generic OIDC callback handler |

### Work Items

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/work-items` | Yes | List work items with optional filters (`status`, `type`, `labels` — comma-separated label names, item matches any) |
| POST | `/work-items` | Yes | Create a new work item |
| POST | `/work-items/intake` | Yes | AI-assisted intake of a raw work item |
| POST | `/work-items/intake/preview` | Yes | Preview AI intake suggestion without saving |
| POST | `/work-items/import` | Yes | Bulk import work items from raw text |
| GET | `/work-items/{work_item_id}` | Yes | Get a single work item by ID |
| GET | `/work-items/by-key/{key}` | Yes | Resolve a work item key (PROJ-N, including pre-move aliases) to its item |
| PUT | `/work-items/{work_item_id}` | Yes | Update a work item |
| PATCH | `/work-items/{work_item_id}/status` | Yes | Update work item status with transition validation |
| POST | `/work-items/{work_item_id}/rank` | Yes | Place a work item before/after an anchor via fractional rank (JR-M04) |
| GET | `/work-items/{work_item_id}/transitions` | Yes | List status targets the current user can reach, with categories (JR-W01) |
| POST | `/work-items/bulk` | Yes | Bulk create, update, or delete work items |
| PUT | `/work-items/bulk/status` | Yes | Bulk update status for multiple work items |
| POST | `/work-items/bulk/edit` | Yes | Atomic bulk edit (status, owner, priority, labels, sprint, component); any failure rejects the whole batch with per-item reasons (JR-U07) |
| GET | `/work-items/{work_item_id}/children` | Yes | Get direct child work items |
| GET | `/work-items/{work_item_id}/tree` | Yes | Get full subtree rooted at a work item (BFS) |
| GET | `/work-items/{work_item_id}/links` | Yes | List links touching a work item in both directions, with endpoint briefs (JR-U01) |
| POST | `/work-items/{work_item_id}/links` | Yes | Create a link (`link_type`, `target_id`); self-links 422, duplicates 409 (JR-U01) |
| DELETE | `/work-items/{work_item_id}/links/{link_id}` | Yes | Remove a link that touches the work item (JR-U01) |

The current link handlers validate endpoint visibility but do not enforce the planned dependency write permission/cycle rules. JR-PM03 also verifies target-side read scope; do not treat a visible link endpoint as proof that dependency governance is complete.

### Custom Fields

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/custom-fields` | Yes | List custom fields for a project |
| POST | `/custom-fields` | Yes | Create a custom field |
| PUT | `/custom-fields/{field_id}` | Yes | Update a custom field |
| DELETE | `/custom-fields/{field_id}` | Yes | Delete a custom field |
| POST | `/custom-fields/work-items/{work_item_id}/values` | Yes | Set custom field values for a work item |
| GET | `/custom-fields/work-items/{work_item_id}/values` | Yes | Get custom field values for a work item |

### Filters / Saved Filters

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/filters/search` | Yes | Advanced search work items with conditions |
| POST | `/filters` | Yes | Save a new filter (`rql` preferred; legacy `conditions` still accepted) |
| GET | `/filters` | Yes | List saved filters (own + shared) |
| PUT | `/filters/{filter_id}` | Yes | Update a saved filter |
| DELETE | `/filters/{filter_id}` | Yes | Delete a saved filter |

### Project Timeline (JR-PM04)

The default project timeline reads WorkItems, WorkItemLinks, and project Milestones. It does not depend on the legacy `gantt` feature flag. Date edits use the normal WorkItem update endpoint with `expected_revision`; an item's optional `milestone_id` must reference a milestone from the same project.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/projects/{project_id}/timeline` | Yes | List visible work items, milestones, canonical blocker edges, and undated-item count |
| GET | `/gantt/projects/{project_id}/migration-report` | Yes | Report legacy task/dependency mappings, unmapped rows, and compatibility reasons |
| GET | `/gantt/projects/{project_id}/tasks` | Yes | Read retained legacy Gantt task rows |
| GET | `/gantt/projects/{project_id}/timeline` | Yes | Compatibility read of retained legacy Gantt rows plus canonical dependency projections |

Standalone legacy Gantt task creation returns `409`; a compatibility row may only reference an existing WorkItem. Legacy task edit/delete/reorder is read-only. New dependencies are written to WorkItemLink; unsupported historical dependencies remain compatibility-readable.

### RQL Search (JR-U05/JR-U06)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/search/work-items` | Yes | RQL search over visible work items (`{rql, page, page_size}`; syntax see `docs/rql.md`; errors return `{message, position}`) |
| GET | `/search/rql/suggest` | Yes | Suggest RQL field names or values (`?q=&field=`) |
| POST | `/search/work-items/export` | Yes | Export the current RQL query as CSV (permission-filtered, max 10000 rows) |

### Time Logs

TimeLog stores actual hours; WorkItem original/remaining estimates and story points are separate. List, summary, and write operations enforce access through the associated visible work item; recorded hours must be positive.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/time-logs` | Yes | Create a time log entry |
| GET | `/time-logs` | Yes | List time logs (optionally filtered by work item) |
| GET | `/time-logs/summary` | Yes | Get time summary for a work item |
| PUT | `/time-logs/{log_id}` | Yes | Update a time log entry |
| DELETE | `/time-logs/{log_id}` | Yes | Delete a time log entry |

### Project Planning and Management Reports

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/projects/{project_id}/workload?date_from=&date_to=` | Yes | Summarize member capacity and assigned work for a project date range |
| GET | `/projects/{project_id}/timeline` | Yes | Read canonical work item, milestone, and dependency schedule data |
| GET | `/reports/projects/{project_id}/management?date_from=&date_to=` | Yes | Reconcile project work, time, capacity, blockers, and defects for a date range |

### AI Assistant

#### Status

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/ai/status` | Public (`none`) | AI 可用性状态（configured/provider/model/api_host/embedding/stub_responses；永不返回 API Key） |

未配置模型时，其余 `/ai/*` 端点返回 `503`，响应体为 `{"code": "ai_not_configured", "message": "..."}`，且不会向上游模型服务发起请求；上游返回空内容时返回 `502 ai_empty_response`，不产生 AI Draft 记录。

#### Original Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/ai/clarify` | — | Retired: `410 endpoint_retired`; use `POST /work-items/{id}/ai/refinement-drafts` |
| POST | `/ai/split` | — | Retired: `410 endpoint_retired`; use `POST /work-items/{id}/ai/decomposition-drafts` |
| POST | `/ai/brainstorm` | — | Retired: `410 endpoint_retired`; use `POST /work-items/{id}/ai/refinement-drafts` |
| POST | `/ai/generate-test-cases` | — | Retired: `410 endpoint_retired` |
| POST | `/ai/chat` | Yes | General AI chat completion |

#### SP2 Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/ai/parse-requirements` | Yes | Parse raw text into structured requirements |
| POST | `/ai/analyze-requirement` | Yes | Deep analysis of a requirement |
| POST | `/ai/decompose-requirement` | Yes | Decompose a requirement by strategy |
| POST | `/ai/generate-stories` | Yes | Generate user stories from a requirement |
| POST | `/ai/generate-test-plan` | Yes | Generate a test plan for a requirement |
| POST | `/ai/analyze-test-coverage` | Yes | Analyze test coverage for a requirement |
| POST | `/ai/generate-acceptance-checklist` | Yes | Generate acceptance checklist for a work item |
| POST | `/ai/verify-acceptance` | Yes | Verify acceptance criteria for a work item |
| POST | `/ai/acceptance-report` | Yes | Generate acceptance report for a work item |
| POST | `/ai/suggest-schedule` | Yes | AI-suggest schedule for a project |
| POST | `/ai/detect-risks` | Yes | Detect project risks using AI |
| POST | `/ai/predict-completion` | Yes | Predict completion for a work item |
| POST | `/ai/retrospective` | — | Retired: `410`; use `POST /ai/project-reports/drafts` |
| POST | `/ai/daily-report` | — | Retired: `410`; use `POST /ai/project-reports/drafts` |
| POST | `/ai/weekly-report` | — | Retired: `410`; use `POST /ai/project-reports/drafts` |
| POST | `/ai/analyze-dependencies` | Yes | Analyze work item dependencies in a project |
| POST | `/ai/estimate-effort` | Yes | Estimate effort for a work item |
| POST | `/ai/stream` | — | Retired: `410 endpoint_retired`; use `POST /ai/chat` |

#### Project-scoped AI controls and review drafts

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/projects/{project_id}/ai-features` | Yes | Read project AI feature switches |
| GET | `/projects/{project_id}/ai-settings` | Yes | Read project switches, budget, usage, and adoption metrics |
| PUT | `/projects/{project_id}/ai-settings` | Yes | Update project feature switches and monthly budget |
| POST | `/ai/summarize` | Yes | Summarize a visible work item and cache its exact source revision |
| POST | `/work-items/{work_item_id}/ai/refinement-drafts` | Yes | Create a refinement draft; adoption requires a separate decision |
| POST | `/work-items/{work_item_id}/ai/decomposition-drafts` | Yes | Create child item drafts; adoption remains explicit |
| POST | `/work-items/{work_item_id}/ai/triage-drafts` | Yes | Create a triage suggestion draft |
| PUT | `/work-items/ai-drafts/{draft_id}/refinement` | Yes | Edit a refinement draft with revision checking |
| POST | `/work-items/ai-drafts/{draft_id}/refinement/decision` | Yes | Accept or reject a refinement draft with an idempotent receipt |
| PUT | `/work-items/ai-drafts/{draft_id}/decomposition` | Yes | Edit a decomposition draft with revision checking |
| POST | `/work-items/ai-drafts/{draft_id}/decomposition/decision` | Yes | Accept or reject a decomposition draft with an idempotent receipt |
| POST | `/ai/project-reports/drafts` | Yes | Generate a report draft from code-computed metrics and cited work items |
| GET | `/ai/project-reports/drafts?project_id={uuid}` | Yes | List project report drafts |
| PUT | `/ai/project-reports/drafts/{draft_id}` | Yes | Edit a report narrative with revision checking |
| POST | `/ai/project-reports/drafts/{draft_id}/decision` | Yes | Accept or reject a report draft with an idempotent receipt |
| GET | `/ai/project-reports?project_id={uuid}` | Yes | List reports explicitly accepted for publication |

AI feature switches and the caller's project permissions are checked at each
entry point. Unknown model pricing remains unknown. The project assistant is
read-only and returns citations for cited work items.

#### AI automation drafts

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/automations/?project_id={uuid}` | Yes | List project automation rules |
| POST | `/automations/` | Yes | Create a rule; AI rules start disabled until an administrator enables them |
| PUT | `/automations/{rule_id}` | Yes | Update a rule; changes increment its version and queued jobs revalidate it |
| GET | `/automations/{rule_id}/runs` | Yes | List runs with source, draft, model, and usage attribution |
| POST | `/automations/{rule_id}/runs/{run_id}/cancel` | Yes | Request cancellation of a pending or running job |
| POST | `/automations/{rule_id}/runs/{run_id}/retry` | Yes | Retry a failed job, up to three attempts |
| POST | `/automations/{rule_id}/simulate` | Yes | Preview a rule without executing its action |

Supported AI triggers are work item creation, work item update, and weekly
schedule. They generate refinement or weekly report drafts only; they do not
adopt drafts, change work items, or publish reports.

#### Git work item links

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/git-integration/work-items/{work_item_id}/links` | Yes | List visible commit, branch, and pull request links for a work item |

Git links do not drive work item status transitions.

### Risks

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/projects/{project_id}/risks` | Yes | List risk alerts for a project |
| POST | `/projects/{project_id}/risk-dashboard` | Yes | Get risk dashboard with AI detection |
| PUT | `/risks/{risk_id}/acknowledge` | Yes | Acknowledge a risk alert |
| PUT | `/risks/{risk_id}/dismiss` | Yes | Dismiss a risk alert |

### Sprint Reports

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/sprints/{sprint_id}/burndown` | Yes | Get burndown chart data |
| GET | `/sprints/{sprint_id}/burnup` | Yes | Get burnup chart data |
| GET | `/sprints/projects/{project_id}/velocity` | Yes | Get velocity data across sprints |
| GET | `/sprints/{sprint_id}/cumulative-flow` | Yes | Get cumulative flow chart data |

### Defect Analysis

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/defect-analysis/projects/{project_id}/defect-metrics` | Yes | Get defect metrics for a project |
| GET | `/defect-analysis/projects/{project_id}/defect-trend` | Yes | Get defect trend over time |
| GET | `/defect-analysis/projects/{project_id}/defect-distribution` | Yes | Get defect distribution by severity, status, assignee |

### Dashboards

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/dashboards` | Yes | Create a dashboard |
| GET | `/dashboards` | Yes | List dashboards for current user |
| GET | `/dashboards/{dashboard_id}` | Yes | Get a dashboard |
| PUT | `/dashboards/{dashboard_id}` | Yes | Update a dashboard |
| DELETE | `/dashboards/{dashboard_id}` | Yes | Delete a dashboard |
| POST | `/dashboards/{dashboard_id}/widgets` | Yes | Add a widget to a dashboard |
| GET | `/dashboards/{dashboard_id}/widgets` | Yes | List widgets on a dashboard |
| PUT | `/dashboards/{dashboard_id}/widgets/{widget_id}` | Yes | Update a widget |
| DELETE | `/dashboards/{dashboard_id}/widgets/{widget_id}` | Yes | Delete a widget |
| GET | `/dashboards/{dashboard_id}/widgets/{widget_id}/data` | Yes | Get widget data |

### Reports Export

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/reports/export/pdf` | Yes | Export report as PDF (or HTML fallback) |
| POST | `/reports/export/excel` | Yes | Export report as Excel (or CSV fallback) |

### Integrations

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/integrations` | Yes | List integrations |
| POST | `/integrations` | Yes | Create a new integration |
| GET | `/integrations/{integration_id}` | Yes | Get an integration |
| PUT | `/integrations/{integration_id}` | Yes | Update an integration |
| DELETE | `/integrations/{integration_id}` | Yes | Delete an integration |
| POST | `/integrations/test-connection` | Yes | Test an integration connection without saving |
| POST | `/integrations/{integration_id}/sync` | Yes | Trigger a sync for an integration |
| GET | `/integrations/{integration_id}/events` | Yes | List events for an integration |
| POST | `/integrations/webhooks/{integration_id}/{token}` | **Public** | Receive inbound webhook (token/signature/repository validation; returns after durable acceptance; worker processes asynchronously) |

### Outbound Webhooks

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/outbound-webhooks` | Yes | List outbound webhooks |
| POST | `/outbound-webhooks` | Yes | Create an outbound webhook |
| PUT | `/outbound-webhooks/{webhook_id}` | Yes | Update an outbound webhook |
| DELETE | `/outbound-webhooks/{webhook_id}` | Yes | Delete an outbound webhook |
| GET | `/outbound-webhooks/{webhook_id}/logs` | Yes | List delivery logs for a webhook |
| POST | `/outbound-webhooks/test` | Yes | Test webhook delivery without saving |

### Attachments

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/attachments/upload` | Yes | Upload a file attachment |
| GET | `/attachments/{attachment_id}/download` | Yes | Download a file attachment |
| GET | `/attachments` | Yes | List attachments for an entity |
| DELETE | `/attachments/{attachment_id}` | Yes | Delete an attachment |

### Notification Preferences

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/notification-preferences/events` | Yes | List available notification event types |
| GET | `/notification-preferences` | Yes | List notification preferences for a user |
| POST | `/notification-preferences` | Yes | Create a notification preference |
| PUT | `/notification-preferences/{preference_id}` | Yes | Update a notification preference |
| DELETE | `/notification-preferences/{preference_id}` | Yes | Delete a notification preference |

### Notifications (JR-U08)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/notifications/unread-count` | Yes | Count the caller's unread notifications (optional `project_id` scope) |
| POST | `/notifications/{notification_id}/read` | Yes | Mark one of the caller's notifications as read (owner only) |
| POST | `/notifications/read-all` | Yes | Mark all the caller's notifications as read (optional `project_id` scope) |

Watch endpoints live under `/watches` (see the watches module); auto-watch is applied to
reporters, assignees, commenters and mentioned users, and notification delivery respects
per-event channel preferences from `/notification-preferences`.

### Audit Logs

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/audit-logs` | **Admin** | List audit logs with optional filters |
| GET | `/audit-logs/{audit_log_id}` | **Admin** | Get a single audit log entry |

### AI Workflow (requirement refinement, task book, acceptance evidence, schedule)

Five features added in the 2026-11-17 round and served by `backend-go`:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/work-items/{work_item_id}/ai/refinement-drafts` | `work_items.create` + feature `requirement.refine` | Generate a refinement draft (real provider call; stub only outside production) |
| PUT | `/work-items/ai-drafts/{draft_id}/refinement` | `work_items.edit` | Edit/review refinement suggestions with draft revision CAS |
| POST | `/work-items/ai-drafts/{draft_id}/refinement/decision` | `work_items.edit` | Accept or reject selected fields; writes receipt and audit |
| POST | `/work-items/ai-drafts/{draft_id}/adoption-feedback` | receipt `decided_by` or project admin, plus `work_items.edit` | Submit or overwrite adoption quality feedback |
| GET | `/work-items/ai-drafts/{draft_id}/adoption-feedback` | same | Read it back; viewers other than `decided_by` get all-null fields |
| GET | `/projects/{project_id}/ai-features` | `work_items.create` | Per-project AI feature switches: `{features: [{id, enabled}]}`, 11 entries in reference order, missing entry means enabled |
| GET | `/ai/status` | none (reachable while unconfigured) | Provider availability: `{configured, provider, model, api_host, embedding, stub_responses}`; never returns key material |
| GET | `/work-items/{work_item_id}/task-book` | `work_items.view` | Markdown task book export (`?revision` mismatch returns 409) |
| GET | `/work-items/{work_item_id}/acceptance-evidence` | `work_items.view` | List evidence plus `summary` (current-revision conclusion) |
| POST | `/work-items/{work_item_id}/acceptance-evidence` | `work_items.edit` + human | Add evidence: **201 on first save, 200 on idempotent replay** |
| DELETE | `/work-items/{work_item_id}/acceptance-evidence/{evidence_id}` | `work_items.edit` + human, author or admin | Remove evidence and write an audit entry |
| POST | `/ai/suggest-schedule` | `work_items.view` + feature `project.plan` | Generate a schedule suggestion; response is `{suggestion_id, suggestion}` |
| GET | `/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}` | `sprints.view` | Read a stored suggestion |
| POST | `/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}/apply` | `sprints.edit` | Atomic apply; `operation_id` required, same id with the same body replays, different body returns 409 |
| POST | `/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}/feedback` | `sprints.edit` plus receipt `decided_by` | Submit adoption quality feedback |
| GET | `/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}/feedback` | same | Read it back |

Status codes in this group: 201/200 (evidence create and replay), 403 (`ai_feature_disabled`,
automation identity on human-only writes, wrong reviewer), 404 (invisible work item or unknown
suggestion), 409 (revision drift, duplicate operation id with a different body, feedback before a
decision), 422 (field mismatch, blank text, unknown field, per-kind cap), 429 (`ai_budget_exceeded`
and `ai_budget_requires_known_pricing`, both 429 on both sides), 502 (upstream failure,
`ai_invalid_draft_response` / `ai_invalid_schedule_response` / `ai_truncated_response`), 503
(`ai_not_configured`).

Notes:

- `fingerprint` includes `work_item_revision`: identical content confirmed in a newer revision is a
  new row, not an idempotent hit.
- Only evidence saved at the work item's current `revision` affects `summary.conclusion`; PR and
  commit evidence never decide a conclusion.
- Availability endpoints: `GET /ai/status` (public, no secrets) and
  `GET /projects/{project_id}/ai-features` (`work_items.create`). Go reports
  `embedding = {available: false, mode: "keyword", model: ""}` when no semantic embedding backend is enabled.
- Go AI runtime notes: native adapters support `openai`, `local`, `anthropic`, and `google`; drafts use built-in Go prompts and record token/cost usage. See `docs/plans/2026-11-18-full-go/final-acceptance.md` for full verification status and remaining external live-provider boundaries.

---

## Additional Notes

- All endpoints that return lists support pagination via `limit` and offset where applicable.
- UUID parameters in paths use standard UUID v4 format.
