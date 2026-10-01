# RDTools AI Native 深度演进与落地执行计划（第 21 轮至第 35 轮）

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../plans/2026-09-28-jira-replacement/README.md)。

日期：2026-09-25  
基线 Commit：`dbb2909`（第 6 轮至第 20 轮已全部完成，覆盖：D13 排期采纳、D17 测试总结草稿、D18 AI 草稿收敛、T04 人机容量模型、T05 计划页容量 UI、R20 事项启动 Agent 流式事件、R22/R23 容器执行与限额、P12 Webhook 防重、P13 CI 快照强绑定、T10 AI 用量台账、T15 跨重试预算、D20 根因草稿、T06 流转耗时指标、T23 交付基准用例）  
执行原则：严格遵守 **详细技术分析 ➡️ 架构与契约设计 ➡️ 自动化测试先行 ➡️ 编码实现 ➡️ 全量回归 ➡️ 单次原子化提交**。每一次提交必须是独立完整、代码与测试同行、无中间坏状态的原子提交。

## 2026-09-26 证据校正（AN-F01）

以下历史设计与原基线标识保留，不能把“已全部完成”解释为真实业务验收。
当前核对基线为 `672c3298acea06fe694f9639e7b280101ac3f717`；实施以
[差距填补计划](2026-09-26-ai-native-gap-closure/README.md) 为准。
独立 `review_diff` 已接入 open_pr 审批前；新增对抗扫描与原有独立审查不是同一实现。
`ContainerExecutor` 尚未接入实际编码路径，open_pr 目前只做本地沙箱提交。
本表的自动验证列描述测试覆盖范围，不声称本次重跑了全部测试；历史定向结果与限制见
[验证记录](2026-09-26-ai-native-gap-closure/verification.md)。

| 旧任务（本文件日期） | 实现 | 生产调用 | 自动验证范围 | LIVE |
|---|---|---|---|---|
| S01 | 规约模型和存取函数 | 读取已接 MCP，写入/验证尚未接产品 | 规约函数测试 | 未验收 |
| R24 | 原审批 diff/Findings 视图存在 | 未形成 DoD/CI/发布统一审阅台 | 无完整决策旅程证据 | 未验收 |
| M05 | brief/evidence MCP 工具 | 已注册，证据仍含调用方自报字段 | 工具权限/存储测试 | 未验收 |
| W10 | 生命周期映射函数 | 无生产事件消费者 | 状态函数与沙盘 | 未验收 |
| K01 | 约束存储、读取、归档 | 读取接 context；驳回未接 capture | 辅助函数测试 | 未验收 |
| A10 | PO 启发式/模型分析函数 | 未接澄清草稿用例 | 分析函数测试 | 未验收 |
| A11 | 新静态/模型对抗扫描函数 | 未接原有 review_diff 链 | 扫描函数测试 | 未验收 |
| A12 | QA 测试骨架及布尔结果分类 | 未实际运行 base/head 测试 | 语法/分类函数测试 | 未验收 |
| R25 | 容器网络参数与环境过滤 | 实际编码仍经宿主 ACPClient | 参数测试，不证明强隔离 | 未验收 |
| E10 | 任务费用/次数熔断函数 | 仅 retry 调用，归因与事务仍有缺口 | 函数预算场景 | 未验收 |
| C10 | JIT 排序/裁剪/接口提取 | 无生产调用方 | 编译函数测试 | 未验收 |
| K02 | ADR 扫描与提案辅助函数 | 未接真实快照审查 | 扫描函数测试 | 未验收 |
| M06 | 效能计算与查询 | 已接路由，指标事实口径待修正 | 聚合函数测试 | 未验收 |
| F05 | 效能页面 | 已接指标查询，未读取实际费用 | 页面固定响应测试 | 未验收 |
| V05 | 生命周期函数组合沙盘 | 非产品入口 | 测试直接拼接各函数 | 未验收 |

---

## 目录与概览

