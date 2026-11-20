# AI 工作流五项功能任务拆解（v3：四个实现分区）

- 状态：**部分已实现，验收 pending**。计划要求与实况分离：Z1/Z2/Z3/Z4-T1..T6 的代码已落盘并按各任务验收跑过定向用例；**跨实现差分整轮（14 组）未取得 `diffs: 0`**，Z4-T8 未开始。逐项状态与证据见同目录 `verification.md`，接手路径见 `HANDOFF.md`。
- v3 修订：F4 独立 `quality_feedback` 列、Go 真实生成路径、证据复用规则放宽、store 文件归属明确
- 日期：2026-11-17
- 配套设计：`docs/plans/2026-11-17-ai-workflow/product-design.md`（下称"设计稿"，§号指该文件）
- 授权依据：`docs/plans/2026-11-17-ai-workflow/decisions.md`（12 条已授权决策，**不需要再逐条人工批准**）
- 节奏：**Python 参照 → Go 候选 → 差分语料 → 前端 → 文档**（不发明新流程）

## 当前基线（事实，不是承诺）

| 项 | 值 | 依据 |
|---|---|---|
| Alembic head | 本轮前 `20261001_0035` → **现 `20261117_0040`（唯一 head）** | `cd backend && .venv/bin/python -m alembic heads` |
| 既有语料 | S1–S8 九组 507 例已对齐（旧基线）；本轮新增 5 个语料文件，`run_local.sh` 现注册 **14 组** | `backend/scripts/parity/corpus/`、`backend/scripts/parity/run_local.sh:135-155` |
| Go 侧 AI 能力 | 零覆盖 | `backend-go/README.md:82,86`；`backend-go/internal/` 只有 `api/authz/config/rql/security/store` |
| 本轮不改 | 既有语料判定、`seed.py`、`run_parity.py`、`authz` 语义、S11 预算标签、AI 自治边界 | 设计稿 §1 非目标、§6 A2/A6 |

---

## 0. 执行前置（开工前必须知道）

### 0.1 命令基线（全部真实存在）

| 用途 | 命令 |
|---|---|
| Python 测试 | `cd backend && .venv/bin/python -m pytest <路径> -q -p no:cacheprovider` |
| Python 类型 | `cd backend && .venv/bin/pyright <路径>`（`backend/pyrightconfig.json` 存在） |
| Python 静态检查 | `cd backend && .venv/bin/ruff check <路径>`（`pyproject.toml` `[tool.ruff]`，line-length 100，select F） |
| 迁移 | `cd backend && .venv/bin/python -m alembic upgrade head` |
| Go 构建/静态 | `cd backend-go && go build ./... ` / `go vet ./...` |
| Go 测试 | `cd backend-go && go test ./internal/... -run '<模式>' -count=1` |
| 前端类型 | `cd frontend && npm run typecheck`（`package.json` 中 `tsc --noEmit`） |
| 前端 lint | `cd frontend && npm run lint`（`eslint .`） |
| 前端测试 | `cd frontend && npx vitest run <路径>` |
| 差分（整轮） | `bash backend/scripts/parity/run_local.sh`（期望每个语料输出 `diffs: 0`） |
| 差分（单语料，需栈存活） | `cd backend && .venv/bin/python scripts/parity/run_parity.py --python-url http://127.0.0.1:18081 --go-url http://127.0.0.1:18082 --database-url 'postgresql://rdtools:/parity-secret/55434@127.0.0.1:55433/rdtools_parity' --corpus scripts/parity/corpus/<文件名>.json` |

**`uv` 的位置**：可执行文件在 `~/.local/bin/uv`（v0.11.15），**不在默认 PATH**。Python 命令统一用 `backend/.venv/bin/python`；前端 `npm run generate:api-types` 会调用 `uv`，执行前需 `export PATH="$HOME/.local/bin:$PATH"`。不要沿用旧稿「本机 `uv` 不可用」的结论。

### 0.2 证据复用规则（每条验收都适用）

1. 每条验收都给出：可直接粘贴的命令、期望输出（passed 数或 `diffs: 0`）、以及指定用例名或断言点。
2. **禁止复用失效证据**。出现下列任一变化后，旧结果作废，必须重跑：
   - 本任务改动的代码或测试文件有变动；
   - 验收输入有变动（语料、fixture、种子数据、固定 UUID）；
   - 运行环境有变动（依赖版本、数据库、Go 或 Node 版本）。
3. **允许复用仍然适用的证据**：代码、输入与环境都没变时，可以直接引用已跑过的任务证据，但必须标明来源（例如"继承自 Z1-T3 的本次运行，代码与输入未变"），不得伪造成本任务的输出。
4. 不能作为通过依据的既有产物：
   - v1 设计稿或 v1/v2 任务清单里的验收清单；
   - `docs/verification/`、`docs/archive/` 下的历史报告；
   - 任何**改动前**的 `run_local.sh` 输出、旧截图、旧日志（相关改动后自动失效）；
   - `backend-go/README.md` 的"507 例"计数（那是 S1–S8 的旧基线）。
5. 每条验收必须能粘贴执行；不接受"手工检查看起来正常"。
6. 只跑定向检查。**代码冻结后只跑一次必要的全套**（Z4-T8 的 6 条），不重复跑已适用且未失效的定向证据。
7. 各任务的测试文件名与用例名保持唯一，便于定位责任；这不构成证据复用禁令。

### 0.3 PostgreSQL 资源存活（修正 v1 的错误）

- `run_local.sh` 结束时执行 `cleanup()`（`trap cleanup EXIT`）：杀两侧服务并 `docker rm -f rdtools-parity-pg`。**因此不能在它退出后使用同一个 PG 跑任何测试。**
- `backend/tests/postgres/conftest.py:31` 要求显式 `RDTOOLS_TEST_POSTGRES_URL`，并在 `:56-62` 要求**库名含 `test`**；`run_local.sh` 的库是 `rdtools_parity`，**不满足**该守卫。
- 结论：PG 专项测试（Z1-T3、Z2-T1）使用**独立隔离容器**（§0.4），与 `run_local.sh` 的容器互不复用。
- 该容器口令用本地临时专用值 `rdtools-ai-test-local`，JWT 用测试密钥 `test-only-ai-workflow-local-32chars`。**不要猜或复用 `run_local.sh` 的口令，不要写真实部署 secret。**
- 差分单语料校验（Z4-T6）必须在 `run_local.sh` 的存活窗口内执行。脚本本轮**没有** `KEEP_STACK` 开关，退出即 `trap cleanup EXIT` 删库停服务，因此窗口关闭后只能重跑整轮，**不得用窗口外补跑充证据**。

### 0.4 隔离 PostgreSQL 命令块（PG 专项测试唯一入口）

```bash
docker rm -f rdtools-ai-pg-test >/dev/null 2>&1 || true
docker run -d --name rdtools-ai-pg-test \
  -e POSTGRES_DB=rdtools_ai_test -e POSTGRES_USER=rdtools \
  -e POSTGRES_PASSWORD=rdtools-ai-test-local \
  -p 55434:5432 postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec rdtools-ai-pg-test pg_isready -U rdtools -d rdtools_ai_test >/dev/null 2>&1 && break
  sleep 1
done
cd backend && RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
  RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET=test-only-ai-workflow-local-32chars \
  .venv/bin/python -m alembic upgrade head
```

