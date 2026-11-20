# AI 工作流五项功能 — 本轮交接（HANDOFF）

- 状态：**本轮验收通过（2026-11-17）**：差分整轮 14 组 536 例 `diffs: 0`；Go 全包真库 0 SKIP；Python 62+4 例通过；前端 typecheck/lint/vitest 通过。唯一保留的明示缺口：真实厂商 live 调用未测、Go 4 项未移植、环境变量名两侧不同名。
- 日期：2026-11-17
- 工作目录：`/Users/woyin/Development/RDTools`
- 分支 head：`4b3d7ae`（**本轮全部改动未提交、未推送**：21 个已跟踪文件为 M、58 项未跟踪）
- 逐项验收与证据：`docs/plans/2026-11-17-ai-workflow/verification.md`

## 1. 接手前必须知道的 5 条

1. **不要使用默认 `.env` 数据库**。本轮所有数据库动作只在隔离容器上进行；`backend/.env`、`deploy/`、`docs/manual/` 均未触碰。
2. **迁移 head 已前移**：`20261001_0035` → **`20261117_0040`**（`backend/alembic/versions/20261117_0040_ai_workflow_evidence_and_schedule_receipt.py`）。升级**必须显式指向隔离库并禁用默认 `.env`**，不要在 `backend/` 下裸跑：
   ```bash
   cd backend && RDTOOLS_DOTENV_DISABLED=1 \
     RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:<本地临时口令>@127.0.0.1:<隔离端口>/rdtools_ai_test' \
     .venv/bin/python -m alembic upgrade head
   ```
   变量名是 `RDTOOLS_DATABASE__URL`（pydantic-settings 前缀 `RDTOOLS_` + 嵌套分隔符 `__`，`app/core/config.py:367-368`）。写成 `DATABASE_URL` **无效**，会静默回落到 SQLite（`sqlite+aiosqlite:///./rdtools.db`）——本轮实测过这个陷阱。
   裸 `alembic upgrade head` 会读 `backend/.env`，可能连到开发库或部署库——本轮明令禁止。
3. **该迁移的 downgrade 有前置守卫**：`ai_schedule_adoptions` 有行、`work_item_acceptance_evidence` 有行、或 `ai_draft_adoptions.quality_feedback` 有非空值，任一成立即 `raise`，**且拒绝发生在任何 DDL 之前**（版本与数据都保持不变）。
4. **差分整轮已跑通**：R5 一轮 14 组 536 例全部 `diffs: 0`（`/tmp/parity-final5.log`）。R1–R4 的五处差异与修法见 `verification.md` §11；改动集中在 Go 决策信封、两处请求哈希规范化、证据 POST 响应键集合。
5. **`uv` 在 `~/.local/bin/uv`，不在默认 PATH**。前端类型生成需先 `export PATH="$HOME/.local/bin:$PATH"`。

## 2. 产物清单（本轮新增/改动）

### Python（参照实现）

| 文件 | 内容 |
|---|---|
| `backend/alembic/versions/20261117_0040_*.py` | 唯一迁移：两新表 + `quality_feedback` 列 + 降级预检守卫 |
| `backend/app/models/{ai_schedule_adoption,work_item_evidence}.py` | 新模型 |
| `backend/app/models/ai_draft_adoption.py` | 加 `quality_feedback`（旧 `feedback` 语义不变） |
| `backend/app/work_items/{task_book,task_book_router}.py` | F2 任务书导出 |
| `backend/app/work_items/{acceptance_evidence,acceptance_evidence_router}.py` | F3 验收证据 |
| `backend/app/ai/adoption_feedback.py` | F4 采纳后质量反馈（草稿 + 排期两组 router） |
| `backend/app/sprints/{schemas,assignments}.py` | F5 原子应用（`operation_id`、重放、`replace_existing`、回执改表） |
| `backend/app/main.py` | 挂载新 router |
| 测试 | `test_work_item_task_book.py`、`test_acceptance_evidence.py`、`test_ai_adoption_feedback.py`、`test_schedule_apply_schema.py`、`test_ai_workflow_migration.py`、`test_ai_draft_selected_fields_audit.py`、`tests/postgres/test_schedule_adoption_pg.py`、`tests/fixtures/task_book/` |

### Go（候选实现）

| 文件 | 内容 |
|---|---|
| `backend-go/internal/ai/provider.go` | 真实调用链、错误码、预算纯函数 |
| `backend-go/internal/config/config.go`（+ `config_test.go`） | `AISettings`、stub 开关、production 拒绝 |
| `backend-go/internal/store/{ai_budget,ai_drafts,ai_feedback,schedule_apply,schedule_inputs,acceptance_evidence,task_book}.go` | 落库与规则（`store.go` 未改） |
| `backend-go/internal/api/{task_book,acceptance_evidence,ai_drafts,schedule_apply}.go` | 端点实现与两组 Register |
| `backend-go/internal/api/server_routes_test.go` | **整机注册护栏 + 真实 mux 分发断言（新增，见 §4）** |
| `backend-go/internal/api/server.go` | 挂载 11 条 work-items 侧路由 + 两处 Register 调用 |

### 前端

