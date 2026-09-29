# API Reference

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

All error responses follow the standard FastAPI `HTTPException` format:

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

### RQL Search (JR-U05/JR-U06)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/search/work-items` | Yes | RQL search over visible work items (`{rql, page, page_size}`; syntax see `docs/rql.md`; errors return `{message, position}`) |
| GET | `/search/rql/suggest` | Yes | Suggest RQL field names or values (`?q=&field=`) |
| POST | `/search/work-items/export` | Yes | Export the current RQL query as CSV (permission-filtered, max 10000 rows) |

### Time Logs

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/time-logs` | Yes | Create a time log entry |
| GET | `/time-logs` | Yes | List time logs (optionally filtered by work item) |
| GET | `/time-logs/summary` | Yes | Get time summary for a work item |
| PUT | `/time-logs/{log_id}` | Yes | Update a time log entry |
| DELETE | `/time-logs/{log_id}` | Yes | Delete a time log entry |

### AI Assistant

#### Status

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/ai/status` | Yes | AI 可用性状态（configured/provider/model/api_host/embedding/stub_responses；永不返回 API Key） |

未配置模型时，其余 `/ai/*` 端点返回 `503`，响应体为 `{"code": "ai_not_configured", "message": "..."}`，且不会向上游模型服务发起请求；上游返回空内容时返回 `502 ai_empty_response`，不产生 AI Draft 记录。

#### Original Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/ai/clarify` | Yes | Clarify a requirement (identify ambiguities) |
| POST | `/ai/split` | Yes | Split a requirement into sub-requirements |
| POST | `/ai/brainstorm` | Yes | Brainstorm ideas for a requirement |
| POST | `/ai/generate-test-cases` | Yes | Generate test cases from a requirement |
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
| POST | `/ai/retrospective` | Yes | Generate sprint retrospective summary |
| POST | `/ai/daily-report` | Yes | Generate daily report |
| POST | `/ai/weekly-report` | Yes | Generate weekly report |
| POST | `/ai/analyze-dependencies` | Yes | Analyze work item dependencies in a project |
| POST | `/ai/estimate-effort` | Yes | Estimate effort for a work item |
| POST | `/ai/stream` | Yes | SSE streaming chat with the AI assistant |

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

---

## Additional Notes

- All endpoints that return lists support pagination via `limit` and offset where applicable.
- UUID parameters in paths use standard UUID v4 format.
- The AI `/ai/stream` endpoint returns a `text/event-stream` response using Server-Sent Events (SSE).