| 轮次 | 任务 ID | 类型 | 建议提交标题 | 范围与说明 |
|:---|:---|:---|:---|:---|
| **第 21 轮** | S01 | BE+M | `feat(specs): define machine-executable acceptance criteria schemas and validation` | 结构化可机读 DoD 验收标准数据模型与校验 |
| **第 22 轮** | R24 | FE | `feat(review-deck): create high-density evidence and diff decision UI` | 面向 30 秒极速决策的审阅台前端界面 |
| **第 23 轮** | M05 | BE | `feat(mcp): expose work item task brief and artifact emission tools to MCP` | 深度暴露任务规格获取与证据产物回传给 IDE (Cursor/Pi) |
| **第 24 轮** | W10 | BE | `feat(work-items): event-driven automated status progression` | 零接触（Zero-Touch）事件驱动的事项状态自流转状态机 |
| **第 25 轮** | K01 | BE+M | `feat(knowledge): capture rejection feedback as project learned constraints` | 审阅打回反馈自动沉淀为项目规约记忆 (Learned Constraints) |
| **第 26 轮** | A10 | BE | `feat(agents): implement requirement clarification and DoD generator agent` | 专职需求分析 PO Agent：模糊意图澄清与 DoD 分解 |
| **第 27 轮** | A11 | BE | `feat(agents): implement adversarial code review agent before human gating` | 专职对抗评审 Agent：代码提交前的质量与架构挑刺内审 |
| **第 28 轮** | A12 | BE | `feat(agents): implement automated test case and edge case synthesis agent` | 专职 QA Agent：变异测试与边界自动化用例合成 |
| **第 29 轮** | R25 | BE | `feat(executor): enforce network egress whitelist and ephemeral micro-sandboxes` | 编码微容器硬隔离与网络出向白名单管控 |
| **第 30 轮** | E10 | BE | `feat(execution): enforce task-level cost and attempt circuit breakers` | 任务级累计 Token/费用与重试次数财务熔断保护 |
| **第 31 轮** | C10 | BE | `feat(context): compile just-in-time minimal context bundle for task execution` | 即时最小上下文编译器 (JIT Context Bundle) |
| **第 32 轮** | K02 | BE | `feat(knowledge): detect architecture drift between code changes and ADRs` | 代码变更与 ADR 架构设计双向同步及漂移检测 |
| **第 33 轮** | M06 | BE | `feat(metrics): calculate autonomy rate and first-pass verification metrics` | 新一代 AI 研发效能度量计算引擎 (自主交付率/首遍通过率) |
| **第 34 轮** | F05 | FE | `feat(analytics): provide task-level AI cost attribution and ROI dashboard` | 任务级用量成本核算与投入产出比 (ROI) 分析看板 |
| **第 35 轮** | V05 | BE+T | `test(evals): end-to-end automated simulation of intent-to-release delivery chain` | 意图输入到发布全链路端到端自动化基准沙盘评测集 |

---

## 一、 现状深度审计与架构差距分析

### 1. 现有资产与架构优势
- **Actor 混合团队底座已就绪**：用户模型已完成 human 与 agent 的分类；容量模型已将人类每日工时/评审槽位与 Agent 并发/Token 预算分离。
- **草稿化（AI Draft）防止数据库污染**：所有非确定性 AI 输出（排期、测试、缺陷分析）均走 Draft 审阅与原子采纳流，并记录到 `ai_decision_records`。
- **事实证据闭环（Delivery Artifacts & P13）**：代码变更快照已不可篡改归档，CI Webhook 回调能够与 Artifact 的 `head_revision` 强一致比对，阻断代码漂移。
- **高可用执行底座（Execution Recovery & Jobs）**：具备分布式租约、指数退避重试、跨重试累计预算校验和断点分类。

### 2. 核心技术差距（From Copilot to Native）
1. **事项仍是“面向人读的非结构化文本”**：
   - 现状：需求描述与验收标准（Acceptance Criteria）仍是纯文本或简易字符串数组。
   - 差距：Agent 无法将其解析为**确定性的断言目标（DoD Assertion Matrix）**，导致执行完成与否全靠 LLM 自我评估。
