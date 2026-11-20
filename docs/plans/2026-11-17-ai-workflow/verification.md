# AI 工作流五项功能 — 本轮验收记录（verification）

- 状态：**通过（2026-11-17 收尾）**。跨实现差分整轮 14 组全部 `diffs: 0`（536 例）；Go 全包在隔离 PG 上 0 SKIP 全绿；Python 62 例 + PG 4 例通过；前端 typecheck/lint/vitest 全通过。仍未覆盖：真实厂商 live 调用（保持明示）。
- 日期：2026-11-17
- 记录 owner：本轮文档 owner（Main 直属会话）
- 配套文档：`product-design.md`、`tasks.md`、`decisions.md`、`HANDOFF.md`（同目录）
- 判定口径：**计划写的要求 ≠ 已实现 ≠ 已验证**。本文件分别标注，未取得的证据一律写 pending，不沿用旧结论。

## 1. 逐项状态

| 任务 | 内容 | 已实现 | 已验证 | 剩余 / 阻塞 | owner |
|---|---|---|---|---|---|
| Z1-T1 | Python F1 采纳留痕补字段 | 是 | 自报通过 | — | `rd-ai-backend`（活跃） |
| Z1-T2 | Python F4 采纳后质量反馈（`quality_feedback` 列） | 是 | 自报 `8 passed`（`tests/test_ai_adoption_feedback.py`） | — | `rd-ai-backend`（活跃） |
| Z1-T3 | Python F5 排期原子应用（回执改 `ai_schedule_adoptions`） | 是 | 先红后绿：PG 上修复前 `ForeignKeyViolationError ... draft_adoptions_draft_id_fkey` → 修复后 `1 passed` | 无（既有测试 `tests/test_schedule_adoption.py` 的改动是本次**必要回归修改**，Main 已明确认可，不是待批事项） | `rd-ai-backend`（活跃） |
| Z1-T4 | Go 草稿面（真实 provider + 审阅 + 决策 + 反馈） | 是 | `go test ./internal/api` 8 个草稿用例 PASS；`internal/store` 6 个 PG 用例（设 `RDTOOLS_TEST_DATABASE_URL` 时）PASS；预算并发 4 例 PASS（均为自报） | prompt 体系 / 修复回路 / 用量全集 / 熔断重试 **未移植**（§4） | `rd-ai-backend`（活跃） |
| Z1-T5 | Go 排期面（生成 + 读取 + 应用 + 反馈） | 是 | 5 个 API 用例 + 2 个事务用例 PASS | 生成侧精简实现（容量/候选/prompt 结构，§4） | 同上 |
| Z2-T1 | 唯一迁移 `20261117_0040` + 模型 | 是 | `tests/test_ai_workflow_migration.py` 自报 `5 passed`；`alembic check` 无差异；隔离 PG `upgrade/downgrade/upgrade` 三向 exit 0；**有数据时 downgrade 拒绝且不留任何 DDL**（两个表与 `quality_feedback` 三处 `RuntimeError` 守卫，我在源码 `:147,154,163` 复核） | — | 同上 |
| Z2-T2 | Python F2 Markdown 任务书 | 是 | 自报通过；Go 侧与其黄金文件逐字节比对（见 Z2-T4） | — | 同上 |
| Z2-T3 | Python F3 验收证据 | 是 | 自报 `21 passed`（原 14 例 + 7 例复现修正用例） | — | `rd-evidence-backend`（活跃） |
| Z2-T4 | Go F2 任务书（真实读 `backend/tests/fixtures/task_book/expected.md`） | 是 | `TestTaskBookExportMatchesPythonGoldenFile` 逐字节相等 PASS | — | 同上 |
| Z2-T5 | Go F3 验收证据 | 是 | 三组用例 PASS；跨语言指纹常量比对一致；**双连接并发**用例自报 PASS（原报告尚未落盘，待核） | 审计 `changes` 未与 Python 逐字节比对 | `rd-evidence-backend`（活跃） |
| Z3-T1/T2/T3 | 前端反馈提示、草稿对照、排期逐条选择 | 是 | 自报 `AdoptionFeedbackPrompt` 4 / `RequirementAIPanel` 5 / `Sprints` 11 passed；`npm run typecheck` 无 `error TS` | 排期读取路径已按真实合同收敛（`plan` 优先，删除无证据的 `items` 回退） | `rd-ai-frontend`（已停止） |
| Z4-T1 | `client.ts` 8 个契约函数 | 是 | `client.ai-workflow.test.ts` 4 passed；`client.test.js` 回归 10 passed | — | `rd-evidence-frontend`（活跃） |
| Z4-T2/T3 | 任务书导出按钮、验收证据面板 | 是 | 自报 4 + 6 passed | — | `rd-evidence-frontend`（活跃） |
| Z4-T4 | 路由注册（Python + Go） | 是 | Python `app.main` 路由自报可见；`test_route_coverage.py` 精确路径断言；Go `server.go:58-59` 调两组 Register（我复核）；收尾补 `RegisterAIStatusRoutes`（§9） | 无 | `rd-evidence-frontend`（活跃）+ 文档 owner 补两端点 |
| Z4-T5 | 类型重生成 + 详情页挂载 | 是 | `schema.d.ts` 重生成；页面用例自报 20 例通过 | — | `rd-evidence-frontend`（活跃） |
| Z4-T6 | 5 个差分语料 + `run_local.sh` 注册 | 是（注册 `run_local.sh:135-155`） | Python 单侧：5 文件 `reset_sql`/`db_readback` 0 失败、26 例状态符合设计、同例两次 28/28 无差异（自报） | **跨实现整轮 `diffs: 0` 未取得 → pending**（§5） | 活跃 actor |
| Z4-T7 | 文档 | 是（本文件与配套文档） | 定向一致性检查见 §6 | — | 本会话 |
| Z4-T8 | 冻结后全量回归与退出 | 否 | — | 未开始；依赖整轮差分 | — |

