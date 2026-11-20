# AI 工作流五项功能产品设计（修订版 v3，实现与验收状态见 verification.md）

- 状态：设计稿（**未实现**），已按 `docs/plans/2026-11-17-ai-workflow/decisions.md` 的 12 条已授权决策收敛；**v3 修订**：F4 用独立 `quality_feedback` 列、Go 生成走真实 provider 路径、证据复用规则放宽
- 日期：2026-11-17
- 配套：`docs/plans/2026-11-17-ai-workflow/tasks.md`（四个实现分区、DAG、逐任务命令）
- 上游依据：`ai-pm-product-review.md`（P1-1、P1-5）、`docs/plans/2026-11-15-go-rewrite/module-inventory.md:133`（S11）、`backend-go/README.md:82,86`（已知差距）
- 写作约定：**已确认事实**给 `文件:行` 或函数名；**推断**明确标注；默认假设与升级触发集中在 §6

---

## 0. 本版结论

1. 五项功能都保留，范围收敛到"本轮可端到端走通的最小路径"：生成、读取、审阅、采纳/应用、反馈、排期、任务书导出、人工证据。
2. **不新增草稿读端点**：`payload.original_values` 已是完整旧值快照（`backend/app/work_items/ai_requirement_drafts.py` 的 `_snapshot()`，由 `create_refinement_draft` 写入 `payload["original_values"]`），前端可直接对照当前值/建议值/是否变化。F1 的后端改动只剩"审计补记选中字段"。
3. **不为 F1 新增回执列**：F1 不加 `selected_fields`/`applied_changes` 列。`request_hash` 已把 `selected_fields` 计入哈希（`backend/app/ai/drafts/adoption.py` 的 `_content_hash()`），审计补记字段名与计数即可。
4. **F4 保留旧 `feedback` 语义，另加 `quality_feedback` JSON 列**：`ai_draft_adoptions.feedback` 继续只存决策 note 的副本（旧语义不变）；`ai_schedule_suggestions.feedback` 仍不写。质量反馈写新列 `quality_feedback`，两张回执表同合同（`usefulness`/`reason`/`updated_at`）。列变更随唯一迁移落地；不新建指标系统、不扩展 `/ai/decision-metrics`。
5. **F2 只保留按 id 端点**：不移植 `by-key`，不读取规约（specs），依赖目标不可见时只输出 key。
6. **F3 不以 specs 为前提**：结论由"人工证据 + 当前 revision"三态判定；旧 revision 证据标 `stale`，不参与当前结论；PR 链接永不宣称通过。
7. **F5 保留一张新回执表**：修 `apply_schedule_suggestion` 把回执写进 `draft_adoptions`（外键指向 `test_case_drafts.id`）的缺陷；请求补 schema、补 `operation_id` 幂等、补 `replace_existing` 改派。
8. **迁移只有一个文件、一个 owner**：新增 `ai_schedule_adoptions`、新增 `work_item_acceptance_evidence`、并对既有 `ai_draft_adoptions` 加一列 `quality_feedback`（JSON NULL）；`down_revision = "20261001_0035"`（当前唯一 head，`backend/.venv/bin/python -m alembic heads` 实测输出 `20261001_0035 (head)`）。
9. **差分 harness 不需要改**：`run_parity.py` 已能比较纯文本响应（见 §2.2 事实 5），因此"给 harness 加 `compare:text`"这项前置工作取消。
10. **Go 生成路径是真实调用，不是 501**（§5.2）：Go 默认模式走最小真实 provider 调用链（配置 → 功能开关 → 预算预留 → HTTP 调用 → 解析 → 落库 → 结算写用量），复用 Python 的配置、安全、预算与权限语义；`RDTOOLS_AI_STUB_RESPONSES=1` 仅在非生产返回固定草稿。`501` 不再是可接受的最终状态。差分仍只覆盖"读/审阅/采纳/应用/反馈/导出/证据"，不覆盖生成正文。

---

## 1. 前提、不变式与非目标

| 项 | 内容 |
|---|---|
| 双实现 | Python 参照（`backend/app/**`）+ Go 候选（`backend-go/internal/**`），差分由 `backend/scripts/parity/run_local.sh` 驱动 |
| 复用模块 | 只借用 `authz`、`sprints`、`work_items`、`ai`、`audit_logs` 与既有端点 |
| 自治边界 | AI 只产出草稿与建议；采纳/应用/证据必须人类显式提交；不新增自动采纳、自动改状态、后台写库入口 |
| 迁移 | 只有 Python 侧产 Alembic 迁移，Go 消费同一迁移产物 |
| 语料 | 不改既有 9 组语料的判定、不改 `seed.py`、不改 `authz` 语义 |

**非目标（本轮明确不做）**

1. Intake 草稿部分采纳（`intake_draft.py` 采纳语义是完整快照，改动风险高）。
2. 字段级 PATCH 端点；"全选并采纳"以外的一键路径；服务端仍要求显式 `selected_fields`。
3. 按 key 的任务书导出端点，以及 `by-key` 的 Go 移植。
4. 任务书包含规约（specs）章节；Go 的 `specs` 移植。
5. 跨迭代搬移（真正的"改期"）；用事项 `start_date/due_date` 冒充迭代排期。
6. 审计读端点；`git_work_item_links` 回填；证据与自动 Git 关联的合并。
7. 反馈的他人读取、自动排序系统、ROI/节时统计、企业额度池。
8. `/ai/decision-metrics` 扩展（`by_usefulness`）；Go 的 metrics 移植。
9. 通用编排/工作流引擎；worker/scheduler 新作业类型；AI 自治解冻。
10. 修改 S11 的预算口径与既有模块清单（本轮工作量另计，见 §7）。

---

## 2. 事实依据

### 2.1 直接决定设计的事实

