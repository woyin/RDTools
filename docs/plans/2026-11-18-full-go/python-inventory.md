# Python 端依赖清单（全量，实测枚举）

生成方式：直接扫描 `backend/app` 与 `backend/alembic`，不引用任何 README 的历史状态。统计时间 2026-11-18。

## 1. HTTP 面

- router 文件：**67** 个（含 `app/main.py`，其自身不含路由）
- 路由装饰器：**513** 条（`@router.{get,post,put,patch,delete}`）
- 逐文件清单与 Go 覆盖：见 `coverage-matrix.md`

## 2. 后台任务与运行时

| 资产 | 路径 | 说明 | Go 现状 |
|---|---|---|---|
| 快照调度 | `backend/app/scheduler/snapshot.py` | 迭代当日快照（sprint_snapshots） | 未移植 |
| AI 健康检查 | `backend/app/scheduler/ai_health.py` | provider 健康与降级 | 未移植 |
| 工作区清理 | `backend/app/scheduler/workspace_sweeper.py` | 过期工作区清理 | 未移植 |
| 邮件发件循环 | `backend/app/notifications/email/worker.py`（`main.py:131` 启动 `email_outbox_loop`） | outbox 轮询发送 | 未移植 |
| 邮件渲染 | `backend/app/notifications/email/{outbox,sender,templates}.py` | 模板与投递 | 仅 in_app 面已实现 |
| CLI | `backend/app/cli.py`（`create-admin`） | 管理命令 | 未移植 |
| 应用入口 | `backend/app/main.py` | 挂载 67 组 router + 启动 worker + 安全中间件 | Go 为 `cmd/server`，仅 92 条路由 |

## 补充核准（当前清点）

旧统计 513/92 不是覆盖率。AST 扫描包含无前缀 router 得到 523 条字面量 HTTP 路由；遍历所有 Go 文件得到 96 个字面量方法路径键，92 条 Python 路由找到同形路径，均标 behavior_pending。动态注册与实际挂载仍待核准。

关键遗漏已发现：`backend/app/execution/worker.py` 是持久化 ExecutionJob worker，包含租约、代码运行/审批任务、取消和关闭；`backend/app/execution/scheduler.py` 另有调度。真正 MCP 服务为 `backend/mcp_server/server.py`、`auth.py`、`session.py`、`tool_policy.py`、`transports.py`、`tools/*.py`，入口 `backend/mcp_run.py`。这些必须迁移，不能以 Agent 工具替代 MCP。

## 3. MCP 与执行上下文

| 资产 | 路径 | 说明 | Go 现状 |
|---|---|---|---|
| MCP 工具集 | `backend/app/ai/agents/tools.py` | Agent 可调用工具定义与执行 | 未移植 |
| Agent CRUD 端点 | `backend/app/ai/agents/router.py`（6 路由） | Agent 身份、API Key 签发 | 未移植 |
| API Key 模型与校验 | `backend/app/models/api_key.py`、`app/core/execution_context.py` | 作用域与 principal | 未移植 |
| 变更服务 | `backend/app/ai/services/mutating_service.py` | 受控写操作 | 未移植 |
| MCP 传输 | `backend/app/admin_users/agents.py`、`app/web/spa.py` 中的 mcp 相关分支 | 传输/路由 | 未移植 |

## 4. 数据与迁移

| 项 | 数值 | Go 现状 |
|---|---|---|
| Alembic 迁移版本 | **87** 个（`backend/alembic/versions/*.py`，head `20261117_0040`） | 无 Go 迁移工具；Go 复用 Python 生成的 schema |
| 模型模块 | **73** 个（`backend/app/models/*.py`） | Go 侧按需 SQL，无统一模型层 |
| 现有 Go store 文件 | 24 个（不含测试） | 覆盖 work_items/sprints/kanban/filters/search/notifications/components/permissions/AI 等 |

## 5. 脚本与工具

| 脚本 | 用途 | Go 现状 |
|---|---|---|
| `backend/scripts/parity/run_local.sh` + `seed.py` + `run_parity.py` | 差分设施（开发期参照） | 保留为开发期工具；生产/CI 不得依赖 |
| `backend/scripts/export_openapi.py` | 导出 OpenAPI 作为契约 | 未移植（Go 侧需替代：由 Go 生成 OpenAPI） |
| `backend/scripts/create_admin_user.py`、`app/cli.py` | 建管理员 | 未移植 |
| `backend/scripts/verify_backup_restore.py`、`backup_restore_application_seed.py` | 备份恢复校验 | 未移植 |
| `backend/scripts/benchmark_*.py`、`seed_perf.py` | 性能基准/压测种子 | 未移植 |
| `backend/scripts/e2e_bootstrap.py` | 端到端旅程引导 | 未移植（H6 旅程脚本需重建为 Go/脚本化） |
| `backend/scripts/replay-evals.py`、`replay_management_evidence.py` | 证据重放 | 未移植 |

## 6. 部署与运维

| 资产 | 现状 | 目标 |
|---|---|---|
| `deploy/local-trial*.env`、`deploy/pilot*.env` | 含 Python 服务变量（`RDTOOLS_AI__*` 等） | 保留变量语义，运行形态改 Go |
| Docker 镜像 | Python 应用 + worker 进程 | 单 Go 镜像 + 三角色 |
| compose | 含 backend（Python）与 worker | 无 Python 容器的 compose |
| CI | 含 Python 测试/lint/类型检查 | 只跑 Go 的硬门 |

## 7. 已知 Python 缺陷（迁移时必须给出处置）

来源：`backend-go/README.md` 的「已记录的 Python 参考实现缺陷」与 2026-11-17 轮记录。

| # | 缺陷 | 处置 |
|---|---|---|
| P1 | `PUT /work-items/{id}` 设置 `owner_id` 时 tz-aware `sent_at` 写入 naive 列 → 500 | Go 修正（正常写入），并用回归用例锁定 |
| P2 | 同上跨项目迁移时先 flush `number` 撞 `uq_work_item_project_number` → 500 | Go 单条 UPDATE 修正 |
| P3 | `PUT /filters/{id}` 只带 `rql` 时把 None 写入 NOT NULL 列 → 500 | Go 修正（T11 已做） |
| P4 | 限流中间件把 `HTTPException(429)` 抛在 `BaseHTTPMiddleware` 内 → 实际 500 | Go 需实现等价限流并正确返回 429 |
| P5 | `GET /admin/users/` 对非枚举 `role` 行响应模型校验失败 → 500 | Go 不校验枚举，行为差异已记录 |
| P6 | `DELETE /kanban/boards/{id}` 有移动记录时外键 500（T16 已修：同事务删 card moves） | Go 已修并语料覆盖 |
| P7 | `DELETE /sprints/{id}` 有快照时外键 500（T16 已修） | Go 已修并语料覆盖 |
| P8 | 验收证据指纹不含 revision（2026-11-17 轮修复） | Go 已修并双连接用例覆盖 |

## 8. 与 Go 现状的差距摘要

- 路由覆盖 92/513（18%）；未覆盖前缀 54 个。
- 后台 3 个调度任务 + 1 个发信循环完全缺失。
- MCP 工具体系、Agent/API Key、执行上下文作用域完全缺失。
- 迁移仍由 Python Alembic 生成 schema；Go 迁移工具与回滚未建。
- 部署与 CI 仍依赖 Python 运行时。