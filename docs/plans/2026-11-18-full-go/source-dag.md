# 源码依赖凝聚 DAG

从 module-dependencies.json 计算强连通分量，合并循环依赖后获得无环图。层内无 import 依赖，可按路径并行；这只是源码依赖约束，不替代事务、权限和schema的行为验收。大循环组必须在组内按接口拆任务，不能机械并发写共享文件。

| 层 | 分量 | 模块 | 前置分量 | owner/验收 |
|---|---|---|---|---|
| 0 | C0 | backend/app/__init__ |  | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 0 | C1 | backend/app/ai, backend/app/approvals, backend/app/audit_logs, backend/app/automations, backend/app/ci_integration, backend/app/code_agent, backend/app/core, backend/app/delivery, backend/app/events, backend/app/execution, backend/app/git_integration, backend/app/im_integration, backend/app/integrations, backend/app/knowledge, backend/app/lean_kanban, backend/app/mentions, backend/app/metrics, backend/app/models, backend/app/notifications, backend/app/projects, backend/app/reports, backend/app/scheduler, backend/app/search, backend/app/sprint_reports, backend/app/work_items, backend/app/workflows |  | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 0 | C43 | backend/app/web |  | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 0 | C47 | backend/mcp_server/__init__ |  | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C2 | backend/app/activity | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C3 | backend/app/auth | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C4 | backend/mcp_server/auth | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C6 | backend/app/ai_sdlc | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C7 | backend/app/analytics | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C8 | backend/app/attachments | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C9 | backend/app/cli | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C10 | backend/app/comments | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C11 | backend/app/components | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C12 | backend/app/custom_fields | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C13 | backend/app/dashboards | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C14 | backend/app/defect_analysis | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C15 | backend/app/features | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C16 | backend/app/filters | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C17 | backend/app/five_whys | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C18 | backend/app/gantt_chart | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C19 | backend/app/git | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C20 | backend/app/import_export | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C21 | backend/app/insights | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C22 | backend/app/issues | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C23 | backend/app/notification_preferences | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C24 | backend/app/outbound_webhooks | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C25 | backend/app/permissions | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C26 | backend/app/pm_assessment | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C27 | backend/app/portfolios | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C28 | backend/app/processes | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C29 | backend/app/project_templates | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C30 | backend/app/releases | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C31 | backend/app/requirements | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C32 | backend/app/risks | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C33 | backend/app/security_levels | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C34 | backend/app/sprints | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C35 | backend/app/teams | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C36 | backend/app/test_runs | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C37 | backend/app/testing | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C38 | backend/app/time_logs | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C39 | backend/app/traceability | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C40 | backend/app/value_maps | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C41 | backend/app/versions | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C42 | backend/app/watches | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C44 | backend/app/wiki | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C45 | backend/app/workspace | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C48 | backend/mcp_server/config | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C49 | backend/mcp_server/session | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 1 | C50 | backend/mcp_server/tool_policy | C1 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 2 | C5 | backend/app/admin_users | C1, C3, C4 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 2 | C51 | backend/mcp_server/server | C49, C50 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 3 | C46 | backend/app/main | C1, C2, C3, C5, C6, C7, C8, C10, C11, C12, C13, C14, C15, C16, C17, C18, C19, C20, C21, C22, C23, C24, C25, C26, C27, C28, C29, C30, C31, C32, C33, C34, C35, C36, C37, C38, C39, C40, C41, C42, C43, C44, C45 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 3 | C52 | backend/mcp_server/tools | C1, C8, C10, C12, C13, C16, C24, C27, C30, C32, C34, C35, C36, C37, C38, C44, C49, C50, C51 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
| 3 | C53 | backend/mcp_server/transports | C1, C4, C48, C49, C51 | RDT-4清点；实施owner待分派；逐路径行为与副作用验收 |
