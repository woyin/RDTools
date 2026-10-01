# 执行者地基（Actor Foundation）设计

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

- 日期：2026-09-02
- 状态：已评审通过，待实施
- 轨道定位：AI 时代项目管理改造 · 第一子项目（治理 D + 执行者 A 的公共地基）

## 1. 背景与目标

RDTools 的目标形态是**人 + agent 混编团队**：容量、WIP、路由、指标都按执行者类型建模，人聚焦审查与验证。改造按「治理 → 执行者 → 仪式/流动」推进，本子项目是其余所有轨道的公共地基，交付四件事：

1. Agent 身份：agent 能被排期、被筛选、有成员与权限口径。
2. 运行追溯：coding agent 运行与工作项建立关联。
3. 执行者标注：治理事件记录 actor 类型，为后续循环时间分解铺垫。
4. 采纳台账：AI 建议的采纳/拒绝结果统一落库，作为 retro 与 prompt 优化的数据源。

## 2. 现状事实（已核实）

| 事实 | 位置 | 含义 |
|---|---|---|
| `ApiKey` 绑定 `user_id`，服务 MCP 认证 | `backend/app/models/api_key.py` | agent 行持 ApiKey 即可经 MCP 以自己身份操作，服务令牌路径零新增 |
| `AIScheduleSuggestion` 已有 `accepted`/`feedback` | `backend/app/models/ai_schedule.py` | 采纳语义存在但分散、不可跨类型聚合 |
| `WorkItem` 无 `assignee_id`，只有 `owner_id`/`reporter_id` | `backend/app/models/work_item.py` | 指派面在 `SprintItem.assignee_id`，支撑「责任人与执行者分离」 |
| `CodingAgentRun` 有 `user_id`/`agent_name`，无 `work_item_id` | `backend/app/models/coding_agent_run.py` | 运行是项目级记录，追溯链断在工作项处 |
| `User` 无 kind 字段；`SprintItem.assignee_id` FK 直指 `users.id` | `backend/app/models/user.py`、`sprint.py` | 「分给人」处处成立，「分给 agent」无处安放 |
| `KanbanCardMove`/`AuditLog` 无 actor 类型 | `backend/app/models/lean_kanban.py`、`audit_log.py` | 流动事件无法区分人机 |
| 无工作项状态流转历史表 | — | actor 标注落在 `kanban_card_moves` 与 `audit_logs` 即可覆盖现状 |

## 3. 关键决策

### D1 Agent 身份 = 用户行（方案一）

`users` 表新增两列承载 agent 身份，复用整套成员/权限/指派机制：

- `user_kind`：`human | agent`，String(20)，not null，default `human`，索引。
- `agent_name`：String(100)，nullable，unique，仅 agent 行填写；与 `CodingAgentRun.agent_name` 同一命名空间（如 `claude-code`）。

放弃的替代方案：独立 `agent_workers` 表 + 多态指派双列（领域更纯但所有指派消费面都要改，本规模下收益主要是审美）；仅事件层 actor 标注（规划期无法把事项承诺给 agent，混合团队核心场景不成立）。

Agent 不建独立配置表：执行参数沿用现有启动 API 传参（YAGNI）。

### D2 责任人与执行者分离（治理原则首次落地）

- `work_items.owner_id` 仅允许 human：治理责任主体必须是人。
- `sprint_items.assignee_id` 可指向 agent：执行者可以是 agent。
- agent 必须先经现有 `ProjectMember`（role=member）挂进项目，才可被指派——复用权限模型，不造新机制。

### D3 认证边界：挡交互式登录，放行 ApiKey

- 密码登录、OAuth callback、session/refresh 路径：`user_kind=agent` → 401，尝试记入审计。agent 行 `password_hash` 置空。
- ApiKey/MCP 路径零改动：key → user → 权限解析既有，agent 行持 key 即以 agent 身份操作。

### D4 actor_type 推导规则

| 认证主体 | actor_type |
|---|---|
| `user_kind=agent` 的用户（经 ApiKey/MCP 或系统代启） | `agent` |
| human 用户（JWT / ApiKey） | `human` |
| 定时任务 / automation | `system` |

### D5 统一采纳台账，不回填旧表

新表 `ai_decision_events`（append-only，不继承 `updated_at`，参照 `AuditLog`）：

