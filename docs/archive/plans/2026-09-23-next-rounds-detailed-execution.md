# 研发交付闭环深度迭代实施计划（第 6 轮至第 20 轮）

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../plans/2026-09-28-jira-replacement/README.md)。

日期：2026-09-23  
基线 Commit：`dd62cda`（已完成前 5 轮：R21 凭据隔离、D14 SDLC草稿持久化、D15 SDLC精确采纳、D16 SDLC前端闭环、T03 计划与事项字段归属分离）  
执行原则：严格遵守 **找寻优化点 ➡️ 详细设计 ➡️ 编码实现 ➡️ 自动化验证 ➡️ 单次原子化提交 ➡️ 下一轮** 的工程流程。每一次提交必须是独立完整、代码与测试同行、无中间坏状态的原子提交。

---

## 目录与概览

| 轮次 | 任务 ID | 类型 | 建议提交标题 | 范围 |
|:---|:---|:---|:---|:---|
| 第 6 轮 | D13 | FE | `feat(sprints): review and adopt AI schedule suggestions` | 前端迭代排期审阅与原子采纳 |
| 第 7 轮 | D17 | BE | `feat(testing): persist reviewable summaries and defect analyses` | 测试总结与缺陷分析草稿化 |
| 第 8 轮 | D18 | BE | `refactor(ai): route generated domain content through drafts` | 收敛旧 AI 直接生成旁路到草稿流 |
| 第 9 轮 | T04 | BE+M | `feat(planning): model human and agent capacity separately` | 人机容量与约束分离模型与 API |
| 第 10 轮 | T05 | FE | `feat(planning-ui): manage mixed-team assignments and capacity` | 计划页人机容量水位与独立评审人配置 |
| 第 11 轮 | R20 | FE | `feat(agent-ui): run and recover work from work items` | 事项详情页发起 Agent 运行与实时事件流续读 |
| 第 12 轮 | R22 | BE | `feat(executor): isolate coding attempts in containers` | 容器化编码执行器 Adapter 实现 |
| 第 13 轮 | R23 | BE | `feat(executor): bound resources network access and cancellation` | 容器资源网络限额与精确定位取消 |
| 第 14 轮 | P12 | BE | `fix(webhooks): verify and deduplicate delivery events` | Git/CI Webhook 验签、持久化与幂等防重 |
| 第 15 轮 | P13 | BE | `feat(ci): bind verified checks to exact delivery revisions` | CI 结果与代码快照 SHA 精确绑定防漂移 |
| 第 16 轮 | T10 | BE+M | `feat(ai-usage): persist attributable usage and cost records` | AI 调用用量台账与多模型价格核算模型 |
| 第 17 轮 | T15 | BE | `feat(execution): enforce task budgets across attempts` | 跨重试 Attempt 的执行预算上限强校验 |
| 第 18 轮 | D20 | BE | `feat(defects): review evidence-linked root cause drafts` | 缺陷根因有据分析草稿与采纳流 |
| 第 19 轮 | T06 | BE | `feat(metrics): measure evidence-backed delivery waiting stages` | 基于事实阶段的研发等待与流转时长计算 |
| 第 20 轮 | T23 | BE | `test(evals): define versioned delivery evaluation cases` | 真实交付场景版本化基准评测集 |

---

## 详细任务设计与落地计划

### 第 6 轮（D13）：在计划页面审阅和采纳 AI 排期建议

* **建议提交**：`feat(sprints): review and adopt AI schedule suggestions`
* **依赖关系**：依赖后端已交付的 D11（建议持久化）、D12（`POST /sprints/{id}/schedule-suggestions/{sid}/apply` 原子应用接口）。
* **优化点背景**：
  * 后端具备原子性排期建议采纳，但前端 `frontend/src/pages/Sprints.tsx` 仍旧只能进行手工单个条目增改，无法审阅 AI 建议的排期、预估版本与潜在风险。