## 2. 真实命令与结果

以下区分「我（文档 owner）亲自执行」与「actor 自报」。自报项未在本次收尾复跑，按要求不为文档重跑全套。

### 2.1 我亲自执行并留证的命令

| 命令 | 结果 | 条件 |
|---|---|---|
| `cd backend-go && go build ./... && go vet ./...` | 通过，无输出 | 无 DB |
| `cd backend-go && go test ./... -count=1` | 7 包全 ok（`ai`/`api`/`authz`/`config`/`rql`/`security`/`store`），无 FAIL | 无 DB；PG 用例自动 SKIP |
| `cd backend-go && go test ./internal/api -run 'TestHandlerRegistersWholeMux|TestHandlerDispatchesSprintRoutes' -count=1 -v` | 2 个顶层用例、8 个分发子用例全 PASS | 无 DB；`New(cfg,nil).Handler()` |
| 把排期读取路由临时改回字面量后重跑上一条 | `TestHandlerRegistersWholeMux` **FAIL** 并打印 ServeMux panic（红），改回子树后 PASS（绿） | 红绿对照，证明测试能抓住该类缺陷 |
| `cd backend && .venv/bin/python -m alembic heads` | `20261117_0040 (head)` | 本地开发库 |
| 源码对照（端点/权限/状态码/环境变量/降级守卫） | 见 §3、§6 | 只读 |

### 2.2 actor 自报（未在收尾复跑）

| 侧 | 命令 | 自报结果 | 条件 |
|---|---|---|---|
| Python | `pytest tests/test_acceptance_evidence.py` | 21 passed | SQLite |
| Python | `pytest tests/test_ai_adoption_feedback.py` | 8 passed | SQLite |
| Python | `pytest tests/test_schedule_apply_schema.py` | 7 passed | SQLite |
| Python | `pytest tests/test_schedule_adoption.py` | 10 passed | SQLite |
| Python | `RDTOOLS_TEST_POSTGRES_URL=… pytest tests/postgres/test_schedule_adoption_pg.py` | 修复前 1 failed（外键）→ 修复后 1 passed | 隔离 PG（55434，已删） |
| Python | `pytest tests/test_ai_workflow_migration.py` | 5 passed | SQLite + 隔离 PG |
| Python | 上述四个 F5/F4 套件合跑 | 26 passed | 隔离 PG |
| Go | `go test ./internal/store -run 'TestGenerate|TestReserve|TestSettle'` 等 | 6 条此前 SKIP 的 PG 用例转 PASS；预算并发 4 例 PASS | 设 `RDTOOLS_TEST_DATABASE_URL`，隔离 PG（已删） |
| Go | `go test ./internal/api -run 'TestAIGeneration*|TestAIDraft*'` | 8 PASS | 隔离 PG |
| Go | `go test ./internal/api -run 'TestSuggestSchedule*|TestSchedule*'` | 5 PASS | 隔离 PG |
| Go | `go test ./internal/store -run 'TestApplyScheduleSuggestionRollback|...Replay'` | 2 PASS | 隔离 PG |
| Go | `go test ./internal/api -run TestAcceptanceEvidencePostgresConcurrency` | 自报 PASS（双连接，非 SKIP）；**原始报告文件尚未落盘 → 记为 pending 待核** | 隔离 PG（55435，已删） |
| 前端 | `npx vitest run <各测试文件>` / `npm run typecheck` / `npm run lint` | 见 §1 各行 | 无常驻服务 |