跑完立即 `docker rm -f rdtools-ai-pg-test`。**禁止**连接默认 `.env` 指向的数据库，**禁止**用 `rdtools_parity` 顶替（库名不含 `test`，`conftest.py` 会拒绝）。

### 0.5 冻结与串行规则

1. 开发阶段只跑定向检查（各任务"验收"里的命令）；已跑过且未失效的结果按 §0.2 第 3 条引用，不重复跑。
2. **代码冻结点**：Z4-T5、Z4-T6、Z4-T7 全部完成、且 Z3 前端任务全部完成后，进入 Z4-T8。
3. Z4-T8 只跑一次**必要全套**（6 条，见 Z4-T8 验收），不添加清单外的检查。若必须改代码，明确"解除冻结"、记录原因，改完从 Z4-T8 第 1 条重跑全套。
4. 串行文件（§1）同一时间只有一个 owner；需要改这些文件的任务必须在分组内唯一。

---

## 1. 串行文件与唯一 owner

| 文件 | 唯一 owner | 说明 |
|---|---|---|
| `backend/alembic/versions/20261117_0040_ai_workflow_evidence_and_schedule_receipt.py`（新） | Z2-T1 | 全部 schema 变更，唯一迁移文件，`down_revision="20261001_0035"` |
| `backend/app/models/__init__.py` | Z2-T1 | 新模型导出 |
| `backend/app/models/ai_draft_adoption.py` | Z2-T1 | 加 `quality_feedback` 列（唯一 owner） |
| `backend/app/sprints/schemas.py`、`assignments.py`、`router.py` | Z1-T3 | 排期应用面 |
| `backend/app/ai/drafts/adoption.py` | Z1-T1 | 仅审计 extra |
| `backend/app/ai/adoption_feedback.py`（新） | Z1-T2 | 反馈服务与路由 |
| `backend/app/main.py` | Z4-T4 | Python 路由注册（整合期） |
| `backend-go/internal/api/server.go` | Z4-T4 | Go 路由表（整合期，仍由整合 owner 改） |
| `backend-go/internal/store/ai_drafts.go`、`backend-go/internal/store/ai_feedback.go`（新） | Z1-T4 | 草稿与反馈读写 |
| `backend-go/internal/store/schedule_apply.go`（新） | Z1-T5 | 排期应用与回执 |
| 必要的独立 store AI 配置/预算文件（如 `backend-go/internal/store/ai_budget.go`，新） | Z1-T4 | AI 配置、预算预留/结算、用量写入 |
| `backend-go/internal/config/config.go` | Z1-T4 | 新增 AI provider 配置字段（`RDTOOLS_AI__*`） |
| `backend-go/internal/ai/provider.go`（新） | Z1-T4 | Go 共享 provider 客户端；Z1-T5 只读消费 |
| `backend/scripts/parity/corpus/*.json`（本轮 5 个新文件） | Z4-T6 | 语料全部由一个 owner 写 |
| `backend/scripts/parity/run_local.sh` | Z4-T6 | 语料注册 |
| `frontend/src/api/client.ts` | Z4-T1 | 新调用函数（串行、最早） |
| `frontend/src/api/generated/schema.d.ts` | Z4-T5 | `npm run generate:api-types` 产物 |
| `frontend/src/features/work-item-detail/WorkItemDetailPage.tsx` | Z4-T5 | 面板挂载 |
| `frontend/src/features/work-item-detail/RequirementAIPanel.tsx` | Z3-T2 | F1 对照 + 反馈入口 |
| `frontend/src/pages/Sprints.tsx` | Z3-T3 | F5 逐条选择 |
| `docs/api-reference.md`、`backend-go/README.md` | Z4-T7 | 文档 |
| `backend/tests/test_route_coverage.py` | Z4-T4 | 路由覆盖断言（注意：`expected_prefixes` 目前不含 `/api/v1/work-items`、`/api/v1/sprints`；现行做法是精确路径断言 `test_ai_workflow_routes_are_registered`） |

**明确不改的 Go 容器文件**：`backend-go/internal/store/store.go` 本轮不改。新增能力一律放独立 store 文件，复用既有 `Store` 类型与查询助手；确实需要在 `store.go` 加内容时，先在任务报告说明理由再改。

**不分配（本轮明确不改）**：`backend/scripts/parity/run_parity.py`（纯文本比较已支持，设计稿 §2.2 第 4 条）、`backend/scripts/parity/seed.py`、`backend/app/ai/router.py`（不做 metrics 扩展）、`docs/plans/2026-11-15-go-rewrite/module-inventory.md`（S11 口径不动）。

---

## 2. 四个实现分区

### 分区 Z1 — AI 合同面（草稿留痕 + 反馈 + 排期应用；Python 参照 + Go 真实生成路径）

owner：后端 actor（Python 与 Go 同一人，保证两侧判定口径一致）。

#### Z1-T1 [Python] F1 采纳留痕补字段

- 目标：`_record_adoption()` 的审计 `extra` 增 `selected_fields`（排序后）、`adopted_fields_count`；不写新旧值正文；回执表与台账不变。
- 依赖：无
- 文件归属：`backend/app/ai/drafts/adoption.py`、`backend/tests/test_ai_draft_selected_fields_audit.py`（新）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P1
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_ai_draft_selected_fields_audit.py -q -p no:cacheprovider
  ```
  期望：`3 passed`。用例名（必须用这些名字）：`test_decision_audit_records_sorted_selected_fields`、`test_decision_audit_extra_has_no_value_bodies`、`test_reject_audit_records_empty_selected_fields`。
  回归（仅本任务使用）：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_ai_draft_adoption.py -q -p no:cacheprovider
  ```
  期望：全部通过、`0 failed`。
- 本验收不能由下列满足：`tests/postgres/test_draft_adoption.py`（PG 版本，不属本任务）、v1 稿的断言、改动前的 CI 记录。

#### Z1-T2 [Python] F4 采纳后质量反馈（新列 `quality_feedback`）

