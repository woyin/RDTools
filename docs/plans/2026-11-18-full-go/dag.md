# 全量 Go 迁移 DAG（模块 / 路径 owner / 验收）

原则：按**依赖方向**分层，同层可并行；每层出口都要有「对等语料 `diffs: 0` 或等价脚本断言」，不允许只凭编译通过。

## 波次总览

| 波次 | 主题 | 依赖 | 出口判据 |
|---|---|---|---|
| W0 | 迁移与运维底座：Go migrate 工具、单镜像、compose、CI、健康检查 | 无 | `cmd/migrate` 重放 87 个历史版本 + `docker compose up` 全栈起 |
| W1 | 单资源小模块（≤2 路由） | 现有 API/authz，不等待 W0 | 每模块语料 `diffs: 0` |
| W2 | 核心领域 CRUD | W1 | 领域语料 `diffs: 0` + 写路径审计读回 |
| W3 | 平台与权限面（auth/teams/permissions/security/integrations/webhooks/automations/workflows/import-export/search） | W2 | 权限矩阵与守卫语料 `diffs: 0` |
| W4 | 协作与文档面（wiki/five-whys/gantt/watches/comments/attachments/mentions） | W2 | 语料 + SSE/通知副作用读回 |
| W5 | 分析与报表（metrics/dashboards/reports/analytics/sprint_reports/delivery） | W2 | 数值语料 `diffs: 0` |
| W6 | AI 全量面（ai 43 / ai-sdlc 7 / ai-agents 6 / code-agent 5 / pm-assessment 18 / defect-analysis 5） | W2、provider | 语料 + 真实 provider 契约（stub 只做非生产） |
| W7 | 运行时（scheduler 3 / email worker / MCP 工具 / CLI） | W0、W6 | 无 Python 进程下真实跑一轮调度与发信、MCP 工具调用 |
| W8 | 切换与退役（Python 运行时下线、旅程验收、运维文档、CI 硬门） | W1–W7 | H1–H6 全部满足 |

## W0 细节（先做，阻塞其余）

| 任务 | 内容 | 路径 owner | 验收 |
|---|---|---|---|
| W0-1 | 构建期分析历史图并固化版本化 SQL/Go；运行时不读取或解释 .py | `backend-go/internal/migrate/**`、`backend-go/cmd/migrate/**` | 识别既有 alembic_version；空库/历史库升级、允许回滚和拒降护栏均测试；不强制不可逆降级 |
| W0-2 | 单镜像：一个二进制三种角色（api/worker/scheduler）+ MCP | `backend-go/cmd/server/**`、根 `Dockerfile`、`deploy/full-go/**` | 镜像内 `which python` 为空；三角色同镜像启动 |
| W0-3 | 默认 compose 无 Python | 根 `compose.yaml` | `docker compose up -d` 后 `ps` 无 python 容器；健康检查全绿 |
| W0-4 | CI 硬门（只跑 Go） | 现有 `.github/workflows/**` 默认入口 | PR 流水线无 python 步骤 |
| W0-5 | 运维文档（备份/恢复/升级/回滚/日志/指标） | `docs/ops/full-go/**` | 逐命令可执行，无 Python |

## 依赖说明

- 复用现有 API/authz/配置骨架。迁移、业务和后台按路径并行；默认部署切换等待各自验收。
- W2 内部有真实依赖：`work_items` 是所有领域的锚点；`projects`/`teams`/`permissions` 其次。
- W3 的权限面被 W2/W4/W5/W6 的每个端点使用，因此**守卫实现必须早于业务实现**（W2 首任务即为统一守卫）。
- W6 依赖 provider 客户端（已有）与 `ai_settings`（已有）。
- W7 依赖 W0 的进程模型与 W6 的工具面。

## 冲突与串行化

| 文件 | 唯一 owner |
|---|---|
| `backend-go/internal/api/server.go` | W0 路由骨架 owner（此后只允许按批次追加注册） |
| `backend-go/cmd/server/main.go` | W0-2 |
| `backend-go/go.mod` / `go.sum` | W0-2（新增依赖需说明理由） |
| 根 `compose.yaml`、根 `Dockerfile` | W0-2/W0-3 |
| `.github/workflows/**` | W0-4 |
| `backend-go/internal/migrate/**` | W0-1 |