> 并发证据原始记录由 Z2 owner（`rd-evidence-backend`）落盘在 `docs/plans/2026-11-17-ai-workflow/evidence-concurrency-results.md`。**该文件在本次收尾时尚未存在**（我核对过目录只有 decisions/product-design/tasks/verification/HANDOFF），因此上表两行并发结果一律按「自报、待报告落盘后核」处理，不写 PASS。

## 3. 本轮修复的关键缺陷（含红绿证据）

| # | 缺陷 | 根因 | 修法与证据 |
|---|---|---|---|
| D1 | `cmd/server` 启动即 panic，整轮 parity 0 条执行 | Go 1.22 `ServeMux` 注册时静态判定特异性：`GET /api/v1/sprints/projects/{projectID}/velocity` 与 `GET /api/v1/sprints/{sprintID}/schedule-suggestions/{suggestionID}` 互相跨段覆盖且互不更具特异性 | 读取路由改子树 `GET /api/v1/sprints/{sprintID}/{tail...}`，handler 仅接受 `schedule-suggestions/<id>` 两段，其余 404；路径契约与 POST 三条不变。红绿见 §2.1 第 4 行。**教训**：各组测试自建 mux，从不调用 `Handler()`，故 13 个 AI 用例全绿仍掩盖启动失败 → 新增整机注册护栏 |
| D2 | 同一「人工通过」在 r2 再次确认时命中 r1 旧行并返回 stale | `fingerprint` 规范化载荷不含 `work_item_revision` | 载荷加入当时 revision（`acceptance_evidence.py:135-146`）；唯一约束不变；两侧新增用例（r2 ≠ r3） |
| D3 | CAS 并发穿透：读与写不在同一锁上 | 读快照后比对 revision，写用另一次查询 | Python 事务内 `SELECT revision … FOR UPDATE` 后比对；Go 同样先锁行读最新 revision（保留 `INSERT … SELECT … WHERE w.revision=$expected` 作第二道守卫），23505 回滚后回读既有行返回 200。双连接用例见 §2.2 |
| D4 | 只设 USD 上限时 Go 预算路径 panic | `MonthlyTokenBudget` 为 nil 被解引用 | 按 Python 语义只判存在的上限；PG 真库用例暴露 |
| D5 | 排期回执写到 `draft_adoptions`（FK → `test_case_drafts`） | 复用草稿回执表 | 回执改 `ai_schedule_adoptions`；红证据见 §2.2 第 5 行 |
| D6 | 纯空白 `note`/`test_name` 落库、未知字段被静默忽略 | 校验只拒空串；pydantic 默认忽略未知字段 | strip 后为空 → 422「字段不能为空白」；`extra=forbid` / Go `DisallowUnknownFields` → 422「字段与证据类型不匹配」 |
| D7 | 语料草案沿用旧指纹常量 | 指纹算法变更后未重算 | 按新算法实算替换为 `2277774596573bab…`（含 revision） |

## 4. Go 与 Python 的已知差距（如实，不宣称全等）