* **详细设计**：
  1. **状态管理**：在 `Sprints.tsx` 中增加 `activeSuggestion`、`suggestedAssignments`、`isAdopting` 状态。
  2. **组件与交互**：
     * 新增“AI 排期建议”抽屉/面板：提供“生成排期建议”与“加载历史未采纳建议”按钮。
     * 建议列表渲染：展示事项标题、候选版本（`candidate_versions`）、推荐执行者（带 Human/Agent 标签）及风险/说明。
     * 行内调配：允许人类负责人对 AI 推荐的执行者进行二次调整。
  3. **契约通信**：
     * 调用 `POST /sprints/{id}/schedule-suggestions/{sid}/apply`，请求体包含 `{ operation_id, assignments }`。
     * 异常处理：若捕获 `409 Conflict`（说明事项已在别处被更新），展示明确的“版本冲突，事项已被他人修改”警告，并提供“重新获取建议”动作；采纳未成功前绝对不污染本地已排期列表。
* **修改范围**：
  * `frontend/src/pages/Sprints.tsx`
  * `frontend/src/api/client.ts`（增加 `sprintsApi.applyScheduleSuggestion`、`sprintsApi.getScheduleSuggestion`）
  * `frontend/src/__tests__/pages/Sprints.test.tsx`（新增全面测试）
* **验收条件**：
  * 建议卡片清晰区分 Human/Agent 角色标签。
  * 采纳成功后，迭代事项列表刷新并同步显示；采纳失败时，页面不伪造任何成功状态。
  * 409 冲突正确阻断并提示刷新。
* **验证命令**：
  * `cd frontend && npx vitest run src/__tests__/pages/Sprints.test.tsx`
  * `cd frontend && npm run typecheck`

---

### 第 7 轮（D17）：将测试总结与缺陷分析保存为可审阅草稿

* **建议提交**：`feat(testing): persist reviewable summaries and defect analyses`
* **依赖关系**：依赖通用草稿机制 D08/D09。
* **优化点背景**：
  * 当前自动化测试跑完后的 AI 总结或失败用例分析，直接以瞬态文本返回或直接写死，缺乏人工审查和可追溯采纳过程。
* **详细设计**：
  1. **领域模型扩展**：
     * `app/models/ai_draft.py` 中 `AIDraftKind` 增加 `test_summary` 和 `defect_analysis`。
  2. **业务逻辑与用例**：
     * 在 `app/testing/service.py` 中，运行分析产出规范化为草稿 Payload（包括关联测试运行 ID、总览、失败用例列表、建议缺陷事项模板）。
     * 实现草稿保存 `create_testing_draft`：保存至 `ai_drafts`，状态为 `pending`，版本为 1。
     * 实现草稿采纳 `adopt_testing_draft`：使用 `decide_draft` 基础能力，在用户同意后原子化创建 `WorkItem(type=bug)`，并在测试运行与新缺陷之间建立双向引用，同时写审计日志与决策台账。
  3. **API 端点**：
     * `POST /testing/runs/{run_id}/summary-drafts`（生成并持久化测试总结草稿）
     * `POST /testing/drafts/{draft_id}/adopt`（采纳测试草稿并创建缺陷事项）
* **修改范围**：
  * `backend/app/models/ai_draft.py`
  * `backend/app/testing/{schemas,service,router}.py`
  * `backend/tests/test_testing_drafts.py`（新增测试套件）