- 目标：新模块提供 4 个端点（草稿 POST/GET、排期 POST/GET），读写 `ai_draft_adoptions.quality_feedback` 与 `ai_schedule_adoptions.quality_feedback`（两表同合同，设计稿 §4.4）；**旧 `feedback` 列不动**；审计只记 `usefulness/reason_length/has_reason`。
- 依赖：Z2-T1（`quality_feedback` 列存在）
- 文件归属：`backend/app/ai/adoption_feedback.py`（新，含 Pydantic 请求模型 + 2 个 APIRouter + 服务函数 + JSON 序列化助手）、`backend/tests/test_ai_adoption_feedback.py`（新）
- 迁移：无（列由 Z2-T1 落地）｜ 语料：不拥有 ｜ 并行组：P2
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_ai_adoption_feedback.py -q -p no:cacheprovider
  ```
  期望：`9 passed`。用例名：`test_draft_feedback_requires_decided_draft`、`test_draft_feedback_forbidden_for_other_reviewer`、`test_draft_feedback_admin_allowed`、`test_draft_feedback_overwrites_single_row`、`test_draft_feedback_get_returns_only_own`、`test_feedback_reason_max_length`、`test_feedback_audit_excludes_reason_body`、`test_schedule_feedback_requires_applied_suggestion`、`test_quality_feedback_keeps_legacy_feedback_column`。
  其中 `test_quality_feedback_keeps_legacy_feedback_column` 必须断言：采纳后 `ai_draft_adoptions.feedback` 仍等于决策 note，且 `quality_feedback` 为含 `usefulness`/`reason`/`updated_at` 三键的 JSON。
  ```bash
  cd backend && .venv/bin/ruff check app/ai/adoption_feedback.py tests/test_ai_adoption_feedback.py && .venv/bin/pyright app/ai/adoption_feedback.py
  ```
  期望：`All checks passed!` 与 `0 errors, 0 warnings`。
- 本验收不能由下列满足：`tests/test_test_case_drafts.py` 的 `feedback` 用例（那是 `test_case_drafts` 的`提示`字段，不同表不同语义）；v2 稿里"复用 feedback 列"的说法（该方案已作废）。

#### Z1-T3 [Python] F5 排期应用合同（先红后绿）

- 目标：新增 `ScheduleSuggestionApplyRequest`；`operation_id` 必填 + 重放；回执改写 `ai_schedule_adoptions`（修外键缺陷）；`replace_existing` 改派（不改 `reviewer_id`）；空选择文案改为"请至少选择一条建议进行应用"。
- 依赖：Z2-T1（表与 `quality_feedback` 列）、Z1-T2（JSON 序列化助手）
- 文件归属：`backend/app/sprints/schemas.py`、`backend/app/sprints/assignments.py`、`backend/app/sprints/router.py`、`backend/tests/test_schedule_apply_schema.py`（新）、`backend/tests/postgres/test_schedule_adoption_pg.py`（新）、`backend/tests/test_schedule_adoption.py`（**既有文件**：其旧断言查 `DraftAdoption` 回执、第二次 apply 期望 422，与新语义冲突，必须改；本轮已改 4 处断言并加 2 个用例，归属追认待 Main 记录）
- 迁移：无（表与列在 Z2-T1）｜ 语料：不拥有 ｜ 并行组：P3
- 验收（**必须先记录失败再修复**）：
  1. 起隔离 PG（§0.4），跑：
     ```bash
     cd backend && RDTOOLS_TEST_POSTGRES_URL='postgresql+asyncpg://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
       .venv/bin/python -m pytest tests/postgres/test_schedule_adoption_pg.py -q -p no:cacheprovider
     ```
     修复**前**期望：`1 failed`，失败信息包含外键违规（`draft_adoptions`/`test_case_drafts`）或 `ai_schedule_adoptions` 不存在。把原始输出贴进任务报告（这是本任务唯一的根因证据）。
     修复**后**期望：`1 passed`。
  2. ```bash
     cd backend && .venv/bin/python -m pytest tests/test_schedule_apply_schema.py -q -p no:cacheprovider
     ```
     期望：`7 passed`。用例名：`test_apply_requires_operation_id`、`test_apply_rejects_empty_assignments`、`test_apply_rejects_more_than_100_assignments`、`test_apply_rejects_missing_item_id`、`test_apply_path_sprint_overrides_body`、`test_apply_replay_same_operation_id`、`test_apply_replay_hash_conflict`。
  3. ```bash
     cd backend && .venv/bin/python -m pytest tests/test_schedule_adoption.py -q -p no:cacheprovider
     ```
     期望：全部通过（含 `replace_existing` 改派与整份回滚两条新增断言）。
- 本验收不能由下列满足：SQLite 上 `tests/test_schedule_adoption.py` 通过（SQLite 不强制该外键，这正是缺陷被掩盖的原因）；`tests/postgres/test_draft_adoption.py`（草稿路径，不是排期路径）。

#### Z1-T4 [Go] 草稿面（真实生成 + 审阅 + 决策 + 反馈）

- 目标：实现 `POST /work-items/{id}/ai/refinement-drafts`（**真实 provider 调用链**，stub 仅非生产）、`PUT /work-items/ai-drafts/{draftId}/refinement`、`POST .../refinement/decision`、`POST/GET .../adoption-feedback`。调用链与环境变量边界见设计稿 §5.2。**`501` 不是可接受状态。**
- 依赖：Z1-T1、Z1-T2、Z2-T1
- 文件归属：`backend-go/internal/ai/provider.go`（新，共享 provider 客户端：配置读取、HTTP 调用、预算预留/结算、用量写入）、`backend-go/internal/config/config.go`（加 AI 配置字段）、`backend-go/internal/store/ai_drafts.go`（新）、`backend-go/internal/store/ai_feedback.go`（新）、`backend-go/internal/store/ai_budget.go`（新，AI 配置/预算/用量写入）、`backend-go/internal/api/ai_drafts.go`（新）、`backend-go/internal/api/ai_drafts_test.go`（新）、`backend-go/internal/api/ai_feedback_test.go`（新）。**`backend-go/internal/store/store.go` 不改。**
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P3
- 验收：
  ```bash
  cd backend-go && go build ./... && go vet ./... && go test ./internal/api -run 'TestAIGenerationNotConfigured|TestAIGenerationRealPath|TestAIGenerationBudgetGate|TestAIDraftStubGenerate|TestAIDraftStubRefusesProduction|TestAIDraftReviewCAS|TestAIDraftDecisionPartial|TestAIDraftFeedback' -count=1
  ```
  期望：`ok` 且无 `FAIL`。各用例必须证明：
  - `TestAIGenerationNotConfigured`：未配 `RDTOOLS_AI__OPENAI__API_KEY`/`__MODEL` → **503** `{"code":"ai_not_configured"}`；行数断言（`ai_drafts`、`ai_usage_records`、`ai_budget_reservations` 为 0）**下沉到 `internal/store` 用例**，在 `RDTOOLS_TEST_DATABASE_URL` 下执行——`internal/api` 无 DB 夹具，不能在该包断言库表行数。
  - `TestAIGenerationRealPath`：用 `httptest` 起本地假上游，`RDTOOLS_AI__OPENAI__API_BASE` 指向它 → 200，返回可审阅草稿（含 `original_values`）；`ai_drafts` 1 行、`ai_usage_records` 1 行、`ai_budget_reservations` 无 `reserved` 残留。
  - `TestAIGenerationBudgetGate`：`monthly_token_budget=1` → 429 `ai_budget_exceeded` 且 0 行草稿（状态码对齐 Python 现有实现）；只设 `monthly_budget_usd` 且无价目 → 429 `ai_budget_requires_known_pricing`（两个预算码同为 429，两侧一致）。
  - `TestAIDraftStubGenerate` / `TestAIDraftStubRefusesProduction`：stub 固定返回形状符合设计稿 §5.2；production + stub 时启动失败。
  - `TestAIDraftReviewCAS`：审阅 revision 冲突 409。
  - `TestAIDraftDecisionPartial`：只写选中字段，同时写审计、回执、台账。
  - `TestAIDraftFeedback`：覆盖单行 `quality_feedback`，旧 `feedback` 列不变。
- 未完成依赖（必须在任务报告逐条声明，禁止宣称与 Python 全等）：设计稿 §5.2「明确未完成依赖」的 4 条（prompt 体系、修复回路、用量字段全集、熔断重试）。若其中任一条导致真实路径跑不通，报告要写清失败步骤与阻塞项，不得用 stub 结果顶替。
- 本验收不能由下列满足：Python 侧 `tests/test_ai_draft_adoption.py`；stub 用例通过（stub 通过**不等于**真实路径通过，二者必须分别有结果）；`backend-go` 既有 `TestSprintFixtures`。

#### Z1-T5 [Go] 排期面（真实生成 + 读取 + 应用 + 反馈）

- 目标：实现 `POST /ai/suggest-schedule`（复用 Z1-T4 的 provider 客户端做真实调用；stub 仅非生产）、`GET /sprints/{sprintId}/schedule-suggestions/{sid}`、`POST .../apply`、`POST/GET .../feedback`；预检/原子/回滚与 Python 一致。
- 依赖：Z1-T3、Z1-T4（共享 provider 客户端，只读消费）、Z2-T1
- 文件归属：`backend-go/internal/store/schedule_apply.go`（新）、`backend-go/internal/api/schedule_apply.go`（新）、`backend-go/internal/api/schedule_apply_test.go`（新）、`backend-go/internal/store/schedule_apply_tx_test.go`（新）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P4
- 验收：
  ```bash
  cd backend-go && go test ./internal/api -run 'TestSuggestScheduleRealPath|TestSuggestScheduleNotConfigured|TestScheduleSuggestionRead|TestApplyScheduleSuggestionAPI|TestScheduleFeedback' -count=1
  ```
  期望：`ok`，无 `FAIL`。其中 `TestSuggestScheduleRealPath` 用 `httptest` 假上游证明真实调用链跑通并写入 `ai_schedule_suggestions`；`TestSuggestScheduleNotConfigured` 证明未配置时返回 503 `ai_not_configured`（不是 501）。
  ```bash
  cd backend-go && RDTOOLS_TEST_DATABASE_URL='postgresql://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
    go test ./internal/store -run 'TestApplyScheduleSuggestionRollback|TestApplyScheduleSuggestionReplay' -count=1
  ```
  期望：`ok`（回滚用例证明失败时 `sprint_items` 与回执均为 0 行）。
- 本验收不能由下列满足：`TestMoveCardRollsBack…`（看板事务，不同表不同端点；只可借用注入手法，不能当作 F5 证据）；stub 用例（stub 通过不等于真实路径通过）。

---

### 分区 Z2 — 任务书导出 + 人工证据 + 唯一迁移 owner

owner：后端 actor（与 Z1 不同人，避免串行文件争用；迁移文件由本区唯一 owner 持有）。

#### Z2-T1 [迁移 owner] 唯一迁移与模型

- 目标：一个迁移文件落地：① 新表 `ai_schedule_adoptions`（含 `quality_feedback JSON NULL`）；② 新表 `work_item_acceptance_evidence`；③ 对既有 `ai_draft_adoptions` 加 `quality_feedback JSON NULL`。加对应唯一约束与外键；除③这一列外不改既有表。
- 依赖：无
- 文件归属：`backend/alembic/versions/20261117_0040_ai_workflow_evidence_and_schedule_receipt.py`（新）、`backend/app/models/ai_schedule_adoption.py`（新）、`backend/app/models/ai_draft_adoption.py`（加列）、`backend/app/models/work_item_evidence.py`（新）、`backend/app/models/__init__.py`、`backend/tests/test_ai_workflow_migration.py`（新）
- 迁移：**是**，`revision="20261117_0040"`、`down_revision="20261001_0035"`；`downgrade()` 的**全部预检必须在任何 DDL 之前**完成（`ai_schedule_adoptions` 行数、`work_item_acceptance_evidence` 行数、`ai_draft_adoptions.quality_feedback IS NOT NULL` 行数，任一非 0 即 raise）；全部为 0 后才 `DROP COLUMN ai_draft_adoptions.quality_feedback` 并删两张新表（先索引后表）。
- 语料：无 ｜ 并行组：P1
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_ai_workflow_migration.py -q -p no:cacheprovider
  ```
  期望：`5 passed`。用例名：`test_migration_creates_schedule_receipt_table`、`test_migration_creates_evidence_table`、`test_migration_adds_quality_feedback_column`、`test_migration_unique_constraints`、`test_migration_downgrade_refuses_to_drop_rows`（后者同时断言 `quality_feedback` 非空时拒绝，且拒绝发生在任何 DDL 之前；用 `tests/migration_support.py` 的 `copy(revision)` 范式，参照 `tests/test_executable_specs_migration.py`）。
  ```bash
  # 隔离 PG 上真实升降级（§0.4 起库后）
  cd backend && RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
    RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET=test-only-ai-workflow-local-32chars .venv/bin/python -m alembic upgrade head
  cd backend && RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
    RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET=test-only-ai-workflow-local-32chars .venv/bin/python -m alembic downgrade -1
  cd backend && RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools-ai-test-local@127.0.0.1:55434/rdtools_ai_test' \
    RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET=test-only-ai-workflow-local-32chars .venv/bin/python -m alembic upgrade head
  ```
  期望：三条命令退出码 0；最后 `.venv/bin/python -m alembic current` 输出 `20261117_0040 (head)`。
