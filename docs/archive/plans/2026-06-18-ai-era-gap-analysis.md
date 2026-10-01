# RDTools × AI 时代研发工具：差距分析与改进方案

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../plans/2026-09-28-jira-replacement/README.md)。

> 作者：Claude（调研报告）  日期：2026-06-18
> ⚠️ **SUPERSEDED** by [ADR-0001](../../adr/0001-agent-native-roadmap.md) (2026-07-28).
> Its spirit (AI-native gaps: Agentic / Context / Spec->PR) lives on in ADR-0001,
> but the "现状" column is stale — code inspection found the business agent
> runtime, ACP coding agent, HITL wiring, and hybrid search already exist.
> Read ADR-0001 for the canonical, code-verified roadmap.

---

## 一、AI 时代研发工具的核心特征（业界基准）

综合 Cursor、Devin、Factory.ai、Windsurf、Linear、Jira Intelligence、
GitHub Copilot Workspace、Notion AI、Cognition 等 2024–2026 业界产品，
AI 时代研发工具有 **7 大共性特征**：

| # | 特征 | 说明 | 代表产品 |
|---|------|------|----------|
| 1 | **Agentic 工作流** | AI 不只是"问答助手"，而是能自主规划-执行-校验-提交的 Agent；可串接多步骤、可自愈 | Devin、Copilot Workspace、Factory |
| 2 | **Context-Aware（深度上下文）** | 自动索引代码库 / 需求 / 任务 / 历史决策 / 团队规范，构建可检索的语义上下文（向量库 + codebase graph） | Cursor、Windsurf、Continue |
| 3 | **Spec-Driven / Issue-Driven 自动化** | 从一段需求/Issue 出发，自动拆解 → 生成代码 → 开 PR → 触发 CI → 自检合并 | Copilot Workspace、Devin、Factory |
| 4 | **工具调用与系统集成（MCP/Function Calling）** | AI 通过标准协议调用外部系统（Git、CI、Slack、Jira、数据库），形成可组合的工具生态 | MCP（Anthropic 标准被广泛采用） |
| 5 | **人机协作回路（Human-in-the-loop）** | 透明审批、可回退、可观测；关键步骤需要人类 Approval；审计日志完备 | Devin、Copilot Workspace |
| 6 | **实时可观测与洞察** | 持续分析代码质量、缺陷率、交付速度、风险，主动推送预警 | Linear Insights、Jira Intelligence |
| 7 | **生成式 UI / 多模态** | 流式输出、富交互卡片、可编辑的 AI 建议块、图表自动生成 | Cursor Composer、Notion AI |

---

## 二、RDTools 现状盘点

- **定位**：面向 ≤20 人小团队的轻量级"Jira + Confluence + GitLab"研发管理平台。
- **规模**：40+ 域模块、249 个 REST 端点、React 19 前端、28 个页面、MCP Server（覆盖 20+ 工具域）、多 AI Provider（OpenAI/Anthropic/Google/Local）。
- **已有 AI 能力（23 个端点）**：
  - 需求澄清 / 拆分 / 头脑风暴 / 依赖分析
  - 测试用例 & 测试计划生成 / 验收检查
  - 工作量估算 / 排期建议 / 完成预测 / 风险检测
  - 日报 / 周报 / 复盘
  - 缺陷分析、Insights 洞察
  - 流式 chat
- **MCP Server**：已具备工具总线雏形（issues/work_items/wiki/tests/attachments...），是 **最大的差异化资产**。

### 现状评价
✅ **Module 覆盖广、骨架完整** —— 已具备"研发全流程"的领域模型。
✅ **MCP 先发** —— 领先于多数同类工具。
⚠️ **AI 仍停留在"单点助手"阶段**，未形成 Agent 与闭环。
⚠️ **缺乏向量索引 / 语义检索 / Codebase 知识图谱**。
⚠️ **缺乏 Spec→PR 自动化闭环**（AI 生成代码 → 提 PR → CI → 合并）。
⚠️ **Human-in-the-loop / 审计 / 可观测**虽有 approvals、audit_logs，但未与 Agent 串联。

---

## 三、差距矩阵（RDTools ↔ AI 时代基准）