2. **缺乏多 Agent 岗位化分工与对抗式内审（No Swarm / No Adversarial Checks）**：
   - 现状：当前只有一个全能型的 `AgentRun`（Business Agent）和辅助的 `CodingAgentRun`。
   - 差距：单个 Agent 既当程序员又当审查员，极易产生确认偏差（Confirmation Bias）；缺少专门的 PO Agent（澄清需求）、QA Agent（边界变异测试）与 Adversarial Reviewer（苛刻对抗评审）。
3. **交互范式仍是“看板 CRUD”而非“审阅与决策台（Review & Decision Deck）”**：
   - 现状：前端依然需要人类手动点击下拉菜单拖动状态、指派责任人。
   - 差距：当 Agent 交付大量代码后，人类的瓶颈在于**“高密度证据审阅”**。缺少将 Diff、测试报告、CI 状态、合规证据合一的极速决策工作台。
4. **状态流转未做到“事件驱动的无感跃迁（Zero-Touch）”**：
   - 现状：代码合并或 CI 成功后，仍需手动流转事项。
   - 差距：应当基于真实交付事件（Webhook、CI Verified、Approval）全自动流转，彻底消灭“补卡”心智负担。
5. **知识体系静态孤立（Static Wiki vs Living Graph）**：
   - 现状：Wiki 与实际代码库脱节，ADR 架构决策缺乏自动检测；Agent 每次调用的上下文是项目全局拼接，Token 膨胀且存在无关噪声。

---

## 二、 系统架构图

```mermaid
flowchart TB
    subgraph Client_Layer [无感嵌入与操作层]
        WebDeck[决策与审阅台 Review Deck (R24)]
        MCPHub[Headless MCP Hub / Cursor / IDE (M05)]
    end

    subgraph Orchestration_Layer [意图与多 Agent 对抗协作引擎]
        POAgent[PO Agent\n需求澄清与 DoD 生成 (A10)]
        CoderAgent[Coder Agent\n沙箱隔离编码与测试]
        AdversarialAgent[Adversarial Reviewer\n对抗性架构与质量挑刺 (A11)]
        QAAgent[QA Agent\n变异与边界用例合成 (A12)]
    end

    subgraph Execution_Governance [执行隔离与治理安全]
        MicroSandbox[Egress-Controlled 容器沙箱 (R25)]
        TaskBudgetGate[任务级费用与重试熔断器 (E10)]
        ZeroTouchEngine[事件驱动无感流转状态机 (W10)]
    end

    subgraph Data_Evidence [证据图谱与智能效能]
        ExecSpecs[(结构化机读规约 Executable Specs (S01))]
        ArtifactStore[(不可篡改交付物与快照 P13)]
        LivingGraph[(代码/ADR 动态架构图谱 (K02))]
        LearnedRules[(项目经验规约记忆 (K01))]
        AIMetrics[(AI 效能: 自主率/首遍通过/阻塞延迟 (M06/F05))]
    end

    WebDeck <--> Orchestration_Layer
    MCPHub <--> Orchestration_Layer
    Orchestration_Layer --> MicroSandbox
    MicroSandbox --> ArtifactStore
    ArtifactStore --> ZeroTouchEngine
    ZeroTouchEngine --> ExecSpecs
    Orchestration_Layer <--> LivingGraph
    Orchestration_Layer <--> LearnedRules
    TaskBudgetGate --> MicroSandbox
    Execution_Governance --> AIMetrics
```

---

## 三、 详细任务设计与落地计划

### 第 21 轮（S01）：机读可执行验收标准模型与校验引擎

* **建议提交**：`feat(specs): define machine-executable acceptance criteria schemas and validation`
* **优化点背景**：
  * 需求卡片上的验收标准纯靠文本表述，Agent 无法在沙箱中进行断言验证；必须将验收条件结构化为包含输入、动作、预期结果与断言类型的确定性机读规约矩阵。