- 本验收不能由下列满足：`tests/test_ai_schedule_migration.py` 或 `test_ai_decision_metrics_migration.py` 通过（它们是别的迁移）；默认 `.env` 数据库上的 `alembic upgrade`（禁止）。

#### Z2-T2 [Python] F2 Markdown 任务书导出

- 目标：`GET /api/v1/work-items/{id}/task-book`（可选 `?revision=N`），严格照设计稿 §4.2 的模板、来源映射与排序；`?revision` 冲突 409；不写审计；不读 specs；不做 by-key。
- 依赖：无
- 文件归属：`backend/app/work_items/task_book.py`（新，渲染器）、`backend/app/work_items/task_book_router.py`（新）、`backend/tests/test_work_item_task_book.py`（新）、`backend/tests/fixtures/task_book/expected.md`（新，本任务唯一 owner）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P1
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_work_item_task_book.py -q -p no:cacheprovider
  ```
  期望：`9 passed`。用例名：`test_task_book_is_byte_stable_across_two_calls`、`test_task_book_matches_golden_file`、`test_task_book_cross_project_dependency_exports_key_only`、`test_task_book_missing_fields_say_unknown`、`test_task_book_revision_mismatch_returns_409`、`test_task_book_outsider_returns_404`、`test_task_book_content_type_is_markdown_utf8`、`test_task_book_ends_with_exactly_one_newline`、`test_task_book_writes_no_audit_row`。
- 本验收不能由下列满足：`tests/test_work_item_keys_migration.py` 之类无关用例；导出 CSV 的既有实现（`backend/app/search/router.py`）不能代替 Markdown 断言；Go 侧 Z2-T4 通过也不能代替（那是候选侧）。

#### Z2-T3 [Python] F3 手工验收证据

- 目标：四类证据 POST/GET/DELETE + 校验 + `summary.conclusion` 三态（设计稿 §4.3）；保存 CAS；human-only；旧 revision 标 `stale` 且不参与结论。
- 依赖：Z2-T1
- 文件归属：`backend/app/work_items/acceptance_evidence.py`（新）、`backend/app/work_items/acceptance_evidence_router.py`（新）、`backend/tests/test_acceptance_evidence.py`（新）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P2
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_acceptance_evidence.py -q -p no:cacheprovider
  ```
  期望：`21 passed`（原 14 例 + 复现修正新增 7 例：`test_resubmission_after_revision_bump_is_accepted`、`test_cas_penetration_is_blocked`、`test_concurrent_duplicate_insert_returns_existing`、`test_agent_cannot_delete_evidence`、`test_author_without_edit_cannot_delete`、`test_blank_text_fields_rejected`、`test_unknown_field_rejected`）。原 14 例用例名：`test_create_each_kind`、`test_pr_requires_http_url`、`test_commit_rejects_uppercase_sha`、`test_field_cross_conflicts_rejected`、`test_fingerprint_is_idempotent`、`test_agent_identity_forbidden`、`test_kind_limit_50`、`test_delete_by_author`、`test_delete_by_admin`、`test_delete_by_other_member_forbidden`、`test_save_requires_current_revision`、`test_old_revision_evidence_is_stale_and_excluded`、`test_failed_test_forces_not_satisfied_with_conflict`、`test_only_pr_evidence_concludes_unknown`。