* **验收条件**：
  * 测试总结不直接污染正式工作项；采纳时通过通用 CAS 机制保障只被采纳一次。
  * 采纳后创建的缺陷事项带有准确的测试用例与测试运行来源回溯。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_testing_drafts.py`
  * `cd backend && uv run ruff check app`

---

### 第 8 轮（D18）：收敛旧 AI 业务入口，统一经由 AI Draft 治理流

* **建议提交**：`refactor(ai): route generated domain content through drafts`
* **依赖关系**：依赖 D03（测试草稿）、D09（Intake草稿）、D12（排期草稿）、D15（SDLC草稿）、D17（测试分析草稿）。
* **优化点背景**：
  * 旧有代码中存在部分绕过人工审阅直接生成正式业务实体（Direct Creation）的历史接口，违反 ADR 架构约束。
* **详细设计**：
  1. **废弃旧直接写入路径**：
     * 审计 `app/ai/router.py`，将直接创建 WorkItem、Requirement 的端点标记为 `@deprecated` 或直接移除旁路逻辑。
     * 所有 AI 增强生成接口的返回值全部收敛为带有 `draft_id`、`revision` 的草稿对象，调用方必须通过采纳接口（Adopt）进行正式入库。
  2. **客户端与文档同步**：
     * 更新前端 API 客户端调用点，去除任何旧直接创建的引用。
     * 更新 OpenAPI 契约并重新生成前端类型定义。
* **修改范围**：
  * `backend/app/ai/router.py`、`backend/app/ai/service.py`
  * `frontend/src/api/client.ts`、`frontend/src/api/generated/schema.d.ts`
  * `backend/tests/test_ai_router.py`
* **验收条件**：
  * 全仓搜索确认没有未经草稿与采纳台账的 AI 自动创建正式领域实体的旁路。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_ai_router.py tests/test_ai_draft_adoption.py`
  * `cd frontend && npm run generate:api-types && npm run typecheck`

---

### 第 9 轮（T04）：按项目/迭代分别持久化人与 Agent 的容量配置

* **建议提交**：`feat(planning): model human and agent capacity separately`
* **依赖关系**：依赖 T01（人机身份系统）、T02（独立评审人字段）。
* **优化点背景**：
  * 目前系统缺乏容量建模，排期时无法评估人类团队的工时上限与 Agent 的并发与预算消耗。
* **详细设计**：
  1. **数据表与模型**：
     * 新建 `app/models/executor_capacity.py`：表名 `executor_capacities`。
     * 字段：`id`, `project_id`, `sprint_id` (可选), `user_id`, `capacity_kind` (`human` | `agent`), `available_hours_per_day` (人类), `max_review_slots` (人类), `max_concurrency` (Agent), `token_budget` (Agent), `timeout_seconds_budget` (Agent), `revision`。
  2. **迁移脚本**：
     * 编写对应的显式 Alembic 迁移脚本，支持自动升降级。
  3. **业务校验服务**：
     * 新建 `app/sprints/capacity.py`：禁止人类用户配置 token 预算，禁止 Agent 配置工时；数值必须非负；跨项目绑定拒绝。
  4. **API 端点**：
     * `GET /projects/{project_id}/capacities`
     * `PUT /projects/{project_id}/capacities/{user_id}`
* **修改范围**：
  * `backend/app/models/executor_capacity.py`
  * `backend/alembic/versions/xxxx_add_executor_capacity.py`
  * `backend/app/sprints/{capacity,schemas,router}.py`
  * `backend/tests/test_capacity.py`（新增）