| 维度 | 业界基准 | RDTools 现状 | Gap |
|------|----------|--------------|-----|
| **Agentic** | 多步规划、自愈、长任务 | 单次问答式调用 | 🔴 高 |
| **Context** | 向量库 + codebase graph + 全局记忆 | TTL 5min 纯 SQL 拼装上下文 | 🔴 高 |
| **Spec→PR 闭环** | Issue → 代码 → PR → CI → Merge | 仅有需求拆分到 WorkItem，无代码侧 | 🔴 高 |
| **工具集成** | MCP 已是主流 | 已有 MCP Server ✅ | 🟢 低（领先） |
| **Human-in-loop** | 审批+回退+审计一体化 | approvals/audit_logs 模块独立，未串 Agent | 🟡 中 |
| **洞察** | 持续分析+主动预警 | insights/defect_analysis 静态报表为主 | 🟡 中 |
| **GenUI** | 流式+可编辑卡片+图表生成 | 有 streaming，UI 多为表单/文本 | 🟡 中 |

🔴 = 关键差距，决定产品能否称为"AI 原生"；🟡 = 体验差距；🟢 = 优势项。

---

## 四、Bridge the Gap —— 分阶段改进方案

按"投入产出比 × 战略价值"排序，分三个阶段。

### 🚀 Phase 1：把 AI 从"助手"升级为"Agent"（最高优先级）
> 目标：让 AI 能在 RDTools 内自主完成多步任务，形成最小可用的 Agentic 闭环。

1. **Agent Runtime（核心）** `app/ai/agents/`
   - 引入"Plan → Act → Observe → Reflect"循环（ReAct / function-calling）。
   - 复用现有 MCP Server 作为工具层（**关键：MCP tools = Agent tools**）。
   - 支持长任务持久化（任务状态机 + 断点续跑），落库 `agent_runs` 表。
2. **Human-in-the-loop 接线**
   - Agent 在关键动作前自动创建 `Approval` 记录并暂停；审批通过后继续。
   - 所有 Agent 步骤写入 `audit_logs`，前端新增「Agent 活动流」可视化。
3. **Spec→Task 闭环（MVP）**
   - 选定一条强链路：`需求文本 → AI 拆解 → 创建 WorkItem/Sprint → 生成测试用例 → 触发自动化校验`。
   - 前端提供「一键执行 Agent」按钮 + 可编辑计划视图。

### 🧠 Phase 2：构建真正的"AI 上下文"（关键基础设施）
> 目标：让 AI 拥有项目级长期记忆与语义检索能力。

4. **向量索引层** `app/ai/retrieval/`
   - 嵌入 wiki / requirements / work_items / comments / 代码片段。
   - 抽象 embedding provider（OpenAI/本地），落库 `embeddings` 表（pgvector 或 sqlite-vss）。
5. **Codebase 知识图谱（轻量版）**
   - 对接 git_integration：对仓库做符号级索引（tree-sitter + 简化 AST），存为 work_item ↔ file ↔ symbol 的关联。
   - 让 AI 回答"这个需求改了哪些文件 / 影响了哪些测试"。
6. **统一上下文组装器**
   - 升级 `AIContextManager`：SQL 上下文 + 向量检索 + 图谱邻居 + 团队规范 → 结构化 context。

### 🔗 Phase 3：Spec→PR 全链路 + 持续洞察（差异化）
> 目标：形成端到端的"AI 研发副驾驶"。

7. **代码生成与 PR 自动化**
   - Agent 调用 git_integration：创建分支 → 写代码（接外部 coding agent 或内置 LLM）→ 开 MR → 触发 CI（ci_integration 已存在）→ 自检反馈。
   - 借助现有 `outbound_webhooks` + `ci_integration` 形成事件回路。
8. **主动洞察**
   - 定时任务（scheduler 已存在）跑：缺陷聚类、交付瓶颈、风险预测，结果推送 notifications。
9. **生成式 UI 升级**
   - Agent 输出结构化卡片（diff、图表、可编辑计划块），前端流式渲染。

---

## 五、推荐立即着手（本周可落地）

最小可见进展，避免一次性大重构：

1. **新建 `app/ai/agents/runtime.py`**：实现 ReAct 循环 + 复用 MCP tools。
2. **新增 `agent_runs` 表 + Alembic 迁移**：持久化 Agent 执行。
3. **接线 `approvals` + `audit_logs`**：让 Agent 关键步骤可审批可追溯。
4. **新增 `/api/v1/ai/agents/run` 端点 + 前端「AI Agent」面板**。
5. **落地一条 Demo 链路**：`需求澄清 → 拆 WorkItem → 生成测试用例` 由 Agent 串成。