- 本验收不能由下列满足：`tests/test_executable_specs_api.py`（规约确认通道，本轮不复用其口径）；Go 侧 Z2-T5。

#### Z2-T4 [Go] F2 任务书导出（逐字节一致）

- 目标：Go 渲染与 Python 完全一致的 Markdown；读取同一黄金文件做字节比对（只读消费，不修改）。
- 依赖：Z2-T2
- 文件归属：`backend-go/internal/store/task_book.go`（新）、`backend-go/internal/api/task_book.go`（新）、`backend-go/internal/api/task_book_test.go`（新）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P2
- 验收：
  ```bash
  cd backend-go && go test ./internal/api -run 'TestTaskBookExport' -count=1
  ```
  期望：`ok`。测试必须读取 `../../../backend/tests/fixtures/task_book/expected.md` 并断言字节相等；禁止在 Go 仓库复制该文件。
- 本验收不能由下列满足：`backend-go` 既有 `TestSprintFixtures`；Python 侧 Z2-T2 通过。

#### Z2-T5 [Go] F3 验收证据（不依赖 specs）

- 目标：四类证据 CRUD + 校验 + `summary` 三态；**不**移植 `specs`。
- 依赖：Z2-T3、Z2-T1
- 文件归属：`backend-go/internal/store/acceptance_evidence.go`（新）、`backend-go/internal/api/acceptance_evidence.go`（新）、`backend-go/internal/api/acceptance_evidence_test.go`（新）
- 迁移：无 ｜ 语料：不拥有 ｜ 并行组：P3
- 验收：
  ```bash
  cd backend-go && go test ./internal/api -run 'TestAcceptanceEvidenceCRUD|TestAcceptanceEvidenceConclusion|TestAcceptanceEvidenceStale' -count=1
  ```
  期望：`ok`；`TestAcceptanceEvidenceStale` 断言旧 revision 证据不改变 `conclusion`。
- 本验收不能由下列满足：Python 侧 Z2-T3；任何 `specs` 相关既有测试（本轮 Go 不移植 specs，也不以其为前提）。

---

### 分区 Z3 — 前端：需求对照、反馈提示、排期逐条选择

owner：前端 actor A。文件互不相交，可与 Z1/Z2 并行（依赖 Z4-T1 提供的 `client.ts` 函数）。

#### Z3-T1 [前端] 反馈提示组件

- 目标：`AdoptionFeedbackPrompt`：有用/没用 + 可选原因（≤200）+ 固定提示"请不要粘贴客户数据、凭据或个人信息"；提交流程中禁用重复提交。
- 依赖：Z4-T1（`client.ts` 契约函数）
- 文件归属：`frontend/src/features/work-item-detail/AdoptionFeedbackPrompt.tsx`（新）、`frontend/src/__tests__/features/work-item-detail/AdoptionFeedbackPrompt.test.tsx`（新）
- 迁移：无 ｜ 语料：无 ｜ 并行组：P2
- 验收：
  ```bash
  cd frontend && npx vitest run src/__tests__/features/work-item-detail/AdoptionFeedbackPrompt.test.tsx
  ```
  期望：全部用例通过（用例名：`records useful feedback`、`caps reason at 200 chars`、`shows privacy hint`、`disables while submitting`）。
- 本验收不能由下列满足：既有 `WorkItemDetailPage.test.tsx`、旧截图、人工浏览结果。

#### Z3-T2 [前端] F1 草稿对照 + 反馈入口

- 目标：`RequirementAIPanel` 增"当前值 / 建议值 / 有变化"；按设计稿 §4.1 口径本地计算 `changed`；`draft.source_revision != item.revision` 时禁用采纳并提示过期；采纳成功后挂 `AdoptionFeedbackPrompt`。
- 依赖：Z3-T1
- 文件归属：`frontend/src/features/work-item-detail/RequirementAIPanel.tsx`、`frontend/src/__tests__/features/work-item-detail/RequirementAIPanel.test.tsx`（新）
- 迁移：无 ｜ 语料：无 ｜ 并行组：P3
- 验收：
  ```bash
  cd frontend && npx vitest run src/__tests__/features/work-item-detail/RequirementAIPanel.test.tsx
  cd frontend && npm run lint
  ```
  期望：全部用例通过（含 `shows current and suggested values`、`marks unchanged field as unchanged`、`disables adoption when source revision is stale`、`sends only checked fields`）；lint 无 error。
- 本验收不能由下列满足：`WorkItemDetailPage.test.tsx`（页面级，属 Z4-T5）；`RequirementAIPanel` 旧渲染的截图。

#### Z3-T3 [前端] F5 排期逐条选择 + 改执行者 + 反馈

- 目标：抽屉卡片加勾选（默认全选）、执行者下拉（候选来自 `teamsApi.listMembers`）、生成 `operation_id`、**提交全部勾选条目（包括未编辑项）**、未勾选不提交、空选禁用提交、失败提示"整份未生效"；**读取路径改为 `suggestion.plan.assignments`**（回退 `assignments`/`items`）；应用成功后挂 `AdoptionFeedbackPrompt`。
- 依赖：Z3-T1
- 文件归属：`frontend/src/pages/Sprints.tsx`、`frontend/src/__tests__/pages/Sprints.test.tsx`
- 迁移：无 ｜ 语料：无 ｜ 并行组：P4
- 验收：
  ```bash
  cd frontend && npx vitest run src/__tests__/pages/Sprints.test.tsx
  cd frontend && npm run typecheck
  ```
  期望：全部用例通过（含 `renders assignments from plan.assignments`、`submits every checked entry including unedited ones`（原稿 `submits only checked entries` 与 `decisions.md` 第 7 条冲突，已纠正）、`keeps edits after atomic failure`、`lets user change assignee`）；typecheck 无 `error TS`。