- `decision`：`accepted | rejected | modified`
- `subject_type` / `subject_id`：多态引用（无 FK），如 `schedule_suggestion` / `test_case_draft`
- `user_id`、`decided_at`、`note`（Text，nullable）

各表既有 `accepted` 字段保留为操作状态；台账负责跨类型聚合（采纳率、决策时延），未来新增 AI 功能类型零表变更。台账写入与业务变更同事务。

## 4. 数据模型变更（一次 Alembic 迁移）

| 表 | 变更 |
|---|---|
| `users` | + `user_kind`（见 D1）、+ `agent_name`（见 D1） |
| `coding_agent_runs` | + `work_item_id` GUID nullable FK `work_items.id`（`ondelete="SET NULL"`），索引；与该表现有 `project_id`/`user_id` 裸 GUID 风格不同，此项带 FK 以保证证据链完整性 |
| `kanban_card_moves` | + `actor_type`（default `human`）；执行者引用复用既有 `moved_by_id` |
| `audit_logs` | + `actor_type`（default `human`）；执行者引用复用既有 `user_id` |
| `ai_decision_events` | 新表（见 D5） |

纯增量变更；旧行语义不变（`actor_type` 默认 `human` 与历史行为一致）。

## 5. API 与服务层语义

- `POST /projects/{id}/coding-agent-runs`：body 增加可选 `work_item_id`；校验工作项与 run 同属一个 project，否则 400。新增 `GET /work-items/{id}/coding-agent-runs`。
- 指派：`sprint_items.assignee_id` 接受 agent 行（校验 `user_kind=agent` 且为项目成员）。`suggest_assignment` 的候选集由调用方通过请求体传入（`SmartAssignmentRequest.team_members`，已核实后端不查询用户表），候选过滤属调用端职责，不在本子项目后端范围。
- Owner 变更：目标为 agent 行 → 400。
- 采纳台账：`AIScheduleSuggestion` 目前仅有模型与迁移，运行时不存在 accept/reject 端点（已核实）。本子项目交付台账模型与写入服务（与调用方同事务）；接入发生在采纳类端点落地的后续任务。
- 成员出口过滤原则：人机混排的出口必须能区分/过滤 agent。盘点结果：项目概览 `member_count` 仅计人类成员（落地）；`GET /projects/{id}/members` 响应增加 `user_kind` 供消费方区分（落地）；通知、IM 卡片、@提及按 `user_id` 传播，agent 成员进入通知流为已知边界，留待 B/C 轨治理。

## 6. 错误处理

| 场景 | 行为 |
|---|---|
| agent 行尝试密码登录 / OAuth | 401，尝试写入审计日志 |
| 指派非成员 agent / agent 作 owner / run 跨项目挂接 | 400，带具体错误码 |
| 台账写入失败 | 与业务变更同事务整体回滚（采纳不生效），杜绝状态与台账不一致 |

## 7. 测试策略

- 迁移：空库 `alembic upgrade head` + `alembic check`（沿用 README 命令链）。
- 认证边界：agent 行密码登录 401、OAuth 401；ApiKey 路径 agent 身份可用且 `audit_logs.actor_type=agent`。
- 指派：agent 指派成功 / 非成员 agent 400 / `owner_id=agent` 400 / `suggest_assignment` 候选过滤。
- 运行挂接：`work_item_id` 成功挂接、跨项目 400、按工作项查询。
- 台账：accept/reject/modified 三类决策落库、同事务回滚验证。
- actor 标注：card move 与 audit 的 `actor_type` 推导三态。
- 新模块遵循 README 90% 分支覆盖率规则。

## 8. 非目标（后续轨道钩子）

- 容量模型、WIP 按执行者限制、循环时间指标页（A/C 轨）——本子项目交付完整可查的数据，不交付指标界面。
- 自动路由与拉动策略（C 轨）：本子项目不自动启动 run。
- 仪式自动化：站会 digest、retro 模块、backlog 卫生治理（B 轨）。
- AI 助手型 `AgentRun`（`backend/app/models/agent_run.py`）的工作项挂接：模式与 CodingAgentRun 相同，复用本设计，暂缓实施。

## 9. 术语

沿用 `CONTEXT.md`。本文新增：

- **执行者（Executor）**：承接工作项执行的成员，human 或 agent；与治理责任人（owner，仅 human）相对。
