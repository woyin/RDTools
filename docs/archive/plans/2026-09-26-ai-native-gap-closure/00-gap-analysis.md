# RDTools 当前 AI Native 差距分析

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

日期：2026-09-26。代码基线：`master@672c3298acea06fe694f9639e7b280101ac3f717`。
本次是分析与计划，未修改产品实现、迁移数据库或执行真实发布。实施入口见 [README](README.md)。

## 1. 结论

**RDTools 已有较完整的 AI 研发平台领域底座，但还不能把“目标委托到真实交付”作为已验收的产品能力。当前主要差距是接线、运行可靠性、证据约束与真实验收，而不是缺少更多 Agent 名称。**

这一判断来自当前源码、调用方检索、65 项定向测试及两个隔离行为探针，不来自旧计划的完成标签。已有事项与来源、权限身份、版本化草稿、审批、上下文快照、任务租约、交付产物和 MCP 应当复用。9 月 25 日新增的 PO、QA、漂移检测、JIT、生命周期等实现中，多项尚停留在辅助函数加单元测试层面。

最先需要填补的四个缺口：

1. **执行可持续**：真正提交领取租约、正确分派审批恢复任务、续租并处理重启；让实际编码走容器。
2. **结果可信**：接口失败不能在前端显示审批成功；改了验收规则必须使旧结果失效；Agent 返回文本和 CI 单项成功不能等同交付完成。
3. **交付闭合**：真实 PR 发布、Webhook 接收与处理、所需 CI 检查、合并/部署回执、事项验收需要连成同一条证据链。
4. **效果可测**：生产调用写入用量台账，预算能阻断实际调用，评测执行产品入口，真实试点记录人工投入与交付质量。

不提供“AI Native 达到百分之多少”的分数：目前缺少真实使用样本与线上运行证据，功能数量也不能换算为成熟度。

## 2. 本项目的工作定义与目标场景

AI Native 在本计划中指：用户委托一个有边界的研发目标，系统基于授权可见的项目事实组织行动，在失败、等待、审批和重启后继续推进，用可追溯结果证明完成，并根据真实反馈改进质量与成本。它不是统一行业认证，也不要求零人工审批或多 Agent 集群。