| # | 事实 | 证据 |
|---|---|---|
| 1 | 草稿响应原样回吐 `payload`，其中 `original_values` 是事项完整快照（含 `revision`） | `AIDraftResponse.payload`（`backend/app/ai/drafts/schemas.py`）；`create_refinement_draft` 写入 `"original_values": source`，`source = _snapshot(item)`（`backend/app/work_items/ai_requirement_drafts.py`） |
| 2 | 前端已持有该 payload，并已读取 `payload.original_values.revision` | `frontend/src/features/work-item-detail/RequirementAIPanel.tsx:335` |
| 3 | 现存草稿相关端点只有三个：创建生成、整份审阅（PUT）、决策（POST） | `backend/app/work_items/router.py:475`（创建）、`:510`（PUT 审阅）、`:525`（POST 决策） |
| 4 | 决策协议已含 CAS、回执、台账、同 `operation_id` 重放与"同 id 不同内容 409" | `backend/app/ai/drafts/adoption.py` 的 `_content_hash()`、`_replay_receipt()`、`_resolve_claim_conflict()`、`decide_draft()` |
| 5 | `request_hash` 已包含排序后的 `selected_fields` | 同上 `_content_hash()` |
| 6 | 审计 `ai_draft.decision` 的 `extra` 只有 `kind` 与 `decision` | `adoption.py` 的 `_record_adoption()` |
| 7 | 回执表无 `selected_fields`/`applied_changes` 列，但有 `feedback` 文本列 | `backend/app/models/ai_draft_adoption.py`（`feedback: Mapped[str | None]`） |
| 8 | 回执 `feedback` 写的是决策 note 的副本；note 同时写进 `ai_drafts.decision_note` 与 `ai_decision_events.note` | `decide_draft()` 的 CAS `.values(decision_note=request.note)` + `AIDraftAdoption(feedback=request.note)` + `record_decision(note=request.note)` |
| 9 | `ai_schedule_suggestions.feedback` 从未被写入；apply 只写 `accepted=True` | `backend/app/models/ai_schedule.py`；`backend/app/sprints/assignments.py:181-300`（`suggestion.accepted = True`） |
| 10 | 排期建议存储形状是 `{"plan": <verified>, "candidate_versions", "current_sprint_items", "generation"}` | `backend/app/ai/schedule_drafts.py` `save_schedule_suggestion()`，键名 `"plan"` 在 :571 |
| 11 | 前端读的是 `suggestion.suggestion.assignments \|\| suggestion.suggestion.items`，与事实 10 的 `plan` 嵌套不一致 | `frontend/src/pages/Sprints.tsx:389` |
| 12 | 排期建议读取端点已存在（返回 `id/project_id/sprint_id/suggestion/created_at`） | `backend/app/sprints/router.py:344-370` |
| 13 | 排期应用端点接收未校验的 `dict`，路径 `sprint_id` 覆盖 body | `backend/app/sprints/router.py:376-395` |
| 14 | 应用路径把回执写成 `DraftAdoption(draft_id=suggestion.id)`，而该表 `draft_id` 外键指向 `test_case_drafts.id` | `backend/app/sprints/assignments.py:270-281`；`backend/app/models/draft_adoption.py` |
| 15 | 同一缺陷在 AI 草稿路径已被"新表 + 新迁移"修正，迁移注释写明 SQLite 未强制该外键 | `backend/alembic/versions/ad6d0209c56b_ai_draft_decision_receipts.py` |
| 16 | 项目成员（执行者候选）两端都已有端点 | `GET /teams/projects/{id}/members`（`backend-go/internal/api/server.go:23-31` 已登记；前端 `teamsApi.listMembers`，`frontend/src/api/client.ts:390`） |
| 17 | AI 功能开关按项目 `ai_settings.enabled_features` 判定，未配置默认启用 | `is_feature_enabled()`（`backend/app/ai/features.py`） |
| 18 | 预算在 provider 调用边界预留/释放，错误码 `ai_budget_exceeded`、`ai_budget_requires_known_pricing` | `backend/app/ai/providers/base.py:213-215,242-244`；`backend/app/ai/budget.py` |
| 19 | 确定性 stub 只在非生产生效，生产安全校验拒绝 | `backend/app/core/config.py:150`（`stub_responses`）、`:302`（生产校验）；`backend/app/ai/service.py:41-43` |
| 20 | 事项 key 与别名、`acceptance_items`、`clarification_questions`、`execution_constraints` 均已存在 | `backend/app/work_items/keys.py`、`backend/app/models/work_item.py` |
| 21 | 人工规约确认只收 `passed`、human-only、CAS on `rule_set_hash`+`revision` | `backend/app/work_items/spec_commands.py`（human 校验）与 `backend/app/work_items/router.py`（`/work-items/{id}/specs` 与确认端点） |
| 22 | 迁移 head 唯一 | `.venv/bin/python -m alembic heads` → `20261001_0035 (head)` |
| 23 | AI provider 配置字段：`ai.default_provider`、各 provider 的 `api_key`/`model`/`api_base`、`draft_timeout_seconds` | `backend/app/core/config.py:143-160`（`AIConfig`）、`:60-90`（provider 配置块）；env 用 `RDTOOLS_AI__*` 双下划线嵌套，与 `RDTOOLS_AUTH__JWT_SECRET` 同一机制 |
| 24 | 预算预留行的字段与上限来源：项目 `ai_settings.monthly_token_budget`/`monthly_budget_usd`；预留行 `project_id/feature_id/period_start/reserved_tokens/reserved_cost_usd/status="reserved"/expires_at`（10 分钟） | `backend/app/ai/budget.py`（`_reservation_row()`、`reserve_ai_budget()`、`settle_ai_budget()`） |

### 2.2 对 v1 稿的纠正（每一条都有可复核依据）

1. **v1 说"必须新增 `GET .../review` 读端点"→ 取消**。依据事实 1、2：`original_values` 与 `suggestions` 都在 `payload` 里，前端本地对比即可，后端不再多一个只读端点，也不再需要"非 refinement 类型返回 404 还是 422"的决策。
2. **v1 说"回执加 `selected_fields`/`applied_changes` 两列"→ 取消**。依据事实 3、5、6：`request_hash` 已含 `selected_fields`；审计 extra 补两个字段即可满足"记下采纳了哪些字段"，且符合"审计不写正文"的脱敏原则。
3. **v1 说"F4 新建 `ai_adoption_feedback` 表"→ 取消；v2 曾改为"复用 `feedback` 列"→ 也取消**。最终口径：**保留 `feedback` 旧语义不动**，新增 `quality_feedback` JSON 列（`ai_draft_adoptions` 加列，`ai_schedule_adoptions` 建表时带列），两表同合同。理由：复用 `feedback` 会把"决策 note 副本"和"质量反馈"混在一列，语义随写入顺序变化；加列只改一处 schema，成本低于混用带来的判定歧义。
4. **v1 说"给 `run_parity.py` 加 `compare:"text"`"→ 取消**。依据：`backend/scripts/parity/run_parity.py:63-106` 的 `_request()` 已把 `content-type` 按 `;` 切分后比较，`_parse()` 在 JSON 解析失败时返回原始字符串，`_diff()` 对字符串做等值比较。纯文本响应因此**已经**逐字节比较，harness 无需改动。
5. **v1 的 PostgreSQL 验证命令写错变量名**：Python 侧是 `RDTOOLS_TEST_POSTGRES_URL`（`backend/tests/postgres/conftest.py:31`），`RDTOOLS_TEST_DATABASE_URL` 是 Go store 测试用的（`backend-go/internal/store/*_test.go`）。
6. **v1 说"在 `run_local.sh` 起的同一个 PG 上跑 PG 专项测试"→ 不可行**。依据：`run_local.sh` 的 `cleanup()` 挂 `trap ... EXIT`，退出时杀两侧服务并 `docker rm -f` 容器；且 `backend/tests/postgres/conftest.py` 要求库名含 `test`，而 `run_local.sh` 的库是 `rdtools_parity`。PG 专项测试必须使用独立的隔离容器（命令见 tasks.md §0.4）。
7. **v1 说"Go 侧要连带移植 `by-key` 与 `specs`"→ 取消**。依据非目标 3、4：F2 只按 id 导出，F3 结论不读规约。
8. **v1 说前端放 `api/aiWorkflow.ts` 等功能级模块"→ 取消**。依据 `decisions.md` 第 9 条：新调用由整合 owner 串行加到 `client.ts`，不新增只用一次的抽象。
9. **v1 的 F3 "满足"判定依赖 `manual_specs_total/verified`"→ 改写**。依据非目标 4 与 `decisions.md` 第 5 条：结论只看人工结论与当前 revision 的测试结果，PR/commit 只做提示；无证据时为"未知"，不补造通过。