* **详细设计**：
  1. **数据模型**：
     * 新增 `backend/app/models/executable_spec.py`：表名 `executable_specs`。
     * 字段：`id`, `work_item_id`, `rule_id` (UUID), `given_clause`, `when_clause`, `then_clause`, `assertion_type` (`unit_test`, `api_contract`, `regex_output`, `manual_observation`), `auto_verifiable` (bool), `status` (`unverified`, `passed`, `failed`), `last_verified_at`。
  2. **双模兼容接口**：
     * 事项创建/更新 Schema 允许传统数组与结构化列表共存；提供自动语法解析器将文本按 GWT（Given-When-Then）结构化。
  3. **校验服务**：
     * 针对 `auto_verifiable=True` 的项，强制要求提供可机读断言类型。
* **修改范围**：
  * `backend/app/models/executable_spec.py`（新增）
  * `backend/alembic/versions/*_add_executable_specs.py`
  * `backend/app/work_items/{schemas.py, service.py, router.py}`
  * `backend/tests/test_executable_specs.py`（新增）
* **验收条件**：
  - 事项成功绑定多条结构化规则，并保留规则独立验证状态。
  - Alembic 迁移脚本执行并通过 `alembic check`。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_executable_specs.py`

---

### 第 22 轮（R24）：面向极速决策的审阅台前端界面

* **建议提交**：`feat(review-deck): create high-density evidence and diff decision UI`
* **优化点背景**：
  * 人机团队的核心组织瓶颈已转变为“人类审阅等待延迟”。需要将分散的 Git Diff、单元测试清单、CI 结果、安全合规检查整合为一屏式审阅台。
* **详细设计**：
  1. **组件设计**：
     * `frontend/src/features/review-deck/ReviewDeckModal.tsx`：提供全屏双栏分屏视图。
     * 左栏（Evidence Panel）：展示不可篡改交付物元数据、变异测试覆盖率、CI 验证标签（带 P13 认证标识）。
     * 右栏（Diff & Spec Panel）：展示语义级 Git Diff 语法高亮对比，以及第 21 轮的 DoD 规约逐条打钩确认面板。
  2. **操作动作**：
     * `Approve & Create PR`：一键调用审批接口创建远端真实 PR。
     * `Reject with Feedback`：弹窗收集修改指引，并自动落库为后续重试 Prompt。
* **修改范围**：
  * `frontend/src/features/review-deck/`（新增组件包）
  * `frontend/src/pages/WorkItems.tsx`
  * `frontend/src/api/client.ts`
  * `frontend/src/__tests__/features/ReviewDeck.test.tsx`（新增全面测试）
* **验收条件**：
  - 审阅台正确拉取真实的 `DeliveryArtifact` 与代码 Diff。
  - 审批与打回均走原子事务，409 版本冲突友好提示重新拉取。
* **验证命令**：
  - `cd frontend && npm run test -- src/__tests__/features/ReviewDeck.test.tsx`
  - `cd frontend && npm run typecheck`

---

### 第 23 轮（M05）：深度暴露任务规格获取与证据产物回传给 IDE

* **建议提交**：`feat(mcp): expose work item task brief and artifact emission tools to MCP`
* **优化点背景**：
  * 开发者大部分时间停留在 Cursor / VS Code / Claude Code 等本地环境，需让外部 Agent 经由标准 MCP 协议拉取任务要求并回传验证产物。
* **详细设计**：
  1. **暴露工具**：
     - `get_executable_task_brief(work_item_id)`：输出包含结构化 DoD、上下文依赖、禁止反模式的机读 Prompt Bundle。
     - `emit_delivery_evidence(work_item_id, diff_content, test_summary, commit_hash)`：
       - 外部 Agent 编码完成后，直接通过此工具上报变更快照。
       - 服务端调用 `store_artifact` 写入证据存储，挂载待审阅标记。
  2. **权限与范围绑定**：
     - 严格受调用者 API Key 所在项目的权限约束，防止跨项目越权读写。
* **修改范围**：
  * `backend/mcp_server/tools/delivery_tools.py`（新增）
  * `backend/mcp_server/tool_policy.py`
  * `backend/mcp_server/server.py`
  * `backend/tests/mcp_server_tests/test_delivery_tools.py`（新增）
* **验收条件**：
  - 外部 MCP 客户端能够独立获取任务并回传产物，生成的前端 Review Deck 可直接打开审阅。
* **验证命令**：
  - `cd backend && uv run pytest tests/mcp_server_tests/test_delivery_tools.py`

---

### 第 24 轮（W10）：零接触（Zero-Touch）事件驱动的事项状态自流转

* **建议提交**：`feat(work-items): event-driven automated status progression`
* **优化点背景**：
  * 消除“写完代码再去系统里拖看板”的人肉负担，系统状态应完全根据代码与验证事实真实驱动。
* **详细设计**：
  1. **事件流转引擎**：
     * 新建 `backend/app/work_items/lifecycle_engine.py`。
     * 监听内部事件总线：
       - Agent 启动执行 ➡️ 自动转为 `in_progress`。
       - 证据产物上报（EvidenceEmitted） ➡️ 自动转为 `needs_review`。
       - 人工审批通过（ApprovalGranted） ➡️ 自动转为 `needs_validation`。
       - CI 强验证通过（P13 Verified） ➡️ 自动推进至 `done`。
  2. **CAS 冲突安全防护**：
     - 每次流转校验当前版本，并在遇到并发变更时记录审计警告，绝不覆盖未预期的状态。
* **修改范围**：
  * `backend/app/work_items/lifecycle_engine.py`（新增）
  * `backend/app/delivery/verification.py`
  * `backend/app/approvals/service.py`
  * `backend/tests/test_work_item_lifecycle.py`（新增）
* **验收条件**：
  - 模拟完整代码提交至 CI 成功事件流，事项无需任何人工干预自动流向 `done`。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_work_item_lifecycle.py`