* **验收条件**：
  * 迁移可平滑执行；模型字段与业务校验严格区分人机；支持基于版本的并发修改。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_capacity.py`
  * `cd backend && uv run ruff check app`

---

### 第 10 轮（T05）：在计划界面配置执行者、评审人与混合团队容量

* **建议提交**：`feat(planning-ui): manage mixed-team assignments and capacity`
* **依赖关系**：依赖 T03（字段归属明确）、T04（容量模型与 API）、D13（排期审阅）。
* **优化点背景**：
  * 前端排期页面中，用户无法直观获知当前排期是否超载，且缺少独立评审人的分配入口。
* **详细设计**：
  1. **容量看板卡片**：
     * 在 `Sprints.tsx` 顶部或侧边展示人机容量状态栏。
     * 人类卡片：展示已分配故事点/预估工时 vs 每日可用工时、已占用评审槽位 vs 最大评审数。
     * Agent 卡片：展示当前迭代并发任务数 vs 并发上限、Token 预算消耗进度条。
  2. **评审人配置交互**：
     * SprintItem 编辑抽屉中增加“评审人（Reviewer）”选择器，前端基于 `user_kind === 'human'` 过滤备选项，防止指派 Agent 作为评审人。
  3. **超载指示器**：
     * 当排期超出配置容量时显示黄色警告标识与解释依据，不强行阻断用户临时微调。
* **修改范围**：
  * `frontend/src/pages/Sprints.tsx`
  * `frontend/src/api/client.ts`
  * `frontend/src/__tests__/pages/Sprints.test.tsx`
* **验收条件**：
  * 清晰区分执行者与评审人选择；正确读取并计算人机容量水位；超载友好提示。
* **验证命令**：
  * `cd frontend && npx vitest run src/__tests__/pages/Sprints.test.tsx`
  * `cd frontend && npm run typecheck`

---

### 第 11 轮（R20）：在事项详情页与运行页接入可靠执行状态与实时事件流

* **建议提交**：`feat(agent-ui): run and recover work from work items`
* **依赖关系**：依赖 R06（Task Brief 任务说明书）、R11（持久作业派发）、R15（游标事件重放）。
* **优化点背景**：
  * 开发者在事项详情页面完成 Brief 编写后，必须跳转至独立的 Agent 页面才能执行，切页后易丢失当前执行流，刷新后也无法从游标继续监听。
* **详细设计**：
  1. **事项页直接发起执行**：
     * 在 `WorkItems` 详情页新增“执行 Agent 编码”动作栏，直接读取当前事项的目标仓库，发起后台 Job。
  2. **事件流与游标续读 Hook**：
     * 新建 `frontend/src/features/agent-runs/useAgentRunStream.ts`：通过 `fetch` 带 Authorization 建立 SSE/流式读取，在收到每条事件时保存 `last_event_id`。
     * 网络中断或用户离开页面后再次返回，带上 `?cursor={last_event_id}` 恢复重放，防止事件丢失或前端列表全量清空重刷。
  3. **运行状态展示与去重**：
     * 显示排队中（queued）、执行中（running）、等待审批（awaiting_approval）、已取消（cancelled）等状态。
     * 提供“请求取消”按钮，点击后立即展示“取消处理中...”。
* **修改范围**：
  * `frontend/src/pages/WorkItems.tsx`
  * `frontend/src/features/agent-runs/`（新增 hook 与组件）
  * `frontend/src/__tests__/pages/WorkItems.test.jsx`
* **验收条件**：
  * 从事项页一键拉起执行；断网/切页重连后从游标平滑续接；步骤检查点正常去重。
* **验证命令**：
  * `cd frontend && npx vitest run src/__tests__/pages/WorkItems.test.jsx`
  * `cd frontend && npm run typecheck`

---

### 第 12 轮（R22）：增加独立容器执行 Adapter（Container Executor）

* **建议提交**：`feat(executor): isolate coding attempts in containers`
* **依赖关系**：依赖 R04（执行基础）、R21（环境变量白名单）。
* **优化点背景**：
  * 当前编码任务通过本地子进程直接在宿主机执行，无法实现真正的文件系统、依赖环境和系统调用级隔离。
* **详细设计**：
  1. **执行器接口抽象**：
     * 新建 `backend/app/code_agent/executors/base.py`，定义 `BaseExecutor`：
       * `async def start(self, run_id: uuid.UUID, attempt_num: int, workspace_path: str, env: dict) -> None`
       * `async def wait(self) -> int`
       * `async def terminate(self) -> None`
       * `async def cleanup(self) -> None`
  2. **Docker/Container 实现**：
     * 新建 `backend/app/code_agent/executors/container.py`：
       * 为每次 attempt 生成唯一容器名与标签：`rdtools-run-{run_id}-att-{attempt_num}`。
       * 仅将指定的 `workspace_path` 挂载到容器内工作目录，使用只读根文件系统与独立的 `/tmp`。
       * 容器内运行身份为非 root 用户（UID 1000）。
       * 绝对不挂载宿主机 Docker socket（`/var/run/docker.sock`）、应用配置文件或敏感路径。
  3. **服务层对接**：
     * `CodeAgentService` 根据配置 `code_agent.executor_type`（`local_process` 或 `container`）选择执行器实例。
* **修改范围**：
  * `backend/app/code_agent/executors/{__init__,base,container}.py`（新增）
  * `backend/app/code_agent/service.py`
  * `backend/app/core/config.py`
  * `backend/tests/test_container_executor.py`（新增）
* **验收条件**：
  * 容器执行时无法读取宿主机敏感哨兵文件；每次 attempt 拥有独立容器实例；执行完毕后容器能被可靠清理。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_container_executor.py`
  * `cd backend && uv run ruff check app`