---

## 3. 端点总表（最小集合）

| # | 端点 | 方法 | Python | Go | 需模型 | 权限 | 关键错误 |
|---|---|---|---|---|---|---|---|
| 1 | `/work-items/{id}/ai/refinement-drafts` | POST | 已有 | **新增（真实调用；stub 仅非生产）** | 是 | `work_items.create` + 功能开关 | 422 无项目；403 `ai_feature_disabled`；Go 缺配置 → 503 `ai_not_configured`；预算 → 429 `ai_budget_exceeded` / 429 `ai_budget_requires_known_pricing`（两个预算码同为 429，Python 与 Go 一致）；上游失败 → 502 `ai_invalid_draft_response` |
| 2 | `/work-items/ai-drafts/{draftId}/refinement` | PUT | 已有 | **新增** | 否 | `work_items.edit` | 409 版本冲突；422 字段非法 |
| 3 | `/work-items/ai-drafts/{draftId}/refinement/decision` | POST | 已有（补审计字段） | **新增** | 否 | `work_items.edit` | 409 已决策/漂移/冲突；422 选择非法 |
| 4 | `/work-items/ai-drafts/{draftId}/adoption-feedback` | POST | **新增** | **新增** | 否 | `work_items.edit` + 采纳人或管理员 | 409 未决策；403 非采纳人 |
| 5 | `/work-items/ai-drafts/{draftId}/adoption-feedback` | GET | **新增** | **新增** | 否 | 同上（只返回本人） | 409 未决策 |
| 6 | `/ai/suggest-schedule` | POST | 已有 | **新增（真实调用；stub 仅非生产）** | 是 | `project.plan` 功能开关 | 403 开关关闭；Go 缺配置 → 503 `ai_not_configured`；预算同 #1 |
| 7 | `/sprints/{sprintId}/schedule-suggestions/{sid}` | GET | 已有 | **新增** | 否 | `sprints.view` | 404 不存在/不属于该迭代 |
| 8 | `/sprints/{sprintId}/schedule-suggestions/{sid}/apply` | POST | 已有（补 schema/幂等/改派） | **新增** | 否 | `sprints.edit` | 见 §4.5 错误表 |
| 9 | `/sprints/{sprintId}/schedule-suggestions/{sid}/feedback` | POST / GET | **新增** | **新增** | 否 | `sprints.edit` + 应用人或管理员 | 409 未应用；403 非应用人 |
| 10 | `/work-items/{id}/task-book` | GET | **新增** | **新增** | 否 | `work_items.view` | 404 不可见；409 `?revision` 不一致 |
| 11 | `/work-items/{id}/acceptance-evidence` | GET | **新增** | **新增** | 否 | `work_items.view` | 404 不可见 |
| 12 | `/work-items/{id}/acceptance-evidence` | POST | **新增** | **新增** | 否 | `work_items.edit` + human | **首次 201，同载荷幂等命中 200**；403 自动化身份；409 revision 漂移；422 字段/上限 |
| 13 | `/work-items/{id}/acceptance-evidence/{evidenceId}` | DELETE | **新增** | **新增** | 否 | `work_items.edit` + 作者或项目管理员 | 403 无权限；404 不存在 |

**通用**：不可见资源一律 404（沿用 `ensure_work_item_access` 语义）；权限文案沿用 `ensure_project_permission` 的两条 403 文案；本表不含 `/ai/decision-metrics` 扩展（非目标 8）。

---

## 4. 逐项设计

### 4.1 F1 草稿逐字段对照、选择、编辑与采纳

#### 产品行为

1. 打开草稿后，每个可采纳字段显示：**当前值（只读，取 `payload.original_values[field]`）**、**建议值（可编辑，取 `payload.suggestions[field].value`）**、**是否变化**、来源/确定度/理由。
2. 逐字段勾选；默认只勾选 `certainty=fact` 且"有变化"的字段（现状 `RequirementAIPanel.tsx:340` 按 fact 勾选，保留）。
3. 就地编辑仍走整份 PUT 审阅（`:178-204` → `PUT .../refinement`）；内容变动时服务端已把 provenance 标 `human_edited`。
4. 部分采纳：`selected_fields` 至少 1 个；未勾选字段不写库。
5. 源漂移时禁用采纳：`draft.source_revision != item.revision` 即视为过期（页面已有 item，无需额外请求）。

#### 变化判定口径（冻结，前端实现，两侧判定一致）

- `null` 与 `""` **视为不同**。
- 字符串：去首尾空白、`\r\n` → `\n` 后再比较。
- 数组：逐项按上一条归一后按顺序比较。
- `clarification_questions` 等对象数组：按 `JSON.stringify` 的规范序（键排序、无空格）比较。
- 归一后相等 → `changed=false`，默认不勾选。

#### 后端改动（唯一一处）

`_record_adoption()` 的审计 `extra` 增两个字段：`selected_fields`（排序后）与 `adopted_fields_count`。**不写新旧值正文**（正文可能含客户内容）。回执表、`request_hash`、台账均不变。

#### 错误与边界