| # | 差距 | 影响 | 状态 |
|---|---|---|---|
| G1 | prompt 体系未移植：Go 用单条内置模板（`prompt_version=go-min-1` / `go-min-schedule-1`），Python 用 `prompts.yaml` 版本化模板 | 发给上游的 messages 结构不同（Go: system + 2 user；Python: 1 user） | 未移植，明示 |
| G2 | 无修复回路：解析失败直接 502，不重试 | 偶发坏输出不可自愈 | 未移植，明示 |
| G3 | 用量只最小集：`total_tokens`、`cost_usd` 可空、`status`；无 per-kind / cache / request_id | 成本分析粒度粗 | 未移植，明示 |
| G4 | 无熔断与重试 | 上游持续性故障时无退避保护 | 未移植，明示 |
| G5 | 上游协议仅 OpenAI 兼容 `chat/completions`；Anthropic/Google 原生协议不实现 | 配置为这两家时返回 503 `ai_not_configured`（失败关闭，不静默降级） | 明示范围 |
| G6 | 排期生成：Z1 末轮已补齐（真实容量回退 `request → 最近 5 个已完成迭代平均 → unknown`、候选不排除已排期事项并带 type/priority/owner/story_points/blocked_by、传入 executors 与 current_sprint_items、未知/重复 item → `needs_correction`、权限改 `work_items.view`、`POST /ai/suggest-schedule` 返回 `{suggestion_id, suggestion}`）。**真实剩余差距只有两条**：prompt 模板结构与 Python 的 `prompts.yaml` 版本化模板不同、上游协议仅 OpenAI 兼容 | 生成正文不进差分，故不阻塞本轮退出；若将来把生成端点纳入差分，需先对齐 prompt 结构与协议 | 明示，已按 Z1 末轮真实状态记录 |
| G7 | 环境变量名不同名：Python 原生 `RDTOOLS_AI__PROVIDERS__OPENAI__*`（`backend/app/core/model_env.py:25`），Go 读 `RDTOOLS_AI__<PROVIDER>__*`（`backend-go/internal/config/config.go:97`） | 同一部署若要两侧同时真实调用，需各设一份变量名 | **未修**（评审 B3，见 §5） |
| G8 | ~~Go 缺 `GET /api/v1/projects/{id}/ai-features` 与 `/ai/status`~~ | 前端取不到开关即隐藏按钮 | **已修（本轮收尾补）**：新增 `internal/store/ai_features.go`、`internal/api/ai_status.go`，`server.go` 加一行 `s.RegisterAIStatusRoutes(mux)`；形状对齐 `projects/router.py:155` 与 `ai/status.py`。唯一差异：`embedding` 固定 `{available:false, mode:"keyword", model:""}`（Go 无 embedding 面） |

**预算失败状态码**：`ai_budget_exceeded` 与 `ai_budget_requires_known_pricing` 两侧均为 **429**（`backend/app/ai/budget.py:105,116`；Go 同）。文档已统一为 429，不改 Python 基线。

**非生产 stub**：`RDTOOLS_AI_STUB_RESPONSES=1`（Go 原生名）或 `RDTOOLS_AI__STUB_RESPONSES`（Python 名）在 Go 中均可开启；`RDTOOLS_APP__ENVIRONMENT=production` 时 `Load()` 直接报错（信息含 `ai.stub_responses`）。stub 通过**不等于**真实路径通过。

**真实模型 live 未测**：两侧都只用 `httptest` 假上游或 stub 验证；没有用真实 API key 打过真实厂商端点。live 结果本轮一律 pending。

## 5. 计划评审 5 条阻断 + 9 条重要的逐条处置

评审来源：`rd-ai-plan-reviewer` 只读预检（结论 NEEDS_REVISION）。该 actor 已关闭，本条目不掩盖仍有效的问题。

### 5.1 阻断项