完成后 RDTools 即从"带 AI 助手的研发管理工具"升级为**"AI Agent 原生的研发管理平台"**，与业界差距从 🔴 降到 🟡。

---

## 六、总结一句话

> RDTools 的 **领域广度 + MCP 先发** 是宝贵资产；当前最大短板是
> **AI 仍是"助手"而非"Agent"，且缺乏 Spec→PR 闭环与语义上下文**。
> 第一优先级是把 Agent Runtime 跑起来并复用已有 MCP 工具层——
> 这能在最小改动下获得最大的"AI 原生"质变。

---

## 附录 A：Phase 1 实施记录（已落地）

> 本节记录了"推荐立即着手"部分的 **实际实现**，状态：✅ 已完成并通过冒烟测试。

### A.1 已交付物

| 层 | 文件 | 说明 |
|----|------|------|
| **Agent Runtime** | `backend/app/ai/agents/runtime.py` | Provider 无关的 ReAct 循环（Thought→Action→Observation→Final）；文本协议，兼容 OpenAI/Anthropic/Google/Ollama；支持 final 回答、未知工具自纠、步数上限保护 |
| **工具注册表** | `backend/app/ai/agents/tools.py` | 把现有 `AIService` 的 9 个能力封装为 Agent 工具（带 OpenAI function-calling schema），单一事实来源 |
| **持久化模型** | `backend/app/models/agent_run.py` | `AgentRun` + `AgentRunStep`，全程可观测、可回放 |
| **迁移** | `backend/alembic/versions/bc1a2e4f5678_add_agent_runs.py` | 幂等的表创建迁移 |
| **Agent Service** | `backend/app/ai/agents/service.py` | 编排：建 run→跑 loop→持久化 step→写 audit_logs→approval 挂起 |
| **HTTP API** | `backend/app/ai/agents/router.py` | `POST /api/v1/ai/agents/run`、`GET /runs`、`GET /runs/{id}` |
| **前端页面** | `frontend/src/pages/AIAgent.jsx` | 目标输入、预设快捷目标、运行详情（步骤流+observation）、历史列表、状态徽标、审批挂起提示 |
| **前端集成** | `App.jsx`、`MainLayout.jsx`、`api/client.js` | 路由 `/ai-agent`、侧边栏入口、`agentApi` |

### A.2 已落地的 Demo 链路

前端「需求 → 测试用例」预设目标一键触发后，Agent 会自主：
1. 调 `clarify_requirement` 澄清需求
2. 调 `generate_test_cases` 生成测试用例
3. 汇总给出最终答案

每一步的 thought / 工具 / 参数 / observation 都持久化并可在前端回看；起始与结束写入 `audit_logs`。

### A.3 验证情况

- ✅ 全部新文件语法检查通过
- ✅ `from app.main import app` 加载成功，3 个新路由可见（总路由数 249 → 252）
- ✅ Agent Runtime 冒烟测试通过：ReAct 循环正确分发工具、真实执行、给出 final 答案
- ✅ 集成测试通过：`AgentRun`/`AgentRunStep` 落库、`audit_logs` 写入
- ✅ Alembic 迁移应用成功（dev DB 已在 head `bc1a2e4f5678`）
- ✅ 前端 `vite build` 通过

### A.4 Human-in-the-loop 状态

- 所有只读分析工具（当前 9 个）无需审批，直接执行并审计。
- 框架已就绪：任一工具在注册表设置 `requires_approval=True` 后，Runtime 会抛 `ApprovalRequired`，Service 自动创建 `ApprovalRequest` 并把 run 置为 `awaiting_approval`，前端显示审批入口。
- 下一步（Phase 1 续）：把"创建 WorkItem / 修改 Issue"等真正 mutating 的 service 操作加入工具表并打开 `requires_approval`，即形成完整 HITL 闭环。

### A.5 下一步建议（回到 Phase 2/3）

1. 向量索引层（pgvector / sqlite-vss）解决"上下文浅"问题（🔴 差距）。
2. Codebase 知识图谱对接 `git_integration`，支撑 Spec→PR（🔴 差距）。
3. 把 mutating service（work_items/issues/sprints 创建）注册为需审批工具，闭合 HITL。