| 场景 | 行为（沿用现有实现） |
|---|---|
| 草稿非 `pending` | 409 草稿已被处理，不能重复决策 |
| `selected_fields` 空/重复/未知/含 question 类字段 | 422（现有三条文案） |
| 事项 revision/内容漂移 | 409 事项已更新，当前草稿已失效 |
| 两人同时采纳 | 409 草稿已被其他人更新，请刷新后重试 |
| 同 `operation_id` 重放 | 200 `replayed=true`；不同内容同 id → 409 |
| 勾选字段全部无实际变化 | 200，`revision` 不变（不 bump）；仅 `selected_fields` 为**空/重复/未知字段**时才 422 |

---

### 4.2 F2 事项 Markdown 任务书导出

#### 端点（只有一个）

`GET /api/v1/work-items/{work_item_id}/task-book`，可选 `?revision=N`。

- 响应：`200`，`Content-Type: text/markdown; charset=utf-8`，UTF-8 正文，`\n` 行尾，文件末尾**恰好一个**换行，行尾无空格。
- `?revision` 与当前 `work_items.revision` 不一致 → `409` "导出要求的版本与当前不一致，请刷新后重试"。
- 不可见 → 404。只读；**不写审计**；不消耗 AI 用量。

#### 内容来源映射（逐字段写死，缺失一律写"未知"）

| 模板位置 | 来源 |
|---|---|
| key | `{project.key}-{number}`；无项目 → 未知 |
| revision | `work_items.revision` |
| type / status / priority | 同名枚举原值 |
| owner | `users.full_name or username`；空 → 未知 |
| sprint | 该事项所在 planning/active 迭代的名称与起止日；无 → 未知 |
| parent | 父项 key + 标题；父项不可见 → 只 key；无父项 → 未知 |
| labels | 关联标签名，去重后按名称升序 |
| 目标 | `work_items.description` |
| 来源范围与约束 | `work_items.execution_constraints` |
| 验收标准 | `work_items.acceptance_criteria` |
| 验收项 | `work_items.acceptance_items`，按 `id` 升序 |
| 未决问题 | `work_items.clarification_questions`，按原文顺序；每项取 `question`（无则取字符串本身） |
| 依赖 | `work_item_links`：先 `blocks` 后 `blocked_by`，各自按目标 key 升序；同项目且可见 → `{KEY} {title}`，否则只 `{KEY}` |

#### 模板（冻结形态，两侧照抄）

```
# {KEY} {title}

- key: {KEY}
- revision: {N}
- type: {type}
- status: {status}
- priority: {priority}
- owner: {owner}
- sprint: {sprint}
- parent: {parent}
- labels: {a, b}

## 目标

{description}

## 来源范围与约束

{execution_constraints}

## 验收标准

{acceptance_criteria}

### 验收项

- [{id}] {text}

## 未决问题

- {question}

## 依赖

- blocks: {KEY} {title}
- blocked_by: {KEY} {title}
```

规则：数字用最短十进制表示（`6` 不是 `6.0`）；空值写"未知"；某节无内容时保留标题并写"未知"；不做 Markdown 转义（正文原样嵌入）。

#### 可复现性

同一 `(id, revision)` 两次导出正文逐字节相同：不含时间戳、不含当前用户、不含随机顺序、不含 AI 未采纳建议、不含其它成员的邮箱。

#### 权限与边界

只读，`work_items.view`。超长正文不截断。并发修改不锁库（单事务内多次查询）。

**跨项目依赖**：当前模型下不可达——依赖边只允许同一项目内（`backend/app/work_items/dependencies.py:38-42`）。因此「跨项目依赖只输出 key」这一分支只能靠直接 SQL 造数验证，**不作为验收锚点**。

---

### 4.3 F3 轻量手工验收证据清单

#### 产品行为

事项详情页"验收证据"面板：四类证据（PR / 提交 SHA / 测试结果 / 人工结论），人填写、追加式；显示"已提供/缺失"、旧版本标记与当前结论三态。

#### 新表 `work_item_acceptance_evidence`

| 列 | 类型 | 规则 |
|---|---|---|
| `id` | GUID PK | 服务端生成 |
| `project_id` | GUID FK projects(CASCADE) | 由事项推导，不接受客户端传 |
| `work_item_id` | GUID FK work_items(CASCADE) | 路径 |
| `kind` | String(30) | `pull_request` | `commit` | `test_result` | `human_conclusion` |
| `url` | String(2000) NULL | 仅 PR/测试结果；`http(s)` |
| `title` | String(500) NULL | 仅 PR |
| `sha` | String(40) NULL | 仅 commit，`^[0-9a-f]{7,40}$`（大写不自动归一，直接 422） |
| `test_name` | String(200) NULL | 仅测试结果 |
| `test_status` | String(20) NULL | `passed` | `failed` | `skipped` |
| `verdict` | String(10) NULL | 仅人工结论：`pass` | `fail` |
| `note` | Text NULL | 仅人工结论必填，≤2000 |
| `fingerprint` | String(64) | 规范化载荷 SHA-256，**载荷包含保存时的 `work_item_revision`**（同一内容在新 revision 再次确认是新行，不是幂等命中）；唯一 `(work_item_id, fingerprint)` |
| `work_item_revision` | Integer | 保存时的事项 revision |
| `created_by` | GUID FK users | |
| `created_at/updated_at` | DateTime | 服务器默认 |

字段校验（422）：

| kind | 必填 | 禁止 |
|---|---|---|
| `pull_request` | `url` | `sha/test_name/test_status/verdict/note` |
| `commit` | `sha` | `url/test_name/test_status/verdict/note` |
| `test_result` | `test_name`、`test_status` | `sha/verdict/note`（`url` 可选） |
| `human_conclusion` | `verdict`、`note` | `sha/url/test_name/test_status` |

通用规则：
- 每类每事项上限 50 条 → 422 "该类验收证据已达上限"。
- `fingerprint` 相同 → 200 返回既有行，不新增行（幂等）。
- **保存 CAS**：请求体带 `expected_revision`；与 `work_items.revision` 不一致 → 409 "事项已更新，请刷新后确认当前版本"。
- 删除：作者，或同时具备 `work_items.edit` 与项目管理员（`settings.administer`）的人；物理删除 + 审计 `work_item.acceptance_evidence.remove`（只记 `kind`、`evidence_id`、`fingerprint`）。
- 写入：`work_items.edit` + `user_kind == human`，否则 403 "自动化身份不能提交人工验收证据"（与 `spec_commands.py` 同构）。

#### 读端点与结论判定（冻结）

`GET /api/v1/work-items/{id}/acceptance-evidence`：