---

### 第 25 轮（K01）：审阅打回反馈自动沉淀为项目规约记忆

* **建议提交**：`feat(knowledge): capture rejection feedback as project learned constraints`
* **优化点背景**：
  * 人类每次打回 Agent 代码的原因（如“禁止使用全局变量”、“缺少边界判断”）往往在后续任务中被重复犯下。
* **详细设计**：
  1. **模型定义**：
     * 新建 `backend/app/models/learned_constraint.py`：`project_learned_constraints` 表。
     * 字段：`id`, `project_id`, `category` (architecture/code_style/security/performance), `constraint_text`, `anti_pattern_example`, `source_work_item_id`, `status` (`active`/`archived`)。
  2. **自动提取与注入**：
     * 当人工在审阅台点击 Reject 并输入原因时，系统提取规约草稿并确认落库。
     * `AIContextManager` 在组装后续编码与审阅 Prompt 时，自动拉取活跃的 Learned Constraints 作为强制约束注入。
* **修改范围**：
  * `backend/app/models/learned_constraint.py`（新增）
  * `backend/alembic/versions/*_add_learned_constraints.py`
  * `backend/app/ai/context.py`
  * `backend/tests/test_learned_constraints.py`（新增）
* **验收条件**：
  - 拒绝打回后自动沉淀规则，在后续 Agent 运行上下文中准确呈现该规则。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_learned_constraints.py`

---

### 第 26 轮（A10）：专职需求分析 PO Agent

* **建议提交**：`feat(agents): implement requirement clarification and DoD generator agent`
* **优化点背景**：
  * 原始需求通常充斥着歧义与遗漏，若直接交给编码 Agent 会导致大量无效试错。
* **详细设计**：
  1. **Agent 核心职责**：
     * 分析输入需求文本与现有架构，识别“未明确的边界情况”、“隐式假设”与“缺失的异常流”。
     * 生成：
       - `clarification_questions`（提问列表供人补充）。
       - 候选机读验收标准（Given-When-Then GWT 矩阵）。
  2. **输出流转**：
     * 产出物存入草稿箱，人类确认后一键补齐事项的结构化 DoD。
* **修改范围**：
  * `backend/app/ai/agents/po_agent.py`（新增）
  * `backend/app/ai/agents/router.py`
  * `backend/tests/test_po_agent.py`（新增）
* **验收条件**：
  - 模糊输入能稳定生成至少 3 条结构化验收规约和关键边界提问。
  - 无模型配置时安全降级为标准启发式模板。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_po_agent.py`