---

### 第 13 轮（R23）：限制容器资源与网络并接入取消

* **建议提交**：`feat(executor): bound resources network access and cancellation`
* **依赖关系**：依赖 R16（持久化取消）、R22（容器执行器）。
* **优化点背景**：
  * 编码 Agent 容器如果无限制，可能发生 CPU 占用 100%、内存泄漏导致 OOM、失控扫描内部敏感内网地址等风险。
* **详细设计**：
  1. **资源配额配置与注入**：
     * 在 `app/core/config.py` 中增加容器配额项：`cpu_limit` (默认 2.0)、`memory_limit` (默认 4g)、`pids_limit` (默认 200)、`disk_quota`。
     * 创建容器时注入对应的 HostConfig 参数。
  2. **网络出口隔离**：
     * 配置 `code_agent.container_network`：支持配置为仅允许访问模型端点网段或指定代理，默认禁止直连宿主机内网（特别是 PostgreSQL 5432 与 Redis 6379 端口）。
  3. **精确取消接入**：
     * 收到用户或系统取消指令时，通过 `run_id` 和 `attempt` 标签精确检索并发送 `SIGTERM` / `SIGKILL`，禁止使用无约束的模糊 ID 操作其他容器。
* **修改范围**：
  * `backend/app/code_agent/executors/container.py`
  * `backend/app/core/config.py`
  * `backend/tests/test_container_executor.py`
* **验收条件**：
  * 资源限制参数准确生效；取消指令能在秒级内终止容器进程；受限网络配置下无法连通内部保留端口。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_container_executor.py`

---

### 第 14 轮（P12）：验证并持久化 Git / CI Webhook 投递事件

* **建议提交**：`fix(webhooks): verify and deduplicate delivery events`
* **依赖关系**：依赖 P01/P02 交付模型。
* **优化点背景**：
  * GitHub/GitLab 或 Jenkins/CI 触发的 Webhook 存在网络抖动引起的重试与重复投递问题，无去重机制会导致重复触发流转或并发死锁。
* **详细设计**：
  1. **Webhook 接收台账模型**：
     * 新建 `app/models/delivery_webhook_event.py`：表名 `delivery_webhook_events`。
     * 字段：`id`, `source` (github/gitlab), `delivery_id` (外部唯一事件 ID), `event_type`, `payload_hash`, `status` (received/processed/failed), `received_at`。
     * 约束：`(source, delivery_id)` 唯一索引。
  2. **验签与防重流水线**：
     * 在 `app/delivery/webhooks.py` 中实现通用的 `verify_and_record_webhook` 函数：
       * 第一步：计算 HMAC SHA256 签名，不匹配直接返回 401。
       * 第二步：查询 `(source, delivery_id)`，如果已存在且为 processed，直接返回 200 + `{"duplicated": true, "replayed": true}`。
       * 第三步：开启事务插入事件记录，随后分发给下游处理器。
* **修改范围**：
  * `backend/app/models/delivery_webhook_event.py`（新增）
  * Alembic 迁移
  * `backend/app/delivery/webhooks.py`
  * `backend/app/integrations/{github,gitlab}/router.py`
  * `backend/tests/test_webhook_delivery.py`（新增）
* **验收条件**：
  * 伪造签名直接拒绝；同一 Webhook 重复推送时不触发二次处理，返回幂等回执。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_webhook_delivery.py`

---

### 第 15 轮（P13）：将 CI 检查结果与交付版本及代码快照精确绑定

* **建议提交**：`feat(ci): bind verified checks to exact delivery revisions`
* **依赖关系**：依赖 P04（代码快照）、P12（Webhook持久化）。
* **优化点背景**：
  * CI 跑过的测试可能是在较旧或未经审阅的 commit 上执行的，如果直接将事项状态置为“已验证”，存在被绕过审查的代码带病入库风险。