```json
{
  "work_item_revision": 7,
  "items": [
    { "id": "…", "kind": "commit", "url": null, "title": null, "sha": "abc1234",
      "test_name": null, "test_status": null, "verdict": null, "note": null,
      "work_item_revision": 7, "stale": false, "created_by": "…", "created_at": "…" }
  ],
  "summary": {
    "conclusion": "unknown",
    "self_reported": true,
    "current_count": 2,
    "stale_count": 1,
    "kinds_present": ["commit", "human_conclusion"],
    "missing_kinds": ["pull_request", "test_result"],
    "conflicts": []
  }
}
```

判定规则（必须两侧一致）：

1. `stale = evidence.work_item_revision != work_items.revision`；**旧 revision 证据不参与 `conclusion`**，但仍在 `items` 中显示并计入 `stale_count`。
2. `conclusion` 只由当前 revision 的证据决定：
   - 存在 `test_status=failed` 或 `human_conclusion.verdict=fail` → `not_satisfied`；
   - 否则，存在 `human_conclusion.verdict=pass` → `satisfied`；
   - 其余（无证据、只有 PR/commit、只有 passed 测试、只有 skipped 测试）→ `unknown`。
3. `pull_request` 与 `commit` **永不**参与结论（不从 URL 或 SHA 宣称通过），只出现在 `kinds_present`。
4. `test_result` 与 `human_conclusion` 均标 `self_reported=true`（用户填报，系统未验证）。
5. 同时有 pass 与 fail 的当前 revision 证据 → `conflicts` 记一条稳定文案（例如 `"current_revision_has_conflicting_conclusions"`），结论取 `not_satisfied`。
6. 不读规约（specs）：未提供证据时结论恒为 `unknown`，不补造通过。

#### 与自动 Git 关联的边界

`git_work_item_links` 由 webhook 写入，人工不可填（`backend/app/git_integration/service.py`）；本表独立，不回填、不同步、不合并。面板可只读提示"系统已识别到 N 个提交"，不作为证据行。

---

### 4.4 F4 采纳后质量反馈

#### 产品行为

采纳/应用之后出现一次轻量反馈："有用 / 没用" + 可选一句原因（≤200 字）。反馈只用于本项目人工复盘；不上报、不进评测集、不写日志正文；不改变任何业务状态；不因"没用"自动回滚。

#### 存储（新列 `quality_feedback`，两表同合同）

- 列类型：`quality_feedback JSON NULL`。
  - `ai_schedule_adoptions`：建表时带该列（Z2-T1 的同一迁移）。
  - `ai_draft_adoptions`：同一迁移 `ADD COLUMN`。
- **旧 `feedback` 列语义不变**：`ai_draft_adoptions.feedback` 继续只存决策 note 副本；`ai_schedule_suggestions.feedback` 仍不写。
- 值形状（冻结，两表完全一致）：

```json
{"reason":"≤200 字或 null","updated_at":"<ISO8601 UTC>","usefulness":"useful|not_useful"}
```

- 序列化必须两侧一致：`json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":"))`（Go 用等价实现：键序固定、无空格、不转义非 ASCII）。
- `updated_at` 由服务端写，格式 `YYYY-MM-DDTHH:MM:SS.ffffff+00:00`；读取时不解包、不重写。
- 不新建表、不新建指标聚合、不扩展 `/ai/decision-metrics`。

#### 端点

| 端点 | 行为 |
|---|---|
| `POST /work-items/ai-drafts/{draftId}/adoption-feedback` | body `{"usefulness":"useful"\|"not_useful","reason":null\|"≤200"}`；200 返回 `{"usefulness","reason","updated_at"}` |
| `GET /work-items/ai-drafts/{draftId}/adoption-feedback` | 返回该回执上已存的反馈（仅回执 `decided_by` 或项目管理员可读）；无则 `{"usefulness":null,"reason":null,"updated_at":null}` |
| `POST /sprints/{sprintId}/schedule-suggestions/{sid}/feedback` | 同 body、同响应 |
| `GET /sprints/{sprintId}/schedule-suggestions/{sid}/feedback` | 同响应 |

规则：
- 草稿必须已决策且**存在回执行**（`ai_draft_adoptions` 有该 `draft_id` 的记录），否则 409 "请先采纳或拒绝，再提交质量反馈"。
- 排期建议必须已应用且**存在回执行**（`ai_schedule_adoptions` 有该 `suggestion_id` 的记录），否则 409 同一文案。
- 反馈人必须是该回执行的 `decided_by`，或项目管理员（`settings.administer`）；且必须具备 `work_items.edit` / `sprints.edit`；否则 403 "只有采纳人可以提交质量反馈"。
- 幂等：同一主体只有一个 `quality_feedback` 值，重复提交覆盖（无 `operation_id`、无重放协议；覆盖天然幂等）。
- GET 的可见性：回执 `decided_by` 拿到已存值；其他可读者（含项目管理员）返回全 `null`（`backend/app/ai/adoption_feedback.py:74-84` 的 `_readable_feedback`）。非 `decided_by` 且非管理员 → 403。
- 审计：`ai_draft.adoption_feedback` / `ai_schedule_suggestion.adoption_feedback`，`extra={usefulness, reason_length, has_reason}`；**不记 reason 正文**。
- 反馈不进 `ai_decision_events`（台账是决策事实，反馈是质量信号）。

#### 敏感内容处理

长度硬上限 200（Pydantic `max_length`）；前端固定提示"请不要粘贴客户数据、凭据或个人信息"；服务端不做自动脱敏，但不回显他人内容；任务书与导出不含反馈；本轮不提供任何外发路径。

---

### 4.5 F5 排期逐条选择、修改执行者与原子应用

#### 请求 schema（写在 `backend/app/sprints/schemas.py`）

```json
{
  "operation_id": "1..100 字符，必填",
  "assignments": [
    { "item_id": "uuid", "assignee_id": "uuid|null", "replace_existing": false }
  ]
}
```

- `assignments` 1..100 条；`item_id` 必填；`replace_existing` 默认 `false`。
- 路径里的 `sprint_id` 覆盖 body，阻止跨迭代偷渡（现有行为保留）。

#### 响应

```json
{
  "replayed": false,
  "receipt_id": "uuid",
  "created": [{"id":"sprint_item_uuid","kind":"sprint_item","item_id":"…"}],
  "updated": [{"id":"sprint_item_uuid","kind":"sprint_item","item_id":"…","assignee_id":"…"}]
}
```

#### 新回执表 `ai_schedule_adoptions`

| 列 | 说明 |
|---|---|
| `id` GUID PK | |
| `suggestion_id` GUID FK `ai_schedule_suggestions`(CASCADE) | 修正事实 14 的错误外键 |
| `operation_id` String(100) | 唯一 `(suggestion_id, operation_id)` |
| `request_hash` String(64) | 规范化请求 SHA-256（`assignments` 按 `item_id` 排序后参与） |
| `decided_by` GUID FK users | |
| `created_ids` JSON / `updated_ids` JSON | |
| `created_at/updated_at` | |