- 本验收不能由下列满足：Z3-T1 的组件测试；改动前的 `Sprints.test.tsx` 通过记录。

---

### 分区 Z4 — 前端任务书/证据 + 串行整合、差分与退出

owner：整合 actor（独占 `client.ts`、`main.py`、`server.go`、`schema.d.ts`、语料与 `run_local.sh`）。

#### Z4-T1 [整合] `client.ts` 契约函数（最早执行）

- 目标：在 `client.ts` 已有对象里新增 8 个函数（不新建 api 模块，函数名以此为准）：
  - `workItemsApi.taskBook(id: Id, params: Params = {})` → `api.get(`/work-items/${id}/task-book`, { params, responseType: 'blob' })`
  - `workItemsApi.draftAdoptionFeedback(draftId: Id, data: Data)` → `api.post(`/work-items/ai-drafts/${draftId}/adoption-feedback`, data)`
  - `workItemsApi.getDraftAdoptionFeedback(draftId: Id)` → `api.get(`/work-items/ai-drafts/${draftId}/adoption-feedback`)`
  - `workItemsApi.acceptanceEvidence(workItemId: Id)` → `api.get(`/work-items/${workItemId}/acceptance-evidence`)`
  - `workItemsApi.createAcceptanceEvidence(workItemId: Id, data: Data)` → `api.post(`/work-items/${workItemId}/acceptance-evidence`, data)`
  - `workItemsApi.deleteAcceptanceEvidence(workItemId: Id, evidenceId: Id)` → `api.delete(`/work-items/${workItemId}/acceptance-evidence/${evidenceId}`)`
  - `sprintsApi.scheduleAdoptionFeedback(sprintId: Id, suggestionId: Id, data: Data)` → `api.post(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}/feedback`, data)`
  - `sprintsApi.getScheduleAdoptionFeedback(sprintId: Id, suggestionId: Id)` → `api.get(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}/feedback`)`
  `taskBook` 用 `responseType: 'blob'`（仓库现状无 `responseType: 'text'` 用法，导出类接口统一用 blob），组件侧用 `await (res.data as Blob).text()` 取正文。
- 依赖：无
- 文件归属：`frontend/src/api/client.ts`
- 迁移：无 ｜ 语料：无 ｜ 并行组：P1
- 验收：
  ```bash
  cd frontend && npm run typecheck
  ```
  期望：无 `error TS` 输出，退出码 0。
- 本验收不能由下列满足：改动前的 typecheck 记录；`npm run lint`（未覆盖类型）。

#### Z4-T2 [前端] F2 导出/复制入口

- 目标：详情页"导出任务书"按钮 → 请求 markdown → 触发下载（文件名 `{key}-r{revision}.md`）并提供"复制"；404/409 分别提示。
- 依赖：Z4-T1
- 文件归属：`frontend/src/features/work-item-detail/TaskBookExportButton.tsx`（新）、`frontend/src/__tests__/features/work-item-detail/TaskBookExportButton.test.tsx`（新）
- 迁移：无 ｜ 语料：无 ｜ 并行组：P3
- 验收：
  ```bash
  cd frontend && npx vitest run src/__tests__/features/work-item-detail/TaskBookExportButton.test.tsx
  ```
  期望：全部用例通过（`downloads markdown with key and revision in filename`、`copies markdown to clipboard`、`shows refresh hint on 409`、`shows not-found on 404`）。
- 本验收不能由下列满足：Z1/Z2 的后端测试；手工下载文件。

#### Z4-T3 [前端] F3 证据面板

- 目标：证据清单（四类、已提供/缺失徽标、旧版本标记、当前结论三态文案）、新增表单（按 kind 切换字段）、删除（作者或管理员）。
- 依赖：Z4-T1
- 文件归属：`frontend/src/features/work-item-detail/AcceptanceEvidencePanel.tsx`（新）、`frontend/src/__tests__/features/work-item-detail/AcceptanceEvidencePanel.test.tsx`（新）
- 迁移：无 ｜ 语料：无 ｜ 并行组：P3
- 验收：
  ```bash
  cd frontend && npx vitest run src/__tests__/features/work-item-detail/AcceptanceEvidencePanel.test.tsx
  ```
  期望：全部用例通过（`renders unknown conclusion without evidence`、`marks stale revision evidence`、`never marks satisfied for pull request only`、`switches form fields by kind`、`hides delete for other members`）。
- 本验收不能由下列满足：Z2-T3（后端）通过；`tests/test_executable_specs_api.py`。

#### Z4-T4 [整合] 路由注册（Python + Go）

- 目标：`backend/app/main.py` 注册 Z1-T2 与 Z2-T2/Z2-T3 的新 router；`backend-go/internal/api/server.go` 登记 Z1-T4/Z1-T5/Z2-T4/Z2-T5 的 13 个端点，**外加收尾补的 2 个可见性端点**。
  - **收尾补记（理由）**：用户授权完整五项旅程，`decisions.md` 第 8 条要求实际 UI 最小 API；Go 原先缺 `GET /api/v1/ai/status` 与 `GET /api/v1/projects/{id}/ai-features`，前端取不到开关即隐藏 AI 面板。
  - 实现：`backend-go/internal/api/ai_status.go`、`backend-go/internal/store/ai_features.go`；`Handler()` 内一行 `s.RegisterAIStatusRoutes(mux)`。先失败测试后实现（`internal/api/ai_status_test.go`：2 条无库用例 + 1 条 PG 用例，viewer 403 / owner 200）。
- 依赖：Z1-T1、Z1-T2、Z1-T3、Z1-T4、Z1-T5、Z2-T1、Z2-T2、Z2-T3、Z2-T4、Z2-T5
- 文件归属：`backend/app/main.py`、`backend-go/internal/api/server.go`、`backend/tests/test_route_coverage.py`
- 迁移：无 ｜ 语料：无 ｜ 并行组：P5
- 验收：
  ```bash
  cd backend && .venv/bin/python -m pytest tests/test_route_coverage.py -q -p no:cacheprovider
  cd backend && .venv/bin/python -c "from app.main import app; print(sorted({r.path for r in app.routes if any(k in r.path for k in ('task-book','acceptance-evidence','adoption-feedback'))}))"
  cd backend-go && go build ./... && go test ./internal/api -run 'TestHealth|TestLogin' -count=1
  ```
  期望：`test_route_coverage.py` 全部通过；第二行输出包含 `/api/v1/work-items/{work_item_id}/task-book`、`/api/v1/work-items/{work_item_id}/acceptance-evidence`、`/api/v1/work-items/ai-drafts/{draft_id}/adoption-feedback`；Go 两条命令 `ok`。
- 本验收不能由下列满足：Z1-T4/Z1-T5 的 `go test`（那是 handler 测试，不含路由表）；改动前的 `test_route_coverage.py` 记录。