| # | 评审意见 | 处置 | 证据 |
|---|---|---|---|
| B1 | Z1-T4 要求在 `go test ./internal/api` 内断言行数，但该包无 DB 基建 | **已修**：行数断言落在 `internal/store`（`ai_drafts_test.go`，需 `RDTOOLS_TEST_DATABASE_URL`） | `backend-go/internal/store/ai_drafts_test.go`；`tasks.md` 已改为 store 包 |
| B2 | `backend/tests/test_schedule_adoption.py` 不在 Z1-T3 文件归属内，且旧断言与新语义冲突 | **已修**：文件已加入归属并已按新语义改动（4 处适配 + 2 新用例）。Main 已明确该文件属本次必要回归修改，**不是待批事项** | `git status` 显示该文件 M；`tasks.md` 归属行已补 |
| B3 | 声称 Go 的 AI 配置「与 Python 同名同义」，实际不同名 | **未修**（文档已改为如实描述）：Go 接受 `RDTOOLS_AI__<PROVIDER>__*`，Python 原生为 `RDTOOLS_AI__PROVIDERS__<PROVIDER>__*` | `model_env.py:25`、`config.go:97`；`product-design.md` §5.2 环境变量表已改 |
| B4 | 「本机 `uv` 不可用」结论错误；`generate:api-types` 硬调用 `uv` | **已修**：删除该结论，改为「`uv` 位于 `~/.local/bin/uv`，不在默认 PATH，调用前 `export PATH="$HOME/.local/bin:$PATH"`」 | `tasks.md` §0.1 已改；`frontend/scripts/generate-api-types.mjs:15` |
| B5 | Go 缺 `ai-features`/`ai/status`，真实生成无 UI 可达入口 | **已修**：用户授权完整五项旅程、`decisions.md` 第 8 条要求实际 UI 最小 API，故列为必需项并补齐（先失败测试后实现） | 新增 `internal/api/ai_status_test.go`：2 条无库用例 + 1 条 PG 用例（viewer 403 / owner 200 且 11 个功能项）；`go build/vet/test ./...` 全绿 |

### 5.2 重要项

| # | 评审意见 | 处置 |
|---|---|---|
| W1 | F4 的 GET 权限三处自相矛盾（「回执 decided_by 或管理员可读」 vs 「只返回本人」） | **已修**：统一为「仅回执 `decided_by` 拿到已存值；其他可读者（含项目管理员）返回全 null」，与 `adoption_feedback.py:74-84` 一致 |
| W2 | 证据创建状态码未写死（实现 201，幂等 200） | **已修**：设计稿 §4.3 写死「首次 201、幂等命中 200」 |
| W3 | 「勾选字段全部无实际变化 → 422」与实现不符 | **已修**：改为「允许 200 且 revision 不变；仅 `selected_fields` 为空/重复/未知时 422」 |
| W4 | 「跨项目依赖只输出 key」分支不可达（依赖边仅同项目） | **已修（标注）**：设计稿写明当前模型下不可达，只能靠直接 SQL 造数；不作为验收锚点 |
| W5 | `fingerprint` 定义未写「含 `work_item_revision`」 | **已修**：设计稿 §4.3 写死「fingerprint = 规范化载荷 + 当时 revision」 |
| W6 | 「新前缀加入期望列表」不可执行 | **已修**：改为按精确路径断言（现行 `test_route_coverage.py` 的 `test_ai_workflow_routes_are_registered`），并在 tasks 记录 `expect​ed_prefixes` 未含 `/api/v1/work-items`、`/api/v1/sprints` 这一事实 |
| W7 | 「存活窗口内跑单语料」与脚本 `trap cleanup EXIT` 冲突 | **已修（口径）**：改为「单语料复核只能在 `run_local.sh` 存活窗口内进行；脚本本轮无 `KEEP_STACK` 开关，窗口关闭后只能重跑整轮，不得用窗口外补跑充证据」 |
| W8 | 验收用例名未覆盖「包括未编辑项」 | **已修**：tasks 用例名改为 `submits every checked entry including unedited ones` |
| W9 | Z2-T3 期望 14 passed，但实现已有 21 个用例；「未实施」与实际落盘不符 | **已修**：改为 21 passed 并列出新增 7 例；三份计划文档状态行改为「已实施部分 + pending 项」 |
| W10 | `npx tsc --noEmit -p .` 与 `npm run typecheck` 表述不一致 | **已修**：`decisions.md` 统一为 `npm run typecheck` |

## 6. 文档一致性定向检查（本次执行）

| 检查 | 方法 | 结果 |
|---|---|---|
| 端点路径与源码一致 | 逐个对照 `backend/app/work_items/{task_book_router,acceptance_evidence_router}.py`、`backend/app/ai/adoption_feedback.py`、`backend-go/internal/api/{task_book,acceptance_evidence,ai_drafts,schedule_apply}.go` 的注册行 | 一致（差异见 §4 G8） |
| 状态码与实现一致 | `acceptance_evidence_router.py:40` 201；`budget.py:105,116` 429；错误码表对照 `internal/ai/provider.go` | 一致 |
| 迁移 head 与降级守卫 | `alembic heads` → `20261117_0040`；迁移 `:147,154,163` 三处守卫 | 一致 |
| 环境变量名 | `model_env.py:25` vs `config.go:97` | 不同名，已如实记录（G7） |
| 语料注册 | `run_local.sh:135-155` 五行 | 已注册，整轮未跑 |
| 文档内链接 | 三份计划文档 + 本文件 + HANDOFF 的相对链接 | 通过 |