#### 应用语义（相对现状的增量）

| 语义 | 现状 | 本轮 |
|---|---|---|
| 原子性 | 已实现（全量预检后写） | 保留；`replace_existing` 分支同样在预检阶段完成 |
| 幂等 | 无（重复提交撞唯一约束） | `operation_id` 必填；同 id 同 hash → 200 `replayed=true`；同 id 不同内容 → 409 |
| 改负责人 | 已存在条目 → 422 | `replace_existing=true` 时更新该行 `assignee_id`（不改 `reviewer_id`），写审计 `sprint_item.assignee_change` |
| 跨迭代搬移 | 需先 DELETE 再 POST | 本轮不做（非目标 5） |
| 回执 | 写错表 | 写 `ai_schedule_adoptions` |
| 台账 | 已写 | 保留；`note` 改为 `applied {created} created, {updated} updated` |
| 空选择文案 | "建议中没有任何可应用的分配" | 改为"请至少选择一条建议进行应用" |

#### 缺陷修复步骤（必须先红后绿）

1. 先写 `backend/tests/postgres/test_schedule_adoption_pg.py`（隔离 PG 上调用 apply）。
2. 跑该测试，期望**失败**，错误为 `ai_schedule_adoptions` 不存在或外键违规（记录原始输出作为根因证据）。
3. 再改代码：新表 + 回执改写入点。
4. 重跑同一条命令，期望通过。

#### 错误表（两侧一致）

| 场景 | 状态 | 文案 |
|---|---|---|
| 建议不存在/不可见 | 404 | 建议不存在 |
| 无 `sprints.edit` | 403 | 沿用 `ensure_project_permission` 文案 |
| `assignments` 空 | 422 | 请至少选择一条建议进行应用 |
| `item_id` 缺失 | 422 | 建议中的每个分配都必须关联既有工作事项 |
| 事项 revision ≠ 建议生成版本 | 409 | 事项已被其他人更新，建议基于旧版本，请重新生成或复核 |
| 已在本文迭代且 `replace_existing=false` | 422 | 该事项已在迭代中 |
| 已在其它 planning/active 迭代 | 409 | 该事项已在进行中的迭代中 |
| 执行者不存在/停用 | 422 | 执行者不存在或已停用 |
| Agent 非项目成员 | 422 | Agent 指派对象必须是项目成员 |
| 人类非项目成员 | 422 | 执行者必须是该项目成员 |
| 迭代不属于该项目 | 422 | 迭代不存在或不属于该项目 |
| 同 `operation_id` 不同内容 | 409 | 操作 ID 已被其他请求使用，且请求内容不一致 |
| 同 `operation_id` 同内容 | 200 | `replayed:true` + 首次结果 |
| `sprint_id` 与建议不一致 | 404 | 建议不属于该迭代 |

#### 前端读取路径修正（属于本功能范围）

事实 10 与事实 11 不一致：建议存储为 `{"plan": {...}}`，前端读 `suggestion.assignments`。F5 前端必须按 `suggestion.plan.assignments`（回退 `suggestion.assignments ?? suggestion.items`）读取；不改后端存储形状。

执行者下拉的候选来源：`teamsApi.listMembers(projectId)`（事实 16），不新增端点。

---

## 5. 横切设计

### 5.1 迁移（一个文件、一个 owner）

文件：`backend/alembic/versions/20261117_0040_ai_workflow_evidence_and_schedule_receipt.py`，`revision = "20261117_0040"`，`down_revision = "20261001_0035"`。

内容三项：① 新表 `ai_schedule_adoptions`（含 `quality_feedback` 列）；② 新表 `work_item_acceptance_evidence`；③ 对既有 `ai_draft_adoptions` 加 `quality_feedback JSON NULL`。加对应唯一约束与外键。除③这一列外不改既有表；不新建质量反馈表。

`downgrade()`：**全部预检必须在任何 DDL 之前完成**。预检三项：① `ai_schedule_adoptions` 行数、② `work_item_acceptance_evidence` 行数、③ `ai_draft_adoptions.quality_feedback IS NOT NULL` 行数。任一项 > 0 即 raise，错误信息点名对象与行数并提示先导出。三项全为 0 后才执行 DDL：`DROP COLUMN ai_draft_adoptions.quality_feedback` → 先删索引再删两张新表。

### 5.2 Go 生成路径（真实调用为主，stub 仅非生产）

Go 侧提供"UI 可走通的最小 API 集合"。两个生成端点**必须有真实调用路径**；返回 `501` 视为本轮未完成。stub 只用于非生产的确定性检查。

| 能力 | Go 实现 | 需要模型 |
|---|---|---|
| `POST /work-items/{id}/ai/refinement-drafts` | 真实调用链（见下） | 是 |
| `POST /ai/suggest-schedule` | 真实调用链（同一 provider 客户端） | 是 |
| 上述两端点 + `RDTOOLS_AI_STUB_RESPONSES=1`（非生产） | 固定草稿/建议，不预留预算、不写用量 | 否 |
| 审阅、决策、反馈、任务书、证据、排期应用与读取 | 真实读/写库 | 否 |

**调用链（顺序固定；任一步失败即终止，且不写草稿/建议行）**

1. 鉴权与可见性：沿用既有 `internal/authz` 与事项可见性校验。
2. 功能开关：读 `projects.ai_settings.enabled_features`；`requirement.refine` / `project.plan` 为 `false` → 403 `{"code":"ai_feature_disabled","feature_id":…}`；缺省视为启用（事实 17）。
3. 模型配置：`RDTOOLS_AI__DEFAULT_PROVIDER`（默认 `openai`）、`RDTOOLS_AI__<PROVIDER>__API_KEY` / `__MODEL` / `__API_BASE`；缺 key 或 model → 503 `{"code":"ai_not_configured"}`，不写任何行（事实 23）。
4. 预算预留：事务内对项目行 `SELECT … FOR UPDATE`；读 `ai_settings.monthly_token_budget` / `monthly_budget_usd`；两者皆无 → 不预留；只有 USD 上限且成本未知 → 429 `{"code":"ai_budget_requires_known_pricing"}`；超限 → 429 `{"code":"ai_budget_exceeded","budget":…,"limit":…,"used":…}`（两个预算码同为 429，Python 与 Go 一致；状态码对齐 Python 现有实现，不修改实现基线）；通过则写 `ai_budget_reservations`（`status="reserved"`、`expires_at=now+10min`、`reserved_tokens`、`reserved_cost_usd`）。字段对齐事实 24。
5. 调用：`POST {api_base}/chat/completions`，非流式，超时 `RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS`（默认 60）。上游非 2xx 或超时 → 502 `{"code":"ai_invalid_draft_response"}`（与 Python 同 code），释放预留。
6. 解析校验：输出非合法 JSON 或字段不合 schema → 502 同 code；释放预留，不写草稿。
7. 落库：行形状与事实 1、10 一致（`original_values` 快照；排期建议保留 `"plan"` 嵌套与 `candidate_versions`）。
8. 结算：写 `ai_usage_records`（最小字段：`total_tokens`、`cost_usd` 可空、`status`），把预留置为已结算/已释放。