这一定义采用目标、反馈和可验证结果原则，来源为 [Anthropic 的 agent 架构说明](https://www.anthropic.com/engineering/building-effective-agents)；区分轨迹与最终环境状态的评测依据为 [Anthropic agent evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)。授权、Webhook 和持久恢复的来源与适用边界见 [一手研究](../../../research/2026-09-26-ai-native-primary-sources.md)。

首个验收场景限定为：**一个项目、一个事项、一个仓库、一款实际编码 Agent、一个托管平台，完成一个可验证的小缺陷修复或测试改进**。沿用既定 GitHub 默认；实际首批团队使用 GitLab 时，只替换发布与事件 Adapter，不重做领域协议。

用户应能完成以下旅程：

1. 提交意图，确认澄清结果、任务范围、验收条件、允许动作与预算。
2. 系统固化输入版本并执行；用户看见真实进度，能补充信息、取消或接管。
3. 系统产生对应代码版本的测试、独立审查和变更证据。
4. 人在一个审阅入口查看证据并批准具体发布动作；失败或改版后重新判断授权。
5. 系统创建真实 PR，接收并核对 CI、合并、必要的发布事实。
6. 满足该事项的验收政策才置为完成，保留每个结果的来源与费用。

首个真实 PR 是独立可验收里程碑；它不需要等待全量知识学习或效能看板。需要上线才能验收的事项，还必须有部署/发布回执和必要人工验收；只要求合入的文档或测试任务可采用明确的合入验收政策。**PR 创建、CI 通过、合并、发布、验收是不同事实。**

## 3. 已有资产与差距

“已有”只表示本次读到实现；除第 6 节列明内容外，不表示本次已经运行验证。

| 维度 | 可以复用的当前能力 | 当前缺口与产品影响 | 工作组 |
|---|---|---|---|
| G01 持久执行 | ExecutionJob/Attempt、租约、检查点、恢复分类、审批恢复意图 | 领取未提交、恢复任务分派不正确、心跳/恢复未接 worker；Web 与 coding 仍有进程内路径 | F04、R01–R14 |
| G02 执行隔离 | 环境白名单、ContainerExecutor、限额参数 | 实际编码仍走 ACPClient；容器没有接入执行，代理环境变量不足以证明网络强隔离 | R07–R09、R13、V05 |
| G03 意图与验收 | Task Brief 字段、草稿采纳、ExecutableSpec、PO/QA 函数 | 结构化规约缺少产品写入与执行闭环；改断言仍沿用 passed；QA 目前生成骨架 | I01–I07 |
| G04 上下文与授权 | WorkItemPrincipal、项目权限、ContextBundle、JIT 原型 | 任务快照/JIT 未成为实际 run 的统一输入；后台身份与 scope 需贯穿整个委托；来源撤权、过期与不可信文本需执行约束 | I05、K01 |
| G05 审批与证据 | 独立 review_diff、Findings、Approval CAS、内容寻址产物 | 审查覆盖不完整；审批未绑定完整不可变目标；MCP 自报证据尚不能证明可信测试通过 | D01–D04、D11–D12 |
| G06 真实外部交付 | 仓库/集成模型、Webhook 验签去重、CI SHA 辅助校验 | open_pr 只做本地提交；CI 主链不消费快照校验；需要外部写入幂等和超时对账 | D05–D07、D09、D13 |
| G07 证据驱动状态 | 受治理事项状态用例、生命周期映射 | 生命周期函数无生产调用方；仅凭 ci_verified 能到 done；缺少可靠事件投递与完整门禁 | D08、D10 |
| G08 人的操作体验 | 工作台队列、事项启动、运行面板、审批 diff | 审批/发布失败降级成假记录；取消提前显示完成；没有统一 DoD/CI/审批/发布决策台 | F02–F03、R12、I04、D11–D12 |
| G09 成本与效能 | 用量模型、价格函数、预算函数、效能页面 | 用量写入无生产调用方；job_id/run_id 混用；预算仅在重试检查；指标未基于真实验收且看板没有费用明细 | C01–C07 |
| G10 反馈与知识 | learned constraints 表与读取、ADR 扫描函数 | 驳回尚未生成记忆；新约束直接 active；漂移未参与实际审查；缺少审阅、失效和使用回溯 | K01–K04 |
| G11 评测与运营 | 单元测试、PostgreSQL 作业、浏览器固定响应主链、版本化数据集 | 最新“全链”测试直接拼函数；数据集测试主要检验 schema；无当前真实模型、真实交付和团队收益记录 | V01–V05、L01–L02 |

## 4. 可定位的代码证据

### E01：任务被领取，但租约没有持久化

[worker.py](../../../../backend/app/execution/worker.py) 的 `run_worker_poll_once` 在 session 中调用 `claim_due_job`，随后退出 session，再开 session 执行任务；没有提交领取事务。[jobs.py](../../../../backend/app/execution/jobs.py) 的领取函数只 flush。

**本轮实测**：内存 SQLite 两个独立 session，关闭第一个 session 前是 `leased / token=true / attempts=1`，新 session 读到 `pending / token=false / attempts=0`。证明此会话边界会丢失领取结果；没有据此声称已验证 PostgreSQL 多 worker。

此外，[AgentService.start_run_background](../../../../backend/app/ai/agents/service.py) 在写 ExecutionJob 之前已提交 AgentRun，和注释中的“同一事务”不符。两者之间退出会留下缺少执行意图的 run。

### E02：恢复、租约与运行结果尚未在 worker 中组合

[approvals/service.py](../../../../backend/app/approvals/service.py) 写入 `payload.kind=approval_resume`；[worker.py](../../../../backend/app/execution/worker.py) 对所有任务都读取 `goal` 并调用 `_drive_existing_run`，没有按 action/kind 调用 `resume_agent_run`。它还在驱动函数返回后直接将 job 标为 succeeded；驱动函数自身会捕获错误并将 run 标为 failed，或暂停为 awaiting_approval，因此 job 成功不等于 run/交付成功。

生产源码检索只找到 `heartbeat` 和 `recover_expired_jobs` 的定义，没有 worker 调用。[jobs.py](../../../../backend/app/execution/jobs.py) 又允许直接领取过期任务，绕开 [recovery.py](../../../../backend/app/execution/recovery.py) 的“不确定副作用先对账”分类。

### E03：检查点与取消存在身份/事务断点

[service.py](../../../../backend/app/ai/agents/service.py) 的 `_record_intent` 调用 [checkpoints.py](../../../../backend/app/execution/checkpoints.py) 后仅 flush，并未在外部动作前形成独立的持久记录。仅凭“数据库写操作”就把 create 类工具列为可幂等重放，也不足以证明重复执行安全。

[agents/router.py](../../../../backend/app/ai/agents/router.py) 取消入口把 `run_id` 传给按 ExecutionJob 主键查找的 `request_cancel`；这两个模型使用不同 ID。前端 [useAgentRunStream.ts](../../../../frontend/src/features/agent-runs/useAgentRunStream.ts) 在请求成功后立即展示 cancelled，轮询失败被忽略；非空 run A 切换到 run B 时没有清空 A 的游标和事件。

### E04：容器隔离是未接入的 Adapter

[code_agent/service.py](../../../../backend/app/code_agent/service.py) 的 `_run_agent_once` 直接使用 `ACPClient.for_agent`；`ContainerExecutor` 的生产引用仅为定义和导出。Coding run 仍使用 `asyncio.create_task` 与 `_LIVE_RUNS`。

[container.py](../../../../backend/app/code_agent/executors/container.py) 的 restricted 模式返回 `--network=restricted` 并注入代理变量，没有建立强制代理的网络策略；`NO_PROXY` 还列入 allowed hosts 和内部域名。恶意子进程是否能绕代理直连，当前代码/参数测试不能证明。模型凭据被过滤后怎样访问模型，也需要受控通道的完整实现。

[compose.yaml](../../../../compose.yaml) 只有数据库、Web 和前端，没有 execution worker、沙箱镜像/网络、共享工作区与产物存储配置。这里评价仓库默认部署，不推断任何仓库外线上配置。

### E05：规约可存储，不等于可执行或已被采纳

[specs.py](../../../../backend/app/work_items/specs.py) 支持 replace/list/verify；但生产调用方检索没有找到 replace/verify 的使用入口。MCP 只有读取规约。`verify_spec(passed: bool)` 不关联测试回执或代码版本。

**本轮实测**：同一 rule_id、相同 Given/When/Then 和 assertion_type，把 `assertion_payload.expected` 从 200 改为 500，状态仍是 passed 且保留验证时间。原因是 unchanged 比较未含 payload/auto_verifiable。

[po_agent.py](../../../../backend/app/ai/agents/po_agent.py) 的新 PO 分析函数、[qa_agent.py](../../../../backend/app/ai/agents/qa_agent.py) 的合成函数没有生产调用方。QA 生成 `_run_target` 的 NotImplementedError 和边界测试 skip；`verify_red_green` 接收调用者提供的两个布尔值，尚未运行前后两个代码版本。

### E06：上下文原型不能替代运行输入协议

[context_bundle.py](../../../../backend/app/ai/context_bundle.py) 已有来源摘要、权限入口、预算和持久化模型；[jit_context.py](../../../../backend/app/ai/jit_context.py) 接收调用者提供的文件文本并提取 Python interface。不要重新建设两套检索系统。

本轮生产调用检索未找到 `compile_jit_bundle` 的消费者；run 仍接收自由文本 goal/context。JIT 也没有“读取相关文件、增量补充信息、固化实际消费快照”的完整产品路径。后续应把 JIT 作为既有 ContextBundle 的内部实现，并在使用时再次核对授权。

### E07：已有独立审查，但完成度与审批对象仍需约束

[runtime.py](../../../../backend/app/ai/agents/runtime.py) 已在 open_pr 前硬接独立 review_diff，不能称为“完全没有独立审查”。但 [review_diff.py](../../../../backend/app/ai/agents/review_diff.py) 只发送 `segments[0]`，`covered_files` 却来自全部文件，partial 时仍可能给出空发现。`auto_approvable=all(...)` 不能表达审查缺失、失败与部分覆盖；当前工具仍要求人工审批，这里不声称已经发生自动绕过。

新增 [adversarial_reviewer.py](../../../../backend/app/ai/agents/adversarial_reviewer.py) 的静态扫描没有接入这条路径。审批 payload 主要是工具参数、截断 diff 和发现；[resume.py](../../../../backend/app/approvals/resume.py) 恢复时重新解析工具，不形成“仓库/目标分支/输入版本/完整产物摘要/动作”的统一绑定验证。

### E08：证据存储与外部真实交付之间仍有缺口

[delivery_tools.py](../../../../backend/mcp_server/tools/delivery_tools.py) 已能保存回传 diff、commit_hash 和 test_summary；后两者由调用方提供，不能当作权威 CI 结果，且没有稳定提交操作键。[artifacts.py](../../../../backend/app/delivery/artifacts.py) 保存真实 bytes，但默认路径来自 workspace_root 的父目录，并非自动位于 compose 的 uploads 卷。

[open_pr.py](../../../../backend/app/ai/agents/open_pr.py) 明确只在本地沙箱创建随机分支、提交，没有 push 或托管平台 PR 调用。

[integrations/router.py](../../../../backend/app/integrations/router.py) → [ci_integration/service.py](../../../../backend/app/ci_integration/service.py) 只记录构建事件及可选缺陷；没有调用 [delivery/verification.py](../../../../backend/app/delivery/verification.py)。后者只检验单个 status 与 SHA，尚未集合必需检查、测试规约与批准对象。

[delivery/webhooks.py](../../../../backend/app/delivery/webhooks.py) 有去重存储，但先查再写存在并发冲突处理缺口；状态只有 processed 的简单路径，未建立持久 inbox 的接收/处理/重试/对账闭环。

### E09：生命周期函数不能证明“零接触发布”

[lifecycle_engine.py](../../../../backend/app/work_items/lifecycle_engine.py) 在生产树中只有定义，无调用方；`ci_verified` 可从 in_progress/needs_validation 直接到 done，无需检查规约、审批或真实合并/发布。

[test_ai_native_e2e_lifecycle.py](../../../../backend/tests/test_ai_native_e2e_lifecycle.py) 直接创建 WorkItem/DeliveryArtifact，并逐个调用 PO、规约、状态机和 CI 函数；产物 sha256 为固定零串，文件并未真实生成，规约仍未验证，最后 done。它是有价值的组件组合沙盘，不能证明产品入口和真实交付无断流。[旧验证报告](../../../verification/ai-native-lifecycle.md) 应按这个边界修订。

### E10：失败被产品页面表现为成功

[Approvals.tsx](../../../../frontend/src/pages/Approvals.tsx) 的加载失败返回 mock；创建失败伪造本地审批；`decideLocal` 在 API 失败时仍改变审批状态；AI 审查失败还生成肯定性替代文案。

[Releases.tsx](../../../../frontend/src/pages/Releases.tsx) 同样存在 mock 列表和失败后创建 local 记录。工作台和部分事项页面已改善，不代表所有关键链路都已去掉这类行为。修复应针对这些具体页面，不重做所有 UI。

### E11：台账/预算/指标之间存在事实缺口

[ai/usage.py](../../../../backend/app/ai/usage.py) 的 `record_ai_usage` 在生产树中只有定义。[providers/base.py](../../../../backend/app/ai/providers/base.py) 仍返回文本；OpenAI Provider 有内存 token 指标，但不是项目/任务可归因的持久台账。

[circuit_breaker.py](../../../../backend/app/execution/circuit_breaker.py) 用 `AIUsageRecord.run_id == job.id` 汇总，只有 retry 入口调用；不能限制首次运行中的连续模型/工具调用。触发时 flush 后抛 HTTPException，须补入口级事务验证，不能假定冻结状态一定提交。

[ai_efficiency.py](../../../../backend/app/metrics/ai_efficiency.py) 用人工状态/字段修改代理“人工代码重写”，将 completed AgentRun 的 attempt 当作首遍质量通过，分母排除了失败 run；审批等待按 WorkItem ID 查询，而编码审批的 entity_id 实为 AgentRun ID。现有 [效能页](../../../../frontend/src/pages/Metrics/AIEfficiencyDashboard.tsx) 没有读取费用数据，自主率的补集也不能被解释为实际人工重写率。

### E12：学习和评测尚未形成反馈回路

[learned_constraints.py](../../../../backend/app/knowledge/learned_constraints.py) 有 capture/get/archive，读取已接入 context；但驳回生产路径没调用 capture，且 capture 直接 active。后续应先生成候选，再由有权人员确认适用范围与有效期。

[drift_detector.py](../../../../backend/app/knowledge/drift_detector.py) 具备 ADR 规则扫描/提案辅助函数，没有接入实际快照审查；不能称为已运行的代码/ADR 知识图谱。

[test_delivery_evals.py](../../../../backend/tests/test_delivery_evals.py) 只验数据集字段/数量，不运行每个 expected/forbidden。现有 [浏览器记录](../../../verification/main-chain.md) 明确采用固定模型响应和人工发布记录。没有取得当前 SHA 的真实模型质量、隔离执行或团队连续迭代效果证据。

## 5. 与旧计划的关系

本计划补齐当前剩余行为，不把旧 128 项全部重置重做，也不按“第 35 轮已完成”推断验收。

| 旧计划项（必须带日期识别，旧 ID 有复用） | 当前判断 | 本轮承接 |
|---|---|---|
| 09-12 A/D 组事项、scope、草稿基础 | 多项已有正式实现；本次不做全面重新认证 | 保留，新的入口复用相同用例与 CAS |
| 09-12 R08–R17、09-23 R20/R22/R23 | 模型与辅助函数存在，worker/编码/UI 接线仍有断点 | F04、R01–R14 |
| 09-12 P01–P18、09-23 P12/P13 | 本地产物、审查、签名和校验函数存在；真实发布与验收未贯通 | D01–D13 |
| 09-25 S01/A10/A12/C10 | 规约、PO、QA、JIT 是可复用原型，缺产品入口/实跑 | I01–I07、K01 |
| 09-25 A11/R24/W10 | 保留原独立审查；新对抗扫描、审阅台和事件推进未整体交付 | D02、D08、D10–D12 |
| 09-25 K01/K02 | 存储/扫描存在，待接驳回与审核生效 | K02–K04 |
| 09-23 T10/T15/T23；09-25 E10/M06/F05/V05 | 用量、预算、指标、沙盘存在，证据边界不足 | C01–C07、V01–V05 |
| 09-12 O03/O04/O07 | 仍需真实团队/模型/仓库/观察窗口；本次没取得其验收记录 | L01–L02 |

新任务实际 ID 均带 `AN-` 前缀，避免与旧计划重号；上表为简写。

## 6. 本轮验证与限制

**当前验证**：以下命令在该 SHA 执行，结果 `65 passed in 3.10s`：

```bash
cd backend
uv run --frozen --extra dev python -m pytest -q \
  tests/test_ai_native_e2e_lifecycle.py tests/test_work_item_lifecycle.py \
  tests/test_ci_artifact_binding.py tests/test_executable_specs.py \
  tests/test_task_circuit_breaker.py tests/test_ai_usage.py \
  tests/test_jit_context.py tests/test_architecture_drift.py \
  tests/test_adversarial_reviewer.py tests/test_po_agent.py \
  tests/test_qa_agent.py tests/test_delivery_evals.py
```

两个探针在 `sqlite+aiosqlite:///:memory:`、独立 session 中直接调用当前实现，未访问业务库。规约探针使用合法的 `api_contract` 类型。复现步骤见 [verification.md](verification.md)。这两个结果证明现存缺口，不是新增功能通过。

**继承证据**：09-12 baseline 中的全量检查、09-13 浏览器主链记录、09-25 生命周期报告，只作为历史材料，未计入本次通过数。

**未验证**：全量 CI、当前浏览器交互、PostgreSQL 并发、Docker 强隔离、真实模型、外部 PR/CI/部署、线上配置及真实团队收益。本次没有为了纯计划运行全量门禁，也没有授权或执行对外发布。

没有发现生产调用方的结论来自对 `backend/app`、`backend/mcp_server` 的定义、引用与现有入口检索；它不涵盖仓库外私有扩展。对未来 Adapter 的第三方 API 细节，实施该任务时再核实官方文档，避免现在冻结过期契约。