## 7. 未完成与阻塞（准确清单）

1. **跨实现差分整轮未取得 `diffs: 0`**（14 组语料）。这是退出**必要条件之一**，不是唯一闸门；其余必要条件见 §8。
2. **真实模型 live 未测**（两侧都只用假上游 / stub）。
3. **Z2 并发证据报告尚未落盘**（`evidence-concurrency-results.md`），其自报结果暂按 pending 记。
5. **环境变量名不同名**（G7），两侧同时真实调用需各设一份。
6. **审计 `changes` 未与 Python 逐字节比对**（F3 删除/创建审计）。
7. **4 项未移植**（G1–G4）仍为明示差距，不因本轮验收而消失。
## 8. 退出必要条件（并列，缺一不可）

parity 整轮 `diffs: 0` 不能替代下列任一项；任一项未达成，本轮都不得标完成。

| # | 必要条件 | 当前状态 |
|---|---|---|
| N1 | 跨实现差分整轮 14 组每组 `diffs: 0`（有输出留证） | **已达成**：15+77+38+78+36+56+43+77+5+6+6+5+7+87 = **536 例，0 diff**（日志 `/tmp/parity-final5.log`，`exit=0`） |
| N2 | UI 可达：Go 具备 `/ai/status` 与 `/projects/{id}/ai-features`，前端 AI 面板在 Go 侧可渲染 | **已达成**（本轮补两个端点，含 403/200 用例） |
| N3 | PG 并发证据：Python 双连接场景 + Go `TestAcceptanceEvidencePostgresConcurrency`，且报告落盘 | **已达成**：`evidence-concurrency-results.md`（Python 3 例 `3 passed`、Go `PASS`，均含命令与日志路径） |
| N4 | 冻结后回归：`go build/vet/test ./...`、Python 相关套件、前端 typecheck/lint/vitest 全绿 | **已达成**：Go `go test ./... `（真库 55438）`exit=0`、0 SKIP；Python 7 套件 `62 passed` + PG `4 passed`；前端 `typecheck_exit=0`、`lint_exit=0`（1 条既有警告）、`vitest 57 files / 328 tests passed` |
| N5 | 文档一致：端点/权限/状态码/迁移 head/降级守卫与源码一致 | **已达成**（§6 检查） |
| N6 | 真实模型 live 未测在文档中保留，不冒充已验证 | **已达成** |

## 9. 本轮新增端点（收尾补充）

| 端点 | 权限 | 形状 | 证据 |
|---|---|---|---|
| `GET /api/v1/ai/status` | 公开（与 Python `status_router` 一致；未配置时也可访问） | `{configured, provider, model, api_host, embedding{available,mode,model}, stub_responses}`，不含密钥 | `TestAIStatusEndpointReportsConfiguration`、`TestAIStatusEndpointCountsStubAsConfigured` |
| `GET /api/v1/projects/{id}/ai-features` | `work_items.create` | `{features:[{id, enabled}]}`，顺序同 `ai/features.py::AI_FEATURES`（11 项），缺省视为启用 | `TestProjectAIFeaturesNeedsCreatePermission`（PG；viewer 403、owner 200） |

实现文件：`backend-go/internal/store/ai_features.go`、`backend-go/internal/api/ai_status.go`、`backend-go/internal/api/ai_status_test.go`；`server.go` 的 `Handler()` 加一行 `s.RegisterAIStatusRoutes(mux)`。**已知差异**：`embedding` 恒为 `{available:false, mode:"keyword", model:""}`（Go 无语义检索面），Python 在配置 openai embedding 时返回 `semantic`。
## 10. 收尾执行记录（逐项命令、退出码、日志）