* **详细设计**：
  1. **代码快照 SHA 校验**：
     * 每一个交付产物（DeliveryArtifact）包含目标提交 `commit_hash`。
     * 当 CI 完成回调到达时，从 payload 中提取 `head_sha`。
     * 只有当 `head_sha == delivery_artifact.commit_hash` 时，CI 检查状态（CheckRun）才允许标记为关联有效。
  2. **状态判定与告警**：
     * 若 SHA 不一致，系统记录一条告警审计日志，将检查标记为 `stale_revision`，绝不允许驱动事项状态流转到 `ready_for_release`。
* **修改范围**：
  * `backend/app/delivery/{artifacts,service,router}.py`
  * `backend/tests/test_ci_artifact_binding.py`（新增）
* **验收条件**：
  * CI commit SHA 与审查代码完全一致才可放行；不一致时生成过期检查记录并不改变事项交付状态。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_ci_artifact_binding.py`

---

### 第 16 轮（T10）：保存 AI 调用用量台账与多模型价格核算模型

* **建议提交**：`feat(ai-usage): persist attributable usage and cost records`
* **依赖关系**：依赖基础执行与草稿能力。
* **优化点背景**：
  * 目前无法定量评估在需求编写、排期生成、测试生成和代码修复中到底消耗了多少 Token 和实际财务成本。
* **详细设计**：
  1. **数据模型设计**：
     * 新建 `app/models/ai_usage.py`：表名 `ai_usage_records`。
     * 字段：`id`, `project_id`, `user_id`, `task_type` (intake/sdlc/schedule/agent/defect), `subject_id` (关联实体), `provider` (anthropic/openai/local), `model_name`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `cost_usd`, `created_at`。
  2. **计费规则字典**：
     * 新建 `app/ai/pricing.py`：按模型配置输入/输出 Token 单价（支持版本化），本地模型（local）按 0 费率计算。
  3. **服务层统一拦截记录**：
     * 在各 AI Provider 的返回后置处理中，自动持久化一条用量台账。
* **修改范围**：
  * `backend/app/models/ai_usage.py`（新增）
  * Alembic 迁移
  * `backend/app/ai/{pricing,usage}.py`（新增）
  * `backend/app/ai/providers/` 各适配器
  * `backend/tests/test_ai_usage.py`（新增）
* **验收条件**：
  * 每次 AI 调用产生可归属到项目与任务的用量记录；Token 与美元计费核算准确。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_ai_usage.py`

---

### 第 17 轮（T15）：跨重试 Attempt 的执行预算上限强校验

* **建议提交**：`feat(execution): enforce task budgets across attempts`
* **依赖关系**：依赖 R17（有界重试）、T10（用量记录）。
* **优化点背景**：
  * 单个任务在遇到失败自动重试（Bounded Retries）时，如果每次重试都消耗大量 Token，整个任务的累积开销容易超出团队承受预算。
* **详细设计**：
  1. **累积消耗核算**：
     * 任务（Job）发起下一次 attempt 前，先汇总该 run 已消耗的所有 Token 与成本总和。
  2. **预算门禁**：
     * 对比所属项目的 Agent 预算配额（来自 T04 配置的 `token_budget`）。
     * 若已超预算，立刻终止重试并翻转任务状态为 `budget_exceeded`，停止派发新的子进程或容器。
* **修改范围**：
  * `backend/app/execution/{worker,retry}.py`
  * `backend/app/models/job.py`
  * `backend/tests/test_execution_budget.py`（新增）
* **验收条件**：
  * 超出预算的任务能被安全阻断，不产生失控扣费；异常信息明确可读。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_execution_budget.py`

---

### 第 18 轮（D20）：为缺陷根因提供有来源的候选分析与采纳流

* **建议提交**：`feat(defects): review evidence-linked root cause drafts`
* **依赖关系**：依赖 D08（通用草稿）、P04（审查证据快照）。
* **优化点背景**：
  * 缺陷排查中，AI 常常给出模糊无凭据的臆测原因，难以供开发和测试工程师快速确因。
* **详细设计**：
  1. **证据链绑定**：
     * 分析时必须传入真实的报错日志、测试失败步骤、关联提交的代码差异片段（Patch）。
  2. **草稿生成与条目结构**：
     * 根因草稿（Root Cause Draft）必须明确标注每一个怀疑点的证据出处（文件名、代码行、日志时间戳）。
  3. **确认与采纳**：
     * 用户审阅确认后，将证据链作为权威分析记录附加到 WorkItem 的 `defect_analysis` 结构化字段中。
* **修改范围**：
  * `backend/app/defects/{service,router,schemas}.py`（新增/扩展）
  * `backend/tests/test_defect_root_cause.py`（新增）
* **验收条件**：
  * 无证据的臆测不入正式记录；采纳时要求用户显式确认；生成记录包含可追溯的代码行号与日志引用。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_defect_root_cause.py`