**环境变量边界（Go）**

| 变量 | 语义 | 约束 |
|---|---|---|
| `RDTOOLS_AI_STUB_RESPONSES=1` | 固定返回，仅非生产 | `RDTOOLS_APP__ENVIRONMENT=production` 时拒绝启动，错误信息含 `ai.stub_responses`（对齐 `config.py:302`） |
| 未设置 | 走真实调用链 | 缺配置 → 503 `ai_not_configured` |
| `RDTOOLS_AI__DEFAULT_PROVIDER` / `RDTOOLS_AI__<PROVIDER>__{API_KEY,MODEL,API_BASE}` / `RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS` | Go 的读法 | **与 Python 不同名**：Python 原生前缀是 `RDTOOLS_AI__PROVIDERS__<PROVIDER>__*`（`backend/app/core/model_env.py:25`）。两套变量名并存；同一部署若要两侧都真实调用需各设一份 |
| `RDTOOLS_AI__STUB_RESPONSES`（Python） | 既有开关，仅非生产 | 不改语义 |

**契约来源**：以 Python schema 为唯一事实来源（`backend/app/ai/drafts/schemas.py` 的 `AIDraftResponse`/`AIDraftDecisionRequest`/`RequirementRefinementUpdate`、`backend/app/ai/schemas.py` 的排期请求/响应、`backend/app/sprints/schemas.py` 的 `SprintItemResponse`）。需要机器可读契约时用 `backend/scripts/export_openapi.py` 导出 openapi.json 比对，不手写第二份契约。

**stub 固定返回（冻结，仅非生产）**

- 需求完善草稿：`kind="requirement_refinement"`、`payload_schema_version=1`、`status="pending"`、`revision=1`、`source_ref="work_item:{id}"`、`source_revision=item.revision`、`source_hash=sha256(规范快照)`、`generation_mode="stub"`、`generation_model="stub"`、`prompt_version="stub"`；`payload = {"suggestions": …, "clarification_questions": [], "original_values": <当前快照>}`；`suggestions` 固定两项：`title = {value: 当前标题, certainty:"fact", reason:"stub"}`、`description = {value:"（stub）待补充目标", certainty:"assumption", reason:"stub"}`。
- 排期建议：`{"plan": {"assignments": [{"item_id": <第一个候选事项>, "assignee_id": null, "reason":"stub"}], "warnings": [], "needs_correction": false, "planning_validation": {"capacity_story_points": null, "planned_story_points": 0, "unknown_story_points_count": 0}}, "candidate_versions": {<id>: <revision>}, "current_sprint_items": [], "generation": {"mode":"stub","model":"stub"}}`，形状与事实 10 一致。

**明确未完成依赖（Z1-T4 / Z1-T5 必须在任务报告里逐条声明，不得宣称与 Python 全等）**

1. prompt 模板体系（`prompts.yaml`、`prompt_versions`、`REQUIREMENT_REFINE_VERSION`）不移植：Go 用单条内置 prompt，`prompt_version` 写 `"go-min-1"`。
2. 修复回路（`requirement_generation` 的 repair/二次调用）不移植：解析失败直接 502。
3. 用量观测只实现最小集（`total_tokens`、`cost_usd` 可空、`status`）；分项 token、缓存、embedding 字段不实现。
4. 熔断与重试策略不移植。

**差分口径**：生成正文不进差分（模型输出不确定，stub 与真实调用都不能作为模型质量证据）。`run_local.sh` 新语料一律 `reset_sql` 预置草稿/建议行，再调用读/写端点。

### 5.3 审计、台账与权限

- 新增/扩展审计动作：`ai_draft.decision`（extra 增 `selected_fields`、`adopted_fields_count`）、`ai_draft.adoption_feedback`、`ai_schedule_suggestion.adoption_feedback`、`sprint_item.assignee_change`、`work_item.acceptance_evidence.add/remove`。
- 统一脱敏：审计只记标识、枚举与计数，不记 `reason/note/url/sha` 正文，不记新旧值正文。
- 台账保持"一次决策一条"；反馈不进台账；不加 `source_revision`（升级触发见 §6-A4）。
- 权限只用既有资源：`work_items.view/edit`、`sprints.view/edit`；不新增权限资源。

### 5.4 前端

| 面积 | 现状 | 本轮 |
|---|---|---|
| `RequirementAIPanel` | 勾选/编辑/采纳已存在，只显示 `original_values.revision` | 增"当前值/建议值/有变化"三列、漂移禁用、反馈入口 |
| `Sprints` 抽屉 | 卡片只读，一次提交全部 | 逐条勾选、改执行者、`operation_id`、按 `plan.assignments` 读取、失败提示"整份未生效" |
| 导出与证据 | 无 | 导出按钮（下载 + 复制）、证据面板 |
| API 组织 | `client.ts` 单文件 | 新增调用由整合 owner 串行加到 `client.ts`；不新增功能级 api 模块 |

---

## 6. 默认假设与升级触发（替代 v1 的 D1–D12 人类闸门）

实施 actor 直接按"默认取值"开工，不需要逐条等待确认。只有命中"升级触发"时才停下请示。