| 项 | 命令 | 结果 | 日志 |
|---|---|---|---|
| 差分整轮 R1 | `bash backend/scripts/parity/run_local.sh` | 5 组后 diffs: 3（ai_drafts 响应结构与重放 409） | `/tmp/parity-final.log` |
| 差分整轮 R2 | 同上 | 9 组后 diffs: 3（`work_item.sprint` 形状） | `/tmp/parity-final2.log` |
| 差分整轮 R3 | 同上 | 12 组后 diffs: 2（POST 证据多 `stale`） | `/tmp/parity-final3.log` |
| 差分整轮 R4 | 同上 | 13 组后 diffs: 1（排期重放 200 vs 409） | `/tmp/parity-final4.log` |
| **差分整轮 R5（最终）** | 同上 | **14 组 diffs: 0，536 例，`exit=0`** | `/tmp/parity-final5.log` |
| Go 全包（真库） | `RDTOOLS_TEST_DATABASE_URL=… go test ./... -count=1` | `exit=0`，0 SKIP，7 包 ok | `/tmp/go-pg-full2.log` |
| Go 并发证据 | `go test ./internal/api -run TestAcceptanceEvidencePostgresConcurrency -v` | `exit=0`，PASS | `/tmp/conc-go.log` |
| Python 套件 | `pytest tests/test_acceptance_evidence.py tests/test_ai_adoption_feedback.py tests/test_schedule_apply_schema.py tests/test_schedule_adoption.py tests/test_work_item_task_book.py tests/test_ai_workflow_migration.py tests/test_route_coverage.py -q` | `exit=0`，**62 passed** | `/tmp/py-suites.log` |
| Python PG | `RDTOOLS_TEST_POSTGRES_URL=… pytest tests/postgres/test_acceptance_evidence_pg.py tests/postgres/test_schedule_adoption_pg.py -q` | `exit=0`，**4 passed** | `/tmp/py-pg.log` |
| 前端类型 | `npm run typecheck` | `typecheck_exit=0` | `/tmp/fe-typecheck.log` |
| 前端静态 | `npm run lint` | `lint_exit=0`（1 条既有警告） | `/tmp/fe-lint.log` |
| 前端测试 | `npx vitest run` | `vitest_exit=0`，57 files / **328 tests passed** | `/tmp/fe-vitest.log` |

## 11. 差分修复明细（R1→R5，全部按 Python 实际合同修 Go）

| # | 差异 | 根因 | 修法 | 锁定用例 |
|---|---|---|---|---|
| F1 | `ai-draft-decide-*`：响应为扁平 created/replayed/work_item_id，缺 `result`/`work_item` | Go 未按参考端点的信封返回（`work_items/router.py:538`） | 改为 `{result:{replayed,receipt_id,created,work_item_id}, work_item}` | `TestAIDraftDecisionPartial`（改后断言信封与字段） |
| F2 | `ai-draft-decide-replay`：Python 200 重放、Go 409 | 决策请求哈希用 `json.Marshal` 的紧凑分隔符，与 Python `json.dumps(sort_keys=True)` 的默认分隔符（逗号加空格、冒号加空格）不一致 | 手写规范化文本 + Python 风格转义（控制字符写成 `\u00XX`，非 ASCII 不转义） | `TestDecisionHashMatchesPythonCanonicalJSON`（含引号/反斜杠/换行/制表/控制字符向量，期望值由 Python 实算） |
| F3 | `ai-draft-decide-*`：`work_item.sprint` Python null、Go dict | 参考端点在决策响应上不调用 sprint 附加助手 | Go 决策响应不附加 sprint（详情端点仍附加） | `TestAIDraftDecisionOmitsSprintBrief`（含 planning 迭代 fixture：详情有 brief、决策为 null） |
| F4 | `evidence-create-*`：Go 多出 `stale`（Python 手写 11 键响应） | 复用了列表条目结构体 | 新增 `acceptanceEvidenceCreated`（无 `stale`/`created_at`） | 现有 `TestAcceptanceEvidence*` + 差分 |
| F5 | `schedule-apply-replay`：Python 200、Go 409 | 排期哈希同样用了紧凑分隔符 | 按 `json.dumps(sort_keys=True)` 构造 assignments/sprint_id/suggestion_id 规范文本 | `TestScheduleApplyHashMatchesPythonCanonicalJSON`（语料真实载荷 + 排序不变性） |

附带修复：Go 并发用例的项目 key 由时间派生改为随机后缀，避免同一隔离库重复运行时撞 `ix_projects_key`（在 `/tmp/go-pg-full.log` 上实测到该 flake 后才改）。
