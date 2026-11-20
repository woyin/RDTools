# 源码模块依赖与路径所有者

这是源码 import 图，包含条件导入，可能有环；不可把它直接称为可执行 DAG。实施 DAG 见 dag.md。所有模块都在迁移范围。当前 RDT-4 负责清点与已启动业务，其余未分派；不暗示并行任务已启动。

| 模块 | 文件数 | 依赖模块 | 迁移目标/owner | 验收 |
|---|---|---|---|---|
| `backend/app/__init__` | 1 |  | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/activity` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/admin_users` | 4 | `backend/app/audit_logs`, `backend/app/auth`, `backend/app/core`, `backend/app/models`, `backend/mcp_server/auth` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/ai` | 60 | `backend/app/approvals`, `backend/app/audit_logs`, `backend/app/code_agent`, `backend/app/core`, `backend/app/events`, `backend/app/execution`, `backend/app/knowledge`, `backend/app/models`, `backend/app/reports`, `backend/app/search`, `backend/app/sprint_reports`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/ai_sdlc` | 4 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/analytics` | 2 | `backend/app/ai`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/approvals` | 6 | `backend/app/ai`, `backend/app/audit_logs`, `backend/app/automations`, `backend/app/core`, `backend/app/execution`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/attachments` | 5 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/audit_logs` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/auth` | 4 | `backend/app/audit_logs`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/automations` | 5 | `backend/app/ai`, `backend/app/core`, `backend/app/execution`, `backend/app/models`, `backend/app/notifications`, `backend/app/reports`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/ci_integration` | 4 | `backend/app/core`, `backend/app/delivery`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/cli` | 1 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/code_agent` | 11 | `backend/app/ai`, `backend/app/core`, `backend/app/delivery`, `backend/app/execution`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/comments` | 3 | `backend/app/core`, `backend/app/events`, `backend/app/mentions`, `backend/app/models`, `backend/app/notifications` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/components` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/core` | 25 | `backend/app/code_agent`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/custom_fields` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/dashboards` | 4 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/defect_analysis` | 6 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/delivery` | 7 | `backend/app/approvals`, `backend/app/audit_logs`, `backend/app/ci_integration`, `backend/app/core`, `backend/app/execution`, `backend/app/integrations`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/events` | 5 | `backend/app/ai`, `backend/app/code_agent`, `backend/app/core`, `backend/app/execution`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/execution` | 12 | `backend/app/ai`, `backend/app/approvals`, `backend/app/automations`, `backend/app/code_agent`, `backend/app/core`, `backend/app/delivery`, `backend/app/events`, `backend/app/models`, `backend/app/reports`, `backend/app/scheduler`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/features` | 2 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/filters` | 5 | `backend/app/core`, `backend/app/models`, `backend/app/search` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/five_whys` | 3 | `backend/app/ai`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/gantt_chart` | 2 | `backend/app/audit_logs`, `backend/app/core`, `backend/app/models`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/git` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/git_integration` | 4 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/im_integration` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/import_export` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/insights` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/integrations` | 4 | `backend/app/ci_integration`, `backend/app/core`, `backend/app/delivery`, `backend/app/git_integration`, `backend/app/im_integration`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/issues` | 2 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/knowledge` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/lean_kanban` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/main` | 1 | `backend/app/activity`, `backend/app/admin_users`, `backend/app/ai`, `backend/app/ai_sdlc`, `backend/app/analytics`, `backend/app/approvals`, `backend/app/attachments`, `backend/app/audit_logs`, `backend/app/auth`, `backend/app/automations`, `backend/app/ci_integration`, `backend/app/code_agent`, `backend/app/comments`, `backend/app/components`, `backend/app/core`, `backend/app/custom_fields`, `backend/app/dashboards`, `backend/app/defect_analysis`, `backend/app/delivery`, `backend/app/events`, `backend/app/features`, `backend/app/filters`, `backend/app/five_whys`, `backend/app/gantt_chart`, `backend/app/git`, `backend/app/git_integration`, `backend/app/im_integration`, `backend/app/import_export`, `backend/app/insights`, `backend/app/integrations`, `backend/app/issues`, `backend/app/lean_kanban`, `backend/app/metrics`, `backend/app/notification_preferences`, `backend/app/notifications`, `backend/app/outbound_webhooks`, `backend/app/permissions`, `backend/app/pm_assessment`, `backend/app/portfolios`, `backend/app/processes`, `backend/app/project_templates`, `backend/app/projects`, `backend/app/releases`, `backend/app/reports`, `backend/app/requirements`, `backend/app/risks`, `backend/app/search`, `backend/app/security_levels`, `backend/app/sprint_reports`, `backend/app/sprints`, `backend/app/teams`, `backend/app/test_runs`, `backend/app/testing`, `backend/app/time_logs`, `backend/app/traceability`, `backend/app/value_maps`, `backend/app/versions`, `backend/app/watches`, `backend/app/web`, `backend/app/wiki`, `backend/app/work_items`, `backend/app/workflows`, `backend/app/workspace` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/mentions` | 2 | `backend/app/models`, `backend/app/notifications` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/metrics` | 19 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/models` | 73 | `backend/app/core` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/notification_preferences` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/notifications` | 10 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/outbound_webhooks` | 5 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/permissions` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/pm_assessment` | 4 | `backend/app/core`, `backend/app/metrics`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/portfolios` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/processes` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/project_templates` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/projects` | 11 | `backend/app/ai`, `backend/app/code_agent`, `backend/app/core`, `backend/app/lean_kanban`, `backend/app/models`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/releases` | 4 | `backend/app/ai`, `backend/app/automations`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/reports` | 7 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/projects`, `backend/app/sprint_reports`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/requirements` | 2 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/risks` | 4 | `backend/app/ai`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/scheduler` | 4 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/search` | 11 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/security_levels` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/sprint_reports` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/sprints` | 7 | `backend/app/ai`, `backend/app/audit_logs`, `backend/app/core`, `backend/app/models`, `backend/app/notifications`, `backend/app/scheduler`, `backend/app/work_items`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/teams` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/test_runs` | 4 | `backend/app/ai`, `backend/app/automations`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/testing` | 4 | `backend/app/ai`, `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/time_logs` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/traceability` | 2 | `backend/app/ai`, `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/value_maps` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/versions` | 3 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/watches` | 3 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/web` | 3 |  | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/wiki` | 4 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/work_items` | 28 | `backend/app/ai`, `backend/app/audit_logs`, `backend/app/automations`, `backend/app/core`, `backend/app/events`, `backend/app/mentions`, `backend/app/metrics`, `backend/app/models`, `backend/app/notifications`, `backend/app/workflows` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/workflows` | 4 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/app/workspace` | 4 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/__init__` | 1 |  | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/auth` | 1 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/config` | 1 | `backend/app/core` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/server` | 1 | `backend/mcp_server/session`, `backend/mcp_server/tool_policy` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/session` | 1 | `backend/app/core`, `backend/app/models` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/tool_policy` | 1 | `backend/app/core`, `backend/app/models`, `backend/app/work_items` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/tools` | 27 | `backend/app/ai`, `backend/app/attachments`, `backend/app/audit_logs`, `backend/app/comments`, `backend/app/core`, `backend/app/custom_fields`, `backend/app/dashboards`, `backend/app/delivery`, `backend/app/filters`, `backend/app/integrations`, `backend/app/models`, `backend/app/notifications`, `backend/app/outbound_webhooks`, `backend/app/portfolios`, `backend/app/projects`, `backend/app/releases`, `backend/app/risks`, `backend/app/sprints`, `backend/app/teams`, `backend/app/test_runs`, `backend/app/testing`, `backend/app/time_logs`, `backend/app/wiki`, `backend/app/work_items`, `backend/mcp_server/server`, `backend/mcp_server/session`, `backend/mcp_server/tool_policy` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
| `backend/mcp_server/transports` | 1 | `backend/app/core`, `backend/mcp_server/auth`, `backend/mcp_server/config`, `backend/mcp_server/server`, `backend/mcp_server/session` | 待逐文件设计；RDT-4清点/实施待分派 | HTTP方法路径/后台入口/MCP工具逐项等效；副作用读回、权限、失败语义 |
