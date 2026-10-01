# A01 实施基线记录

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

任务：A01 固定实施基线和兼容规则。
日期：2026-09-12。
基线分支/SHA：`master` @ `ff3dec325a1e86d4bdf3b4056e87b1d728c5c872`（`ff3dec3 feat(ui): polish dark mode, sidebar grouping, and empty states`）。

## 1. 工作区状态

记录时 `git status --short` 仅有两个未跟踪路径，无已修改跟踪文件：

- `docs/plans/2026-09-12-ai-native-implementation/`（本实施计划，含本文件）
- `docs/plans/2026-09-12-ai-native-rdtools-design.md`（上轮设计文档）

没有业务代码变更；上轮"58 项定向测试通过"是**继承证据**，来自设计阶段的验证，本轮不将其计作新增功能验证。

## 2. 路由、工具与迁移清单

- HTTP 路由：**432** 条（FastAPI `app.routes`，含 `/api/v1` 前缀），注册于 `backend/app/main.py`。
- 路由域（include_router）：activities, admin_users, ai, ai_agents, ai_sdlc, analytics, approvals, attachments, audit_logs, auth, automations, ci_integration, code_agent, comments, components, custom_fields, dashboards, defect_analysis, events, filters, five_whys, gantt_chart, git, git_integration, im_integration, import_export, insights, integrations, issues, lean_kanban, metrics, notification_preferences, notifications, outbound_webhooks, permissions, pm_assessment, portfolios, processes, project_templates, projects, releases, reports, requirements, risks, search, security_levels, sprint_reports, sprints, teams, test_runs, testing, time_logs, traceability, value_maps, versions, watches, wiki, work_items, workflows。
- MCP 工具模块（`backend/mcp_server/tools/`）：_helpers, ai, attachments, audit_logs, comments, custom_fields, dashboards, filters, integrations, issues, notifications, portfolios, projects, releases, reports, requirements, risks, sprints, teams, test_cases, test_runs, time_logs, webhooks, wiki, work_items（共 25 个工具域）。
- MCP 工具注册方式：`mcp_server/server.py` 中 `FastMCP("RDTools", json_response=True)`；各工具模块以装饰器注册。当前**没有**统一的工具授权声明层（A16–A19 的缺口）。
- Alembic head：**`20260902_0023`**（`20260902_0023_actor_foundation.py`），单一 head，无分叉。

## 3. 既有兼容语义（后续任务必须保持，直到对应任务显式变更）

### 3.1 无 project 事项的既有可见性

WorkItem 的 `project_id` 可为空（如个人/未归类事项）。现有 Web 读取路径不因 `project_id is None` 拒绝访问；权限校验围绕有项目的对象展开。A05 集中读取规则时保持该现行规则，不在本计划内引入新的"无项目事项"生命周期或可见性变更。

### 3.2 空 scope = 不额外限制

API Key 认证（`mcp_server/auth.py::_auth_api_key`）把 `scope_projects`/`scope_entities` 解析为 `{"projects": [...], "entities": [...]}`。当前解析出的 scopes **未被执行**（`mcp_server/transports.py:43` 以 `user, _scopes = authenticate_request(...)` 丢弃）。计划口径：空列表沿用"无额外限制"语义，不等于获得所有项目权限——scope 与项目/对象权限取交集；畸形 JSON 拒绝。该语义自 A04（上下文携带 scopes）与 A16（策略解析）起实际生效。

### 3.3 旧混合批量接口的部分成功语义

`POST /api/v1/work-items/bulk`（`backend/app/work_items/router.py::bulk_operations`）在同一请求内执行创建、更新、删除三类操作，返回 `BulkOperationResponse`（created/updated/deleted + errors）。其既定契约是**逐项部分成功**：单项失败记入 errors，不影响其他项。这与专用原子批量流转接口 `PUT /work-items/bulk/status`（全有或全无）是两个协议。A08 复用单项规则时保留该逐项错误协议；A12 只让"共同目标状态"的批量流转走原子用例，不把混合 CRUD 强行改成同一协议。

## 4. 全量检查结果（FULL，2026-09-12 实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端测试 | `uv run --frozen --extra dev python -m pytest -q` | **2175 passed**，0 failed（144.23s） |
| 后端编译 | `uv run --frozen python -m compileall -q app mcp_server` | 通过（exit 0） |
| 后端类型 | `uv run --frozen python -m pyright app scripts` | 0 errors, 0 warnings |
| 后端 lint | `uv run --frozen ruff check app scripts` | All checks passed |
| Alembic | `uv run --frozen python -m alembic heads` | 单一 head `20260902_0023` |
| 前端 lint | `npm run lint` | 通过 |
| 前端测试 | `npm test` | 13 个文件 **59 tests passed** |
| 前端类型 | `npm run typecheck` | 通过 |
| 前端构建 | `npm run build` | 通过（251ms） |

失败项：无。

环境注意：本机 `uv run --frozen alembic`/`pyright` 直spawn 失败（入口脚本 shebang 解析问题），统一改用 `uv run --frozen python -m alembic` / `uv run --frozen python -m pyright` 等价执行；CI 中仍用计划文档中的原命令。

## 5. 任务编号唯一性

`tasks.json` 共 128 项（A01–A31、D01–D20、R01–R25、P01–P18、T01–T27、O01–O07），ID 全部唯一，依赖图经计划编写阶段校验无环。本文件不改动任务卡。

## 6. 后续任务的验证起点

- 后端定向验证模板见总览第 6 节；`alembic` 调用在本地以 `python -m alembic` 等价执行。
- 本基线即后续每个任务"直接依赖：基线已满足"的证据锚点；首个改动对应领域的任务以本文件的检查结果为参照。