---

### 第 19 轮（T06）：基于事实的阶段等待与流转时长统计

* **建议提交**：`feat(metrics): measure evidence-backed delivery waiting stages`
* **依赖关系**：依赖 A09（事项审计）、R14（运行事件）、P05（审批记录）。
* **优化点背景**：
  * 传统的周期时长（Cycle Time）只计算“进行中到完成”，无法看清究竟是卡在编码、等评审、等验证还是等发布。
* **详细设计**：
  1. **事实阶段划分**：
     * `coding_active`: 编码与提交活跃时间
     * `waiting_review`: 提交完毕到有人做出有效评审的等待时间
     * `waiting_verification`: 评审通过到自动化/人工测试通过的时间
     * `waiting_release`: 验收完成到发布回执写入的等待时间
  2. **区间精确计算**：
     * 从审计日志与运行事件中按时间戳合并连续区间，剔除非工作日或时区漂移，计算出真实的研发阻滞热点。
* **修改范围**：
  * `backend/app/metrics/flow_stages.py`（新增）
  * `backend/app/metrics/router.py`
  * `backend/tests/test_flow_stages_metrics.py`（新增）
* **验收条件**：
  * 各阶段区间不重叠计算；数据缺失时标记 `incomplete` 而非伪造时间；指标计算结果准确。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_flow_stages_metrics.py`

---

### 第 20 轮（T23）：建立可版本化的真实交付任务评测集

* **建议提交**：`test(evals): define versioned delivery evaluation cases`
* **依赖关系**：依赖全流程核心交付协议。
* **优化点背景**：
  * 缺乏固定的、标准化的研发评测用例（Eval Cases），每次修改提示词、模型或流程规则后，难以评估整体研发交付质量是否发生倒退。
* **详细设计**：
  1. **评测基准结构**：
     * 新建 `evals/delivery_benchmarks/` 目录，存放版本化的输入用例（原始需求文本、代码仓库基线、期望的 BA 树、期望的代码变更范围、期望的测试用例）。
  2. **确定性跑分 Runner**：
     * 编写自动化 Eval 脚本，执行全套草稿生成与采纳流程，断言契约完整率、拓扑无环率、权限校验拦截率和生成稳定性。
* **修改范围**：
  * `backend/evals/`（新增用例集与 runner）
  * `backend/tests/test_delivery_evals.py`（新增）
* **验收条件**：
  * 评测用例版本化受 Git 跟踪；断言涵盖格式合法性、证据充分性与安全规则拦截率。
* **验证命令**：
  * `cd backend && uv run pytest tests/test_delivery_evals.py`

---

## 实施规范与提交准则

1. **每轮唯一目标**：每次只能开展并交付当前轮次的一个任务，禁止跨轮合并改动。
2. **测试先行或同行**：每一次提交必须包含新增/修改的业务代码与对等的自动化测试用例，`pytest` 或 `vitest` 必须 100% 通过。
3. **类型与代码风格守门**：
   * 后端改动必须通过 `uv run ruff check app` 与 `pyright`（如有）。
   * 前端改动必须通过 `npm run generate:api-types`（如有 schema 变更）、`npm run typecheck` 与 `npx eslint`。
4. **文档同步更新**：每轮完成后，必须同步在计划文档（`02-ai-drafts.md` 等）与 `tasks.json` 中标记为 `committed`，并在 Git 提交信息中严格注明任务 ID、改动说明与实测证据。