| # | 决策 | 默认取值 | 依据 | 若默认错会坏什么 | 升级触发 |
|---|---|---|---|---|---|
| A1 | 排期回执外键缺陷（G10）+ F4 反馈列 | **本轮修**：新表 `ai_schedule_adoptions`（含 `quality_feedback`），同一迁移给 `ai_draft_adoptions` 加 `quality_feedback JSON NULL`，Python 与 Go 同步 | `decisions.md` 第 2 条；事实 14、15 | 若在隔离 PG 上复现不出失败，多一张表与一条 Go 写路径（回退=删表并写回原表，一次迁移）；列加错则回退 `DROP COLUMN` | 只有当需要改既有表主键/外键，或需要把回执并入 `draft_adoptions`，或要求质量反馈与决策 note 共用一列时 |
| A2 | 切片归属与预算 | 本轮工作量**另计**；不改 `module-inventory.md`，不改 S11 的 6 人日与验收口径 | `decisions.md` 第 1 条；`module-inventory.md:133` | 若实际要求并入 S11，则 S11 人日与验收描述需重写 | 只有需要修改 S11 人日、验收口径或切片依赖时 |
| A3 | F1 三个口径 | ① 不新增读端点（无"类型不支持"分支）；② 不支持 Intake 部分采纳；③ 全无变化保持 422 | 事实 1、2、3；`decisions.md` 第 3 条 | 前端将自行计算 diff，若两侧判定口径不一致会出现"显示有变化但服务端拒绝"，故 §4.1 口径必须两端同一实现 | 只有要求支持 Intake 部分采纳，或要求服务端返回 diff 时 |
| A4 | 是否为 `ai_decision_events` 加 `source_revision` | **不加** | 事实 4、5、6：`draft.source_revision` + `original_values.revision` + 审计 `selected_fields` 已够追溯 | "按台账直接算 modified 率"做不到，只能用草稿与审计联表 | 只有指标需求明确要求从台账导出 modified 率时 |
| A5 | 证据删除权限 | 作者，或 `work_items.edit` + 项目管理员 | `decisions.md` 第 5 条；既有 `authz` | 过宽=他人可删证据；过窄=写错难撤回 | 若要求"任何人可删"或"仅作者可删" |
| A6 | 差分纯文本比较 | **不改 harness**（已支持） | `run_parity.py:63-106` | 若某中间件把 markdown 包装成 JSON，则逐字节比较失效，需改用带包装的断言 | 只有当纯文本用例实测出现解析/编码差异时 |
| A7 | 审计读端点 | **不加**，验收用 `db_readback` | `decisions.md` 第 7 条；`audit_logs` 未移植 | 前端无法展示历史采纳记录（本轮不需要） | 只有要求前端展示采纳/证据历史时 |
| A8 | 证据"满足"口径 | 三态判定：只由当前 revision 的人工结论与测试结果决定；PR/commit 只提示 | `decisions.md` 第 5 条；非目标 4 | 若要求"PR 合并才算满足"，需远端校验能力与新的外部依赖 | 只有要求接入远端 CI/PR 状态或引入规约核对时 |
| A9 | 反馈读取与排序 | 提供本人 GET 回显；不提供他人读取；不做自动排序 | `decisions.md` 第 6 条 | 无自动排序=建议顺序不变（可接受）；若要求排序需定权重 | 只有要求"按反馈自动重排建议"时 |
| A10 | 排期失败呈现 | 快速失败单条文案；空选择文案改为"请至少选择一条建议进行应用" | 现有事务语义 | 若要求一次返回全部失败条目，协议要改成聚合错误结构 | 只有要求"聚合返回全部失败"时 |
| A11 | 跨迭代搬移 | 本轮不做 | `decisions.md` 第 7 条；`sprint_items` 无日期字段 | 用户需先删除再加入（非原子）；产品上属已知限制 | 只有要求"改期"且接受新事务语义时 |
| A12 | 前端 API 组织 | 不新增功能级 api 模块；新调用由整合 owner 加到 `client.ts` | `decisions.md` 第 9 条；`client.ts` 现有风格（`Data`/`Id` 泛型） | `client.ts` 成为串行瓶颈；若等待超过 2 天则改模块化 | 只有当 `client.ts` 串行成为实际阻塞时 |

---

## 7. 工作量与预算口径

- 本轮为**独立功能包**，工作量另计，**不计入** S11 的 6 人日（`module-inventory.md:133`）。S11 的验收口径、预算标签与模块清单本轮不改。
- 与 S11 的重叠：F1（需求完善采纳）、F5（排期建议）属 S11 描述的"需求 AI"与"AI 排期"范围；F2/F3/F4 为新增能力。
- 人日粗估见 `tasks.md` §5，仅用于排期参考，不含验收与观察期。

---

## 8. 证据索引（复核用）

1. `backend/app/work_items/ai_requirement_drafts.py` — `_snapshot()`、`_hash_snapshot()`、`create_refinement_draft()`（写入 `original_values`）、`update_refinement_draft()`、`adopt_refinement_draft()`。
2. `backend/app/ai/drafts/adoption.py` — `_content_hash()`、`_replay_receipt()`、`_record_adoption()`、`decide_draft()`。
3. `backend/app/models/ai_draft_adoption.py`、`backend/app/models/ai_schedule.py` — 反馈列现状。
4. `backend/app/sprints/assignments.py` — `ensure_no_duplicate_sprint_item()`、`create_sprint_item_governed()`、`apply_schedule_suggestion()`。
5. `backend/app/sprints/router.py:344-370,376-395` — 建议读取与应用端点。
6. `backend/app/ai/schedule_drafts.py` — `normalize_schedule_suggestion()`、`save_schedule_suggestion()`（`"plan"` 键）、`get_schedule_suggestion()`。
7. `backend/app/ai/features.py` — `is_feature_enabled()` 默认启用。
8. `backend/app/ai/providers/base.py:213-215,242-244`、`backend/app/ai/budget.py` — 预算边界。
9. `backend/app/core/config.py:60-90,143-160` — AI provider 配置字段与 `draft_timeout_seconds`；`:150,302` — stub 与生产校验；`backend/app/ai/service.py:41-43` — stub provider 解析。
10. `backend/scripts/parity/run_parity.py:63-106` — 纯文本响应已可比。
11. `backend/tests/postgres/conftest.py:31,56-62` — `RDTOOLS_TEST_POSTGRES_URL` 与库名含 `test` 的守卫。
12. `backend/scripts/parity/run_local.sh` — `cleanup()` + `trap ... EXIT`；PG 容器与口令；九组语料顺序；Go store 测试入口。
13. `backend-go/internal/api/server.go:23-31` — 扁平路由表；`backend-go/internal/config/config.go:24-35` — Go 环境变量；`backend-go/internal/store/workitems_write.go:413` — `insertAudit()`。
14. `frontend/src/features/work-item-detail/RequirementAIPanel.tsx:178-204,335,340,347` — 现有采纳流程。
15. `frontend/src/pages/Sprints.tsx:389`、`frontend/src/api/client.ts:184-185,390` — 前端读取路径与既有 API。
16. `frontend/package.json` — `typecheck`/`lint`/`test`/`generate:api-types` 脚本真实存在。
17. `backend-go/README.md:82,86` — `ai-drafts`、`by-key`、`specs`、排期建议未移植。
18. `backend/alembic/versions/ad6d0209c56b_ai_draft_decision_receipts.py` — 外键修正先例。