#### Z4-T5 [整合] 类型重生成 + 详情页面板挂载

- 目标：`npm run generate:api-types` 重生成 `schema.d.ts`；`WorkItemDetailPage` 挂载 `TaskBookExportButton`、`AcceptanceEvidencePanel`；更新页面测试。
- 依赖：Z4-T2、Z4-T3、Z4-T4、Z3-T2
- 文件归属：`frontend/src/api/generated/schema.d.ts`、`frontend/src/features/work-item-detail/WorkItemDetailPage.tsx`、`frontend/src/__tests__/features/work-item-detail/WorkItemDetailPage.test.tsx`
- 迁移：无 ｜ 语料：无 ｜ 并行组：P6
- 验收：
  ```bash
  cd frontend && npm run generate:api-types
  cd frontend && npm run typecheck && npx vitest run src/__tests__/features/work-item-detail/WorkItemDetailPage.test.tsx
  ```
  期望：生成脚本退出码 0（无"backend 导出 openapi 失败"字样）；typecheck 无 `error TS`；页面测试全部通过（含 `renders task book export button`、`renders acceptance evidence panel`）。
- 本验收不能由下列满足：`schema.d.ts` 的旧内容；Z4-T2/Z4-T3 的组件测试。

#### Z4-T6 [整合] 五个差分语料 + 注册

- 目标：新增 5 个语料文件，全部用 `reset_sql` 预置固定 UUID 行（不复用 `seed.py`、不加模型依赖），并把它们注册进 `run_local.sh`（插在 `sprints.json` 之后、`accounts.json` 之前）。
- 依赖：Z4-T4、Z1-T4、Z1-T5、Z2-T4、Z2-T5
- 文件归属：`backend/scripts/parity/corpus/ai_drafts.json`、`ai_feedback.json`、`work_item_export.json`、`acceptance_evidence.json`、`schedule_apply.json`（均为新）、`backend/scripts/parity/run_local.sh`
- 迁移：无 ｜ 并行组：P6（与 Z4-T5 并行，文件不重叠）
- 验收（逐文件，均在 `run_local.sh` 存活窗口内执行，或直接看注册后的整轮输出）：

| 文件 | 用例名（全部必须出现，`diffs: 0`） | 单文件命令 |
|---|---|---|
| `ai_drafts.json` | `ai-draft-decide-partial`、`ai-draft-decide-audit-selected-fields`、`ai-draft-decide-empty-fields`、`ai-draft-decide-replay` | 见 §0.1 单语料命令，`--corpus scripts/parity/corpus/ai_drafts.json` |
| `ai_feedback.json` | `ai-feedback-before-decision`、`ai-feedback-by-decider`、`ai-feedback-overwrite`、`ai-feedback-forbidden-reviewer` | 同上，换 `ai_feedback.json` |
| `work_item_export.json` | `task-book-export`、`task-book-repeatable`、`task-book-revision-conflict`、`task-book-outsider-404` | 同上，换 `work_item_export.json` |
| `acceptance_evidence.json` | `evidence-create-commit`、`evidence-create-pr-invalid-url`、`evidence-duplicate-fingerprint`、`evidence-agent-forbidden`、`evidence-stale-revision-excluded` | 同上，换 `acceptance_evidence.json` |
| `schedule_apply.json` | `schedule-apply-partial-selection`、`schedule-apply-stale-revision`、`schedule-apply-duplicate-item`、`schedule-apply-replace-existing`、`schedule-apply-replay`、`schedule-apply-empty` | 同上，换 `schedule_apply.json` |

  另需确认：每个写操作用例都带 `db_readback`（读回目标表行）；文案断言用 `ignore:["msg","input","ctx"]`。纯文本用例（`work_item_export.json`）不需要改 harness（设计稿 §2.2 第 4 条）。
  `quality_feedback` 的读回**只取稳定键**（`quality_feedback->>'usefulness'`、`quality_feedback->>'reason'`、`quality_feedback ? 'updated_at'`），不比较 `updated_at` 的绝对值，避免两侧时间戳抖动造成假差分。
- 本验收不能由下列满足：既有 9 组语料的 `diffs: 0`（那是旧基线）；上一轮 `run_local.sh` 的输出；`backend-go/README.md` 的 507 例。

#### Z4-T7 [整合] 文档

- 目标：`docs/api-reference.md` 增 13 个端点条目；`backend-go/README.md` 更新状态表与"已知差距"（新增的 AI 端点移出差距，仍未移植项保留）。
- 依赖：Z4-T6
- 文件归属：`docs/api-reference.md`、`backend-go/README.md`
- 迁移：无 ｜ 语料：无 ｜ 并行组：P7
- 验收：
  ```bash
  cd backend && .venv/bin/python -c "from app.main import app; print('\n'.join(sorted({r.path for r in app.routes if any(k in r.path for k in ('task-book','acceptance-evidence','adoption-feedback','schedule-suggestions'))})))" > /tmp/ai_routes.txt && wc -l /tmp/ai_routes.txt
  grep -c 'task-book\|acceptance-evidence\|adoption-feedback' docs/api-reference.md
  grep -c 'ai-drafts\|schedule-suggestions' backend-go/README.md
  ```
  期望：第一条命令输出不少于 8 行；后面两条 `grep -c` 均 ≥ 1，且文档中的路径与第一条命令输出逐条对应（人工逐行核对，把核对结果写进任务报告）。
- 本验收不能由下列满足：v1 文档的端点清单；`module-inventory.md`（本轮不改）。

#### Z4-T8 [整合] 冻结后全量回归与退出（唯一交付证据）

- 目标：一次性确认两侧与前端全绿。
- 依赖：Z4-T5、Z4-T7、Z3-T3
- 文件归属：无（只跑命令）
- 迁移：无 ｜ 语料：消费全部 ｜ 并行组：P8
- 验收（顺序执行，任何一步失败即停止并解除冻结）：
  1. `cd backend && .venv/bin/python -m pytest -q -p no:cacheprovider` → `0 failed`（记录 passed 数）。
  2. `cd backend && .venv/bin/ruff check app tests` → `All checks passed!`；`.venv/bin/pyright` → `0 errors`。
  3. `cd backend-go && go build ./... && go vet ./... && go test ./... -count=1` → 无 `FAIL`。
  4. `bash backend/scripts/parity/run_local.sh` → 14 组语料全部 `diffs: 0`（9 旧 + 5 新），末行 Go store 测试 `ok`。
  5. `cd frontend && npm run typecheck && npm run lint && npx vitest run` → 无 `error TS`、无 lint error、全部用例通过。
  6. PG 专项复跑（§0.4 起独立容器）：`RDTOOLS_TEST_POSTGRES_URL=... pytest tests/postgres/test_schedule_adoption_pg.py tests/postgres/test_ai_draft_adoption.py -q -p no:cacheprovider` → 全部通过。
- 本验收不能由下列满足：任何单项任务的定向测试；上一轮 `run_local.sh` 输出。

---

## 3. DAG（闭合、无环）