---

### 第 27 轮（A11）：专职对抗评审 Agent（Adversarial Reviewer）

* **建议提交**：`feat(agents): implement adversarial code review agent before human gating`
* **优化点背景**：
  * 编码 Agent 自查往往受自身思维定势影响，需要设立专门“找茬”的独立对抗审查 Agent。
* **详细设计**：
  1. **审查策略**：
     * 注入独立对抗性 System Prompt，专挑代码异味、潜在并发竞态、未捕获异常、ADR 规范背离与安全隐患。
  2. **审查闸门（Quality Gate）**：
     * 若检出 Block/Critical 缺陷，直接挂载 `Findings` 并驳回给 Coder Agent，在进入人类审阅前完成至少一轮内审迭代。
* **修改范围**：
  * `backend/app/ai/agents/adversarial_reviewer.py`（新增）
  * `backend/app/defect_analysis/findings_schemas.py`
  * `backend/tests/test_adversarial_reviewer.py`（新增）
* **验收条件**：
  - 注入含有硬编码密钥或竞态条件的代码时，评审 Agent 能稳定识别并给出阻断建议。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_adversarial_reviewer.py`

---

### 第 28 轮（A12）：专职 QA Agent 变异测试与边界自动化用例合成

* **建议提交**：`feat(agents): implement automated test case and edge case synthesis agent`
* **优化点背景**：
  * 开发产出的代码往往缺少变异与极端边界覆盖，由 QA Agent 专职根据机读 DoD 逆向构造红绿测试用例。
* **详细设计**：
  1. **测试生成机制**：
     * 读取变更文件与对应 `ExecutableSpec` 规则。
     * 生成针对断言的测试代码（例如 Pytest/Vitest 测试套件）。
  2. **变异自验（TDD 双向验证）**：
     * 在沙箱中执行生成的测试代码：要求在变更前代码上必须失败（Red），在变更后代码上必须通过（Green）。
* **修改范围**：
  * `backend/app/ai/agents/qa_agent.py`（新增）
  * `backend/app/testing/{service.py, schemas.py}`
  * `backend/tests/test_qa_agent.py`（新增）
* **验收条件**：
  - 生成的代码符合项目工程规范，且沙箱执行可正确捕获断言通过。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_qa_agent.py`

---

### 第 29 轮（R25）：编码微容器硬隔离与网络出向白名单管控

* **建议提交**：`feat(executor): enforce network egress whitelist and ephemeral micro-sandboxes`
* **优化点背景**：
  * Agent 自主执行系统命令具有安全风险，必须做到环境销毁、无宿主凭据透传、出向网络严格白名单管控。
* **详细设计**：
  1. **网络白名单配置**：
     * 容器网络默认仅放行已配置的内部代码仓库域名和受信依赖源镜像（如国内 NPM/PyPI 源），其它公网请求全部 Drop。
  2. **敏感环境变量剔除**：
     * 容器环境隔离过滤：绝不传入 `*_SECRET*`, `*_KEY*`, `OPENAI_*` 等主平台特权凭据。
* **修改范围**：
  * `backend/app/code_agent/container_executor.py`
  * `backend/app/core/config.py`
  * `backend/tests/test_container_egress.py`（新增）