`client.ts`（8 个契约函数）、`schema.d.ts`（重生成）、`TaskBookExportButton.tsx`、`AcceptanceEvidencePanel.tsx`、`AdoptionFeedbackPrompt.tsx`、`RequirementAIPanel.tsx`、`WorkItemDetailPage.tsx`、`pages/Sprints.tsx` 与对应测试。

### 文档

`product-design.md`、`tasks.md`、`decisions.md`（本轮修订）、`docs/api-reference.md`、`backend-go/README.md`、本文件、`verification.md`。

## 3. 当前状态与剩余

| 项 | 状态 |
|---|---|
| Python 五项功能（F1–F5） | 已实现，自报套件通过 |
| Go 五项功能 | 已实现（生成侧 4 项差距明示），无 DB 全包 `go test ./...` 通过 |
| 前端五项入口 | 已实现并挂载，`npm run typecheck` 无错 |
| 迁移与降级守卫 | 已验证（隔离 PG 三向迁移 + 有数据拒绝） |
| **跨实现差分整轮（14 组）** | **已通过**：536 例 `diffs: 0`（R5） |
| Go `/projects/{id}/ai-features`、`/ai/status` | **已补**（`internal/api/ai_status.go` + `internal/store/ai_features.go`，`server.go` 加一行 `s.RegisterAIStatusRoutes(mux)`）；`embedding` 恒为 keyword/unavailable |
| 真实模型 live 调用 | 未测（两侧都只用假上游 / stub） |
| 提交与推送 | 未做（按授权不提交） |

## 4. 本轮修复的关键缺陷（接手时勿回退）

1. **ServeMux 注册 panic**：`GET /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}` 与 `GET /api/v1/sprints/projects/{projectID}/velocity` 在 Go 1.22 下互不更具特异性，注册即 panic → 进程启动失败、整轮 0 条执行。现读取路由改为子树 `GET /api/v1/sprints/{sprintID}/{tail...}`，handler 只接受 `schedule-suggestions/<id>`，其余 404；路径契约与 POST 三条不变。`internal/api/server_routes_test.go` 有整机注册与 8 条分发断言保护，**不要改回字面量路由**。
2. **测试基建盲点**：各组测试自建 mux，从不调用 `Handler()`，导致 13 个 AI 用例全绿仍掩盖启动失败。新增护栏必须保留。
3. **指纹含 revision**：`acceptance_evidence` 的 `fingerprint` 已把 `work_item_revision` 纳入规范化载荷（旧常量作废）；语料已按新算法重算。
4. **预算两码均 429**、**USD-only 不再 panic**、**排期回执改 `ai_schedule_adoptions`**。
5. **Go 排期生成已按 Python 对齐**（Z1 末轮）：容量回退 `request → 最近 5 个已完成迭代平均 → unknown`、候选不排除已排期事项、传入 executors 与 current_sprint_items、未知/重复 item 标 `needs_correction`、`POST /ai/suggest-schedule` 返回 `{suggestion_id, suggestion}`、权限 `work_items.view`。真实剩余差距只有 prompt 模板结构与上游协议两项。

## 5. 环境与资源纪律

- **隔离 PG**：本轮用过 55434（`rdtools_ai_test`）与 55435（`rdtools_ai_test2`），容器 `rdtools-ai-pg-test` / `rdtools-ai-evidence-pg-test` **均已删除**；复跑时按需重建并 `alembic upgrade head`，用完即删。
- **差分容器**：`run_local.sh` 自带 `trap cleanup EXIT`（`docker rm -f rdtools-parity-pg`），退出后不能复用同一 PG 跑测试；单语料复核只能在存活窗口内进行，窗口关闭只能重跑整轮，不得用窗口外补跑充证据。
- **禁止**：写 `.env` / `deploy/` / `docs/manual/`；改 `seed.py`、`run_parity.py`、既有语料判定、S11 预算口径。

## 6. 下一步与退出标准

1. Z4 owner 重跑整轮：`bash backend/scripts/parity/run_local.sh`，14 组每组须 `diffs: 0`。
2. 若某组出现 diff，先判定是语料过期（指纹/形状）还是实现差异；实现差异按「Python 为准」修 Go，不反向改 Python 基线。
3. 通过后执行 Z4-T8（冻结后全量回归），并把结果补进 `verification.md`，把状态由 pending 改为通过。
4. 退出标准（全部满足才算完成）：整轮 `diffs: 0` 有输出留证；`go build/vet/test ./...` 与 Python 相关套件、前端 typecheck 均通过；文档端点/状态码/迁移 head 与源码一致；已知缺口（G7 环境变量名、G8 缺失路由、4 项未移植、live 未测）在文档中如实保留。

## 7. 本轮 actor 收尾状态

| actor | 状态 |
|---|---|
| `rd-ai-product-designer`、`rd-ai-plan-reviser`、`rd-ai-frontend`、`rd-ai-plan-reviewer` | **已停止**（记录保留） |
| `rd-evidence-frontend` | 活跃：负责整轮差分与整合收尾 |
| `rd-evidence-backend` | 活跃：并发证据报告 `evidence-concurrency-results.md` 归其所有 |
| `rd-ai-backend` | 活跃：差分返修待命 |
| 文档 owner | 本轮文档三份 + API + Go README + 本文件 + verification 由 Main 直属会话完成 |