```
Z2-T1 (迁移: 2 新表 + 1 加列, 唯一 owner)
 ├─> Z1-T2 (F4 反馈) ──┬─> Z1-T3 (F5 应用) ──┐
 │                     └─> Z1-T4 (Go 草稿+Drafts+provider) ─┐
 ├─> Z2-T3 (F3 py) ─> Z2-T5 (F3 go)                         │
 └──────────────────────────────────────────> Z1-T5 (Go 排期) ┘
Z1-T1 (F1 审计) ─> Z1-T4
Z1-T4 ───────────> Z1-T5          (共享 provider 客户端, 只读消费)
Z2-T2 (F2 py) ───> Z2-T4 (F2 go)

Z4-T1 (client.ts) ──┬─> Z3-T1 ──┬─> Z3-T2
                    │           └─> Z3-T3
                    ├─> Z4-T2 ──┐
                    └─> Z4-T3 ──┴─> Z4-T5

Z1-T1..Z2-T5 全部完成 ─> Z4-T4 (路由注册) ─> Z4-T6 (5 语料 + run_local.sh) ─> Z4-T7 (文档)
Z4-T5、Z4-T7、Z3-T3 ─────────────────────────────────────────> Z4-T8 (冻结后全量回归)
```

跨区依赖已确认接受：Z2-T1 → Z1（不拆迁移文件，保持唯一迁移 owner）；五个语料保持 Z4-T6 唯一 owner。

边清单（逐条可核对）：

- Z2-T1 → Z1-T2、Z1-T3、Z1-T4、Z1-T5、Z2-T3
- Z1-T1 → Z1-T4；Z1-T2 → Z1-T3、Z1-T4；Z1-T3 → Z1-T5；Z1-T4 → Z1-T5
- Z2-T2 → Z2-T4；Z2-T3 → Z2-T5
- Z4-T1 → Z3-T1、Z4-T2、Z4-T3；Z3-T1 → Z3-T2、Z3-T3
- {Z1-T1..Z1-T5, Z2-T1..Z2-T5} → Z4-T4
- Z4-T4 → Z4-T5、Z4-T6；Z4-T6 → Z4-T7
- {Z4-T5, Z4-T7, Z3-T3} → Z4-T8

无环检查：所有边指向后续阶段（P1→P8），Z4-T1 是前端唯一入口且无入边。闭合检查：Z4-T8 依赖覆盖全部前序任务。

---

## 4. 并行分组（同组内不共享任何可写文件）

| 组 | 可同时执行 | 文件不相交说明 |
|---|---|---|
| P1 | Z1-T1、Z2-T1、Z2-T2、Z4-T1 | `ai/drafts/adoption.py` / `models+alembic` / `work_items/task_book*` / `frontend/api/client.ts` |
| P2 | Z1-T2、Z2-T3、Z2-T4、Z3-T1 | `ai/adoption_feedback.py` / `work_items/acceptance_evidence*` / `backend-go task_book*` / `AdoptionFeedbackPrompt.tsx` |
| P3 | Z1-T3、Z1-T4、Z2-T5、Z3-T2、Z4-T2、Z4-T3 | `sprints/*` / `backend-go ai+config+ai_drafts+ai_budget*` / `backend-go acceptance_evidence*` / `RequirementAIPanel.tsx` / `TaskBookExportButton.tsx` / `AcceptanceEvidencePanel.tsx` |
| P4 | Z1-T5、Z3-T3 | `backend-go schedule_apply*` / `Sprints.tsx` |
| P5 | Z4-T4 | 独占 `main.py`、`server.go`、`test_route_coverage.py` |
| P6 | Z4-T5、Z4-T6 | `schema.d.ts+WorkItemDetailPage.tsx` / `corpus/*.json+run_local.sh` |
| P7 | Z4-T7 | 独占两份文档 |
| P8 | Z4-T8 | 只跑命令 |

强制规则：
1. 要改串行文件（§1）的任务在所属组内唯一。
2. `corpus/*.json`、`run_local.sh`、`seed.py`、`client.ts`、`schema.d.ts`、`main.py`、`server.go`、`run_parity.py`、迁移文件：同一时间只有一个 owner；本轮 `seed.py` 与 `run_parity.py` 无人写。
3. Go 侧：`internal/api/server.go` 归 Z4-T4；`internal/store/{ai_drafts,ai_feedback,schedule_apply,ai_budget}.go` 与 `internal/ai/provider.go` 归 Z1；`internal/store/store.go` 本轮不改。
4. 前端不新建功能级 api 模块（设计稿 §6-A12）。

---

## 5. 人日粗估（仅供参考，不含验收与观察期；**不计入 S11 的 6 人日**）

| 任务 | 人日 | 任务 | 人日 |
|---|---:|---|---:|
| Z1-T1 | 0.25 | Z2-T4 | 0.75 |
| Z1-T2 | 1.0 | Z2-T5 | 1.0 |
| Z1-T3 | 1.5 | Z3-T1 | 0.5 |
| Z1-T4 | 3.0 | Z3-T2 | 1.0 |
| Z1-T5 | 2.0 | Z3-T3 | 1.0 |
| Z2-T1 | 1.25 | Z4-T1 | 0.25 |
| Z2-T2 | 1.0 | Z4-T2 | 0.5 |
| Z2-T3 | 1.25 | Z4-T3 | 1.0 |
| Z4-T4 | 0.5 | Z4-T5 | 0.5 |
| Z4-T6 | 2.0 | Z4-T7 | 0.5 |
| Z4-T8 | 0.5 | **合计** | **≈21.25** |

---

## 6. 与现有流程的对应

| 节奏段 | 任务 |
|---|---|
| Python 参照 | Z1-T1、Z1-T2、Z1-T3、Z2-T1、Z2-T2、Z2-T3 |
| Go 候选 | Z1-T4、Z1-T5、Z2-T4、Z2-T5 |
| 差分语料 | Z4-T6 |
| 前端 | Z3-T1、Z3-T2、Z3-T3、Z4-T1、Z4-T2、Z4-T3、Z4-T5 |
| 文档与退出 | Z4-T7、Z4-T8 |

对接 `backend-go/README.md`「等效性怎么验」：新语料同样走"一次性 PostgreSQL + 固定身份 + 两侧并跑 + `reset_sql`/`db_readback`"。若差分出现分歧且确认 Python 行为是缺陷，按设计稿 §6-A1 处理（只有外键/主键类变更需要先确认）。

---

## 7. 非目标复述（执行时不得顺手扩大）

1. 不改既有 9 组语料的用例与判定；不改 `seed.py`；不改 `run_parity.py`。
2. 不改 `authz` 语义、不新增权限资源。
3. 不支持 Intake 部分采纳、不做字段级 PATCH、不做 by-key 导出、不移植 `specs`。
4. 不做跨迭代搬移、不做审计读端点、不扩展 `/ai/decision-metrics`、不做反馈自动排序。
5. 不解冻 AI 自治；不新增 worker/scheduler 作业类型。
6. 不改 S11 的预算口径与 `module-inventory.md`；本轮工作量另计。
7. 不提交、不推送、不切换到其它分支；不覆盖用户未跟踪文件（`ai-pm-product-review.md`、`docs/manual/`）。