* **验收条件**：
  - 容器尝试访问未放行外网 IP 被内核防火墙/Docker 网络阻断。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_container_egress.py`

---

### 第 30 轮（E10）：任务级费用与重试熔断器

* **建议提交**：`feat(execution): enforce task-level cost and attempt circuit breakers`
* **优化点背景**：
  * 防止因死循环或难以收敛的复杂缺陷，导致 Agent 无休止重试从而引发账单失控。
* **详细设计**：
  1. **财务与次数熔断准则**：
     * 单事项设定预算软限与硬限（默认单任务 $5.00 USD，最大 attempt=3）。
  2. **熔断挂起**：
     * 触发硬限后，状态强制变更为 `frozen_by_budget`，释放计算租约，推送人工求助通知。
* **修改范围**：
  * `backend/app/execution/retry.py`
  * `backend/app/ai/usage.py`
  * `backend/tests/test_task_circuit_breaker.py`（新增）
* **验收条件**：
  - 达到单任务消耗上限后，下一次重试被直接拦截并抛出熔断异常。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_task_circuit_breaker.py`

---

### 第 31 轮（C10）：执行任务即时最小上下文编译器（JIT Context Bundle）

* **建议提交**：`feat(context): compile just-in-time minimal context bundle for task execution`
* **优化点背景**：
  * 全量拼接项目信息不仅浪费 Token，而且充斥着无关信息，容易引发 LLM 注意力漂移与幻觉。
* **详细设计**：
  1. **AST 与符号切片**：
     * 根据事项涉及的修改文件或 Bug 堆栈，提取直接相关函数签名、模型定义与接口调用链。
  2. **动态装配 Bundle**：
     * 自动组装：目标文件接口定义 + 关联数据表结构 + 模块专属 Learned Constraints + 本地验证命令。
     * 将上下文大小控制在固定 Token 窗口（如 8k tokens）之内。
* **修改范围**：
  * `backend/app/ai/jit_context.py`（新增）
  * `backend/app/ai/context.py`
  * `backend/tests/test_jit_context.py`（新增）
* **验收条件**：
  - 对特定函数 Bug，编译器生成的切片精准包含调用链上下游而剔除其余无关模块。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_jit_context.py`

---

### 第 32 轮（K02）：代码变更与 ADR 架构设计的漂移检测

* **建议提交**：`feat(knowledge): detect architecture drift between code changes and ADRs`
* **优化点背景**：
  * 研发文档（ADR）容易随代码演进而过时。需在代码提交时检测是否破坏了架构规约，并在违背时自动提示更新。
* **详细设计**：
  1. **ADR 规约解析**：
     * 解析 `docs/adr/*.md`，结构化提取架构分层约束与技术选型规则。
  2. **漂移检测**：
     * 比对交付产物中的代码修改，当检测到架构越级依赖或未声明的新框架引入时，标记 `ArchitectureDriftWarning`，并在审阅台中呈现警告，同时自动起草 ADR 修订建议草稿。
* **修改范围**：
  * `backend/app/knowledge/drift_detector.py`（新增）
  * `backend/app/delivery/verification.py`
  * `backend/tests/test_architecture_drift.py`（新增）
* **验收条件**：
  - 故意引入违反 ADR 约定的跨层依赖时，系统精准告警。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_architecture_drift.py`

---

### 第 33 轮（M06）：新一代 AI 研发效能度量计算引擎

* **建议提交**：`feat(metrics): calculate autonomy rate and first-pass verification metrics`
* **优化点背景**：
  * 传统的敏捷故事点和燃尽图在人机混合团队中失效。需要量化 Agent 自主交付能力与人类协作摩擦。
* **详细设计**：
  1. **度量指标实现**：
     * **自主交付率（Autonomy Rate）**：无需人工重写代码直接合入的 Agent 事项比例。
     * **首遍通过率（First-Pass Verification Rate）**：一次性通过所有 DoD 规约与 CI 校验的任务比例。
     * **人类等待延迟比（Human Bottleneck Ratio）**：任务卡在待审阅状态的耗时占比。
  2. **计算接口**：
     * 提供按项目、迭代、团队范围的聚合统计。
* **修改范围**：
  * `backend/app/metrics/ai_efficiency.py`（新增）
  * `backend/app/metrics/router.py`
  * `backend/tests/test_ai_efficiency_metrics.py`（新增）
* **验收条件**：
  - 完善处理空数据边界，指标计算公式具备数学确定性。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_ai_efficiency_metrics.py`

---

### 第 34 轮（F05）：任务级用量核算与投入产出比（ROI）分析看板

* **建议提交**：`feat(analytics): provide task-level AI cost attribution and ROI dashboard`
* **优化点背景**：
  * 团队管理层需要直观看到 AI 工具带来的实际财务投入产出比（算力花费 vs 人工节省工时）。
* **详细设计**：
  1. **前端看板展示**：
     * `frontend/src/pages/Metrics/AIEfficiencyDashboard.tsx`。
     * 自主交付率趋势图。
     * 财务支出与工时收益对照柱状图（每 $1 算力成本节约的小时数）。
     * 研发流转瓶颈识别图（高亮机器执行耗时 vs 人工等待耗时）。
* **修改范围**：
  * `frontend/src/pages/Metrics/AIEfficiencyDashboard.tsx`（新增）
  * `frontend/src/api/client.ts`
  * `frontend/src/__tests__/pages/AIEfficiencyDashboard.test.tsx`（新增）
* **验收条件**：
  - 看板完全由真实接口数据渲染，支持项目与时间维度筛选，无硬编码假数据。
* **验证命令**：
  - `cd frontend && npm run test -- src/__tests__/pages/AIEfficiencyDashboard.test.tsx`
  - `cd frontend && npm run build`

---

### 第 35 轮（V05）：意图输入到发布全链路端到端自动化基准沙盘评测集

* **建议提交**：`test(evals): end-to-end automated simulation of intent-to-release delivery chain`
* **优化点背景**：
  * 保证经过上述 14 轮改造后，整套 AI Native 系统在真实交付主链上运转流畅，不发生断流与回归。
* **详细设计**：
  1. **评测沙盘用例**：
     * 构建包含“模糊需求输入 ➡️ PO Agent 澄清与 DoD 生成 ➡️ 人工微调 ➡️ Coder 隔离编写 ➡️ Adversarial 评审 ➡️ Review Deck 审批 ➡️ CI 强验证 ➡️ 零接触发布”的标准测试沙盘。
  2. **自动化评测脚本**：
     * 执行仿真并量化全流程耗时、Token 花费及状态流转的准确性，生成报告归档至 `docs/verification/ai-native-lifecycle.md`。
* **修改范围**：
  * `backend/evals/datasets/ai_native_lifecycle.json`（新增）
  * `backend/tests/test_ai_native_e2e_lifecycle.py`（新增）
  * `docs/verification/ai-native-lifecycle.md`（新增说明）
* **验收条件**：
  - 评测用例在独立环境 100% 成功执行，并输出标准可验证结果。
* **验证命令**：
  - `cd backend && uv run pytest tests/test_ai_native_e2e_lifecycle.py -v`

---

## 四、 工程落地准则与风险控制

1. **测试驱动与原子化提交（TDD & Atomic Commit）**：
   - 每一轮必须包含完整的实现代码与专属测试，单次 commit 保持独立编译和测试通过。
   - 严禁混合不同轮次的改动，提交信息统一遵循 Conventional Commits 格式。
2. **Schema 兼容性与 Alembic 零漂移（Migration Invariance）**：
   - 任何涉及表结构调整的轮次（S01, K01 等），必须包含完整的升降级迁移脚本，并通过 `uv run pytest tests/test_*migration.py` 验证 `alembic check` 为 0 changes。
3. **真实环境与渐进放行（Safe Fallback）**：
   - 涉及 LLM 的调用均需提供确定性降级方案（离线或缺少 API Key 时安全回退为规则模板），保障非 AI 基础功能不受阻断。
4. **前端零虚构数据（No Fake Mocks in Production）**：
   - 前端加载中、空列表、异常时展示明确的状态组件，禁止在正式生产代码中使用静态假数据伪造成功。
