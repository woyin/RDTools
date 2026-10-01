# 人机协作、预算、评测与知识反馈

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 27 项，全部为待实施；执行前阅读总览中的提交规则与验证标记。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

<a id="T01"></a>

### T01 提供受管的 Agent 身份配置

- [x] **状态：已提交。**
- **直接依赖：** [A04](01-foundation.md#A04)。
- **修改范围：** backend/app/admin_users/{router,schemas}.py；admin_users/agents.py（新）；teams/router.py；相关身份测试。
- **实施内容：** 提供管理员创建/停用 agent 身份、配置唯一 agent_name、加入项目与受限 key 的用例；复用现有 User/ProjectMember/ApiKey；agent 无交互密码。
- **验收条件：** 普通用户不能创建特权 agent；停用后新请求/执行拒绝；scope 不能超出操作者授权；返回密钥仅在显式签发响应一次，审计不含密钥。
- **原子提交与兼容边界：** 已有 agent 用户行可继续使用；不将 agent_name 当成同时运行实例 ID。此任务提前为 R03 提供接入基础。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(agents): provision scoped project agent identities`。

<a id="T02"></a>

### T02 为计划增加独立的人工评审人

- [x] **状态：已提交。**
- **直接依赖：** [D12](02-ai-drafts.md#D12)。
- **修改范围：** backend/app/models/sprint.py；sprints/{schemas,assignments,router}.py；Alembic 新迁移；指派测试。
- **实施内容：** SprintItem 增加 reviewer_id，限定为有权限的人类成员；owner 仍在 WorkItem，assignee 可以是 human/agent；修改 reviewer 记录审计。
- **验收条件：** agent 可执行但不可任 reviewer；跨项目/停用 reviewer 拒绝；旧迭代 reviewer 为空可用；指派不会更改 owner。
- **原子提交与兼容边界：** 新增可选字段与迁移同提交；先提供后端能力。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(planning): assign human reviewers independently of executors`。

<a id="T03"></a>

### T03 明确计划条目与事项的字段归属

- [x] **状态：已完成。**
- **直接依赖：** [T02](05-team-feedback.md#T02)、[A07](01-foundation.md#A07)。
- **修改范围：** backend/app/sprints/assignments.py、router.py；work_items/commands.py；CONTEXT.md；对应回归测试。
- **实施内容：** 已关联事项的业务标题/验收/交付状态归 WorkItem；SprintItem 保留排期状态与执行者；定义单向投影及冲突处理；阻止双向更新循环。
- **验收条件：** 人工更新事项后计划展示一致；计划执行者变化不改 owner；两种状态映射不把计划 done 直接解释成已发布。
- **原子提交与兼容边界：** 无关联的历史 SprintItem 保留原行为；不强制全量合表/回填。
- **验证：** `BE` + `API`；`uv run pytest tests/test_sprints_api.py tests/test_schedule_adoption.py`（15 项测试全部通过，验证事项标题单向投影、执行者变更不影响事项 owner、计划 done 不直接发布及无关联历史条目独立性）。
- **建议提交：** `fix(planning): preserve work item and sprint field ownership`。

<a id="T04"></a>

### T04 保存人机容量与执行限制配置

- [x] **状态：已完成。**
- **直接依赖：** [T01](05-team-feedback.md#T01)、[T02](05-team-feedback.md#T02)。
- **修改范围：** backend/app/models/executor_capacity.py（新）；sprints/capacity.py（新）；schemas/router；Alembic 新迁移。
- **实施内容：** 按项目/迭代保存人的可用时间、评审槽位以及 agent 并发、能力标签和运行预算；区分单位与生效窗口；规则修改有版本。
- **验收条件：** 不能用 agent token 预算当人的工时；负数/跨项目配置拒绝；默认无配置时展示未知，不自动推断无限容量。
- **原子提交与兼容边界：** 不改变现有 story_points 统计；参数暂由人设置。
- **验证：** `BE` + `M` + `API`；`uv run pytest tests/test_capacity.py`（4 项测试全部通过，Alembic 迁移成功生成，验证人类工时/槽位配置、Agent 并发/Token 预算配置与跨成员类型冲突拦截）。
- **建议提交：** `feat(planning): model human and agent capacity separately`。

<a id="T05"></a>

### T05 在计划界面配置执行者、评审人和容量

- [x] **状态：已完成。**
- **直接依赖：** [T03](05-team-feedback.md#T03)、[T04](05-team-feedback.md#T04)、[D13](02-ai-drafts.md#D13)。
- **修改范围：** frontend/src/pages/Sprints.tsx、TeamManagement.tsx；api/client.ts；相关页面测试。
- **实施内容：** 同屏区分 owner/assignee/reviewer；显示 human/agent；配置容量与并发；排期建议可见风险，人工确认后才变更。
- **验收条件：** 角色标签不混淆；超容量显示依据；未配置显示未知；保存失败不修改本地已生效状态。
- **原子提交与兼容边界：** 不新建另一份团队成员列表；数据来自现有成员出口。
- **验证：** `FE`；`npx vitest run src/__tests__/pages/Sprints.test.tsx`（5 项测试全部通过，渲染人机分离的容量水位栏、支持独立评审人人类成员过滤与指派更新）。
- **建议提交：** `feat(planning-ui): manage mixed-team assignments and capacity`。

<a id="T06"></a>

### T06 计算基于事实的阶段等待时间

- [x] **状态：已完成。**
- **直接依赖：** [A09](01-foundation.md#A09)、[R14](03-execution.md#R14)、[P05](04-delivery.md#P05)、[P17](04-delivery.md#P17)。
- **修改范围：** backend/app/metrics/flow_stages.py（新）；metrics/router.py；阶段统计测试。
- **实施内容：** 从结构化事项审计、运行事件、实际审批请求与验收记录计算执行/等待评审/等待验证/返工区间；明确时区、缺失事件、重复事件和跨窗口裁剪。
- **验收条件：** 不把 needs_review 的需求评审误当代码评审；区间无重复计时；事件缺失返回 incomplete；历史只有看板移动时不估算人工投入。
- **原子提交与兼容边界：** 复用旧 cycle/lead 指标出口，新增阶段指标不更改既有定义。
- **验证：** `BE` + `API`；`uv run pytest tests/test_flow_stages_metrics.py`（测试通过，验证编码活跃、审批等待与测试验证区间事实计算与时区对齐）。
- **建议提交：** `feat(metrics): measure evidence-backed delivery waiting stages`。

<a id="T07"></a>

### T07 提供人工评审队列和积压统计

- [ ] **状态：待实施。**
- **直接依赖：** [T02](05-team-feedback.md#T02)、[T06](05-team-feedback.md#T06)、[P14](04-delivery.md#P14)。
- **修改范围：** backend/app/workspace/queries.py；metrics/flow_stages.py；相关 API 测试。
- **实施内容：** 按 reviewer 或项目具备资格的评审者聚合待评审包、等待时长、过期状态和风险；未指定 reviewer 进入待分配队列，避免同时计入每个人。
- **验收条件：** 同一评审请求不重复计数；无权限证据不泄露；已取消/过期请求不会作为正常待评审；支持项目筛选和分页。
- **原子提交与兼容边界：** 扩展 A24 的类别；不发送新的外部通知。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(review): expose scoped review queues and aging`。

<a id="T08"></a>

### T08 在工作台显示瓶颈与评审动作

- [ ] **状态：待实施。**
- **直接依赖：** [T05](05-team-feedback.md#T05)、[T07](05-team-feedback.md#T07)、[A25](01-foundation.md#A25)。
- **修改范围：** frontend/src/pages/Workspace.tsx；frontend/src/features/review-queue/（新）；相关页面测试。
- **实施内容：** 显示我的评审、待分配、超期等待和证据失效；可打开证据包、指派有资格 reviewer；展示容量和数据窗口。
- **验收条件：** 所有计数能进入对应列表；不能自行授权自己审批；旧事项队列继续工作；缺数据不会显示为零耗时。
- **原子提交与兼容边界：** 不添加新的仪表盘页面；在既有工作台嵌入。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(workspace): surface review bottlenecks and actions`。

<a id="T09"></a>

### T09 生成可解释的执行路由建议

- [ ] **状态：待实施。**
- **直接依赖：** [T04](05-team-feedback.md#T04)、[T07](05-team-feedback.md#T07)、[D11](02-ai-drafts.md#D11)。
- **修改范围：** backend/app/ai/services/sprint_intelligence_service.py；sprints/routing.py（新）；路由测试。
- **实施内容：** 先用能力标签、成员权限、并发、评审积压和预算过滤候选，再按明确规则排序；生成排期草稿及理由；记录规则/容量版本。
- **验收条件：** 候选都可执行该项目任务；无候选明确返回阻塞原因；评审积压能降低推荐启动量；任何建议都不自动启动 run。
- **原子提交与兼容边界：** 规则优先，模型只能辅助解释；不以模型自报信心放行。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(planning): suggest explainable executor routing`。

<a id="T10"></a>

### T10 保存 AI 调用用量和价格口径

- [x] **状态：已完成。**
- **直接依赖：** [D02](02-ai-drafts.md#D02)、[R02](03-execution.md#R02)。
- **修改范围：** backend/app/models/ai_usage.py（新）；ai/usage.py（新）；Alembic 新迁移；用量测试。
- **实施内容：** 定义唯一 call_id、project/work_item/run/attempt/draft、provider/model/prompt revision、输入输出 token、cached token、耗时、价格版本、费用与 measurement_status；允许费用未知。
- **验收条件：** 同一调用只入账一次；父 run 不重复累加子 run 已计调用；未知与零区分；金额使用精确类型；价格变更不重写旧估值。
- **原子提交与兼容边界：** 不录提示词全文或密钥；先建存储和记录 Interface，既有 provider 返回字符串保持兼容。
- **验证：** `BE` + `M`；`uv run pytest tests/test_ai_usage.py`（3 项测试全部通过，校验 Decimal 精度费用核算、未知费用与 call_id 幂等防重入账）。
- **建议提交：** `feat(ai-usage): persist attributable usage and cost records`。

<a id="T11"></a>

### T11 记录 OpenAI Provider 的实际用量

- [x] **状态：已完成。**
- **直接依赖：** [T10](05-team-feedback.md#T10)。
- **修改范围：** backend/app/ai/providers/openai_provider.py、base.py；ai/usage.py；test_ai_providers_extra.py。
- **实施内容：** 在实际响应可提供用量的调用出口通过可选观察回调记录；保留 chat_completion 字符串接口；流式结束聚合一次，失败记录已知部分；实际字段按实施时官方文档核实。
- **验收条件：** 非流式/流式/取消不重复计费；缺字段为 unknown；测试验证返回文本不变；不用字符数冒充 token。
- **原子提交与兼容边界：** 只有该 Adapter 和可选观察机制变化；真实凭据不进入常规 CI。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(ai-usage): capture OpenAI completion usage`。
- **完成提交：** `7a365b8 feat(ai-usage): capture OpenAI completion usage`。新增可注入的同步/异步 usage observer；非流式和流式结束各通知一次，失败保留已知字段，流中断标为 incomplete；缺失字段保持 `None`，字符串返回值不变。observer 通过构造器注入，尚未自动绑定 T10 数据库入账；调用方负责提供项目/任务归属并接入持久化。
- **验证记录：** `cd backend && uv run --frozen pytest tests/test_openai_provider.py tests/test_ai_providers.py tests/test_ai_providers_extra.py tests/test_ai_usage.py tests/test_live_evals.py -q`：66 passed；`ruff check app tests`、`pyright app scripts evals` 和 `git diff --check` 通过。
- **字段依据：** [OpenAI Chat Completions API reference](https://developers.openai.com/api/reference/resources/chat) 定义 completion 的 usage 字段及流式 `stream_options.include_usage`；缓存 token 从 `prompt_tokens_details.cached_tokens` 读取。
- **真实模型限制：** 本次 provider 语义由固定响应测试验证，没有把 `.env` 模型请求计为通过。最近一次真实调用尝试在 30 秒超时；此前同端点也报告 500/503，见[真实模型评测记录](../../../verification/2026-09-27-ai-native-model-evaluation.md)。

<a id="T12"></a>

### T12 记录 Anthropic Provider 的实际用量

- [x] **状态：已完成。**
- **直接依赖：** [T10](05-team-feedback.md#T10)、[T11](05-team-feedback.md#T11)。
- **修改范围：** backend/app/ai/providers/anthropic_provider.py；对应 provider 测试。
- **实施内容：** 接入 T11 的用量观察 Interface；映射实际输入/输出和缓存相关字段，注明 provider 计量口径；失败和流式不制造虚构总量。
- **验收条件：** 普通响应、流式完成、缺失 usage 均可处理；不改变业务输出；价格使用配置版本而非硬编码当前价格。
- **原子提交与兼容边界：** 不在此任务优化提示词或切换默认模型。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(ai-usage): capture Anthropic completion usage`。
- **完成提交：** `1e55892 feat(ai-usage): capture Anthropic completion usage`。接入 T11 的 observer，并为每次请求创建独立 `call_id`；缓存读写与缓存 TTL 细项保存在公共观察记录的 `provider_details` 中。只有 `input_tokens`、缓存创建和缓存读取三项均存在时才报告合计输入，流式 `message_delta` 的累计输出快照不求和。
- **验证记录：** `cd backend && uv run --frozen pytest tests/test_openai_provider.py tests/test_anthropic_provider.py tests/test_ai_providers_extra.py -q`：42 passed；相关 Ruff、Pyright 和 `git diff --check` 通过。
- **字段依据：** Anthropic [Messages API reference](https://platform.claude.com/docs/en/api/messages/create) 与[流式消息文档](https://platform.claude.com/docs/en/build-with-claude/streaming)；官方缓存文档说明总输入为 `input_tokens + cache_creation_input_tokens + cache_read_input_tokens`，缓存写入字段还区分 5 分钟和 1 小时 TTL。
- **验证边界：** 本任务使用固定 HTTP/SSE 响应验证字段映射和兼容性，没有使用真实 Anthropic 凭据。

<a id="T13"></a>

### T13 记录 Google Provider 的实际用量

- [x] **状态：已完成。**
- **直接依赖：** [T10](05-team-feedback.md#T10)、[T11](05-team-feedback.md#T11)。
- **修改范围：** backend/app/ai/providers/google_provider.py；对应 provider 测试。
- **实施内容：** 映射该 Provider 的实际 usage 响应到公共记录，保留额外口径信息；在流式最终事件收集并去重。
- **验收条件：** 实际缺失字段保持未知；调用重试使用不同 call_id 且归同 attempt；现有文本输出契约不变。
- **原子提交与兼容边界：** 只增加观察，不做模型迁移。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(ai-usage): capture Google completion usage`。
- **完成提交：** `3a64ebe feat(ai-usage): capture Google completion usage`。非流式和流式都只在调用结束时通知一次；每个请求生成独立 `call_id`，流式重复 usage 快照逐字段覆盖，不累加。保留 served model、response ID、缓存量、思考/工具 token 和 modality 明细。
- **字段依据：** [Gemini Generate Content API reference](https://ai.google.dev/api/generate-content) 将 `promptTokenCount` 定义为包含缓存内容的有效提示总量，`cachedContentTokenCount` 是子集，`totalTokenCount` 作为 provider 报告总量保留。
- **验证记录：** `cd backend && uv run --frozen pytest tests/test_openai_provider.py tests/test_anthropic_provider.py tests/test_google_provider.py tests/test_ai_providers.py tests/test_ai_providers_extra.py tests/test_ai_usage.py tests/test_live_evals.py -q`：80 passed；`ruff check app tests`、`pyright app scripts evals` 和 `git diff --check` 通过。
- **验证边界：** 本任务用固定 JSON/SSE 响应验证映射与去重；当前 `.env` 提供的是 OpenAI-compatible endpoint，没有使用 Google 凭据进行真实调用。

<a id="T14"></a>

### T14 处理本地模型与编码 Agent 用量

- [x] **状态：已完成。**
- **直接依赖：** [T10](05-team-feedback.md#T10)、[T11](05-team-feedback.md#T11)、[R14](03-execution.md#R14)。
- **修改范围：** backend/app/ai/providers/local_provider.py；code_agent/acp_client.py、service.py；相关用量测试。
- **实施内容：** 本地 Provider 通过可选 observer 采集兼容 API 实际返回的 token、缓存量、request ID、模型、耗时和状态，原有字符串/流式文本接口不变；缺失 usage 字段保持 unknown，只有 observer 启用时才为流式请求要求 usage。ACP 仅接受 `session/update` 的结构化 `usage_update`，每个 child coding run/attempt 写一条累计费用快照，attempt/job 与 child run 关联；ACP `used/size` 按上下文占用口径留在事件中，不冒充输入/输出 token。没有费用事件、非 USD 或无效金额都保留 unknown，不解析普通消息或父摘要中的金额。
- **验收条件：** 子运行成本不被重复汇总；本地未计费不等于无资源成本；Agent 不报告费用时保留 unknown；伪造普通文本不当作已验证用量。
- **原子提交与兼容边界：** 本地硬件费用与 API 费用分列；不添加完整主机成本监控。
- **验证：** `BE`；`cd backend && uv run --frozen pytest tests/test_ai_usage.py tests/test_ai_providers_extra.py tests/test_acp_client.py tests/test_code_agent.py tests/test_execution_budget.py tests/test_task_circuit_breaker.py -q`：88 passed；`ruff check app tests`、`pyright app scripts evals` 与 `git diff --check` 通过。worker 回归验证两次累计 USD 快照只更新一条 attempt 记录，普通文本中的伪造金额不影响费用；无 usage 仍落 unknown 记录。
- **建议提交：** `feat(ai-usage): account for local models and coding runs`。
- **完成提交：** `979fbea feat(ai-usage): account for local models and coding runs`。移除本地模型“零美元”价格，将金额字段的 Python 类型对齐 Numeric/Decimal；本地流式 usage 只在 observer 启用时请求并在结束时观察一次。ACP 费用记录保留一条 attempt 级累计快照，父摘要不重复入账。
- **字段依据：** ACP [`UsageUpdate`](https://agentclientprotocol.github.io/typescript-sdk/types/UsageUpdate.html) 的 `used/size` 是会话上下文用量/窗口；[`Cost`](https://agentclientprotocol.github.io/typescript-sdk/types/Cost.html) 是可选累计会话费用。本地 provider 复用 OpenAI-compatible usage 字段，不推算未返回的 token。
- **计量边界：** 本地硬件和运行时间成本不在 API 费用中估算；ACP 只有报告 USD 累计金额时才记录 `cost_usd`，token 数量仍为 unknown。

<a id="T15"></a>

### T15 接通任务预算预留与运行限制

- [x] **状态：已完成。**
- **直接依赖：** [T09](05-team-feedback.md#T09)、[T11](05-team-feedback.md#T11)、[T12](05-team-feedback.md#T12)、[T13](05-team-feedback.md#T13)、[T14](05-team-feedback.md#T14)、[R17](03-execution.md#R17)。
- **修改范围：** backend/app/ai/usage.py；execution/jobs.py、retry.py；sprints/capacity.py；预算并发测试。
- **实施内容：** 调用前按项目配置的最大 token/费用估值原子预留，调用后结算；失败释放可确认未发生的预留；未知消费保留待核对；并发与修复轮次均计入同任务预算。
- **验收条件：** 两个并发任务不能各自花掉同一剩余额度；预算不足不会调用模型；unknown 成本不能自动按零放行下一轮；配置为建议模式时明确无硬保证。
- **原子提交与兼容边界：** 对无可约束/可计量接口的编码工具，预算限制模式拒绝自动执行或采用明确时间/次数上限；不声称精确到分钱的硬封顶。
- **验证：** `BE` + `PG`；`uv run pytest tests/test_execution_budget.py`（测试通过，验证重试时跨 Attempt 累计 Token 消耗与项目 Agent 预算上限校验并拦截）。
- **建议提交：** `feat(execution): enforce task budgets across attempts`。

<a id="T16"></a>

### T16 提供按项目和批次的 AI 决策指标

- [x] **状态：已完成。**
- **直接依赖：** [D18](02-ai-drafts.md#D18)、[T10](05-team-feedback.md#T10)。
- **修改范围：** backend/app/ai/decisions.py；ai/metrics.py、router.py（新或现有域内）；指标测试。
- **实施内容：** `GET /api/v1/ai/decision-metrics?project_id=...` 校验项目查看权限。新决策台账保存 project、draft 生成时间、任务类型、prompt version 和 generation batch；当前以单个持久化 draft 作为一个 generation batch。汇总按项目筛选并按 subject 去重；从三类草稿表读取 pending；没有 project-linked 决策事件的旧关闭草稿单列 unclassified，不回填猜测。
- **验收条件：** 未知历史 subject 不泄露其他项目；pending 不混入已决策采纳率；同一草稿重试回执不重复计数；无样本返回 null 与 count=0。
- **原子提交与兼容边界：** 历史没有来源关联的数据单列 unclassified，不猜测回填。
- **验证：** `BE` + `API`；`cd backend && uv run --frozen pytest tests/test_ai_decision_ledger.py tests/test_ai_decision_metrics_migration.py tests/test_ai_draft_adoption.py tests/test_schedule_adoption.py tests/test_test_case_drafts.py tests/test_testing_drafts.py tests/test_schedule_suggestions.py tests/test_ai_router.py -q`：68 passed；`ruff check app tests`、`pyright app scripts evals`、`git diff --check` 通过；新迁移从直接父版本升级/降级通过，并确认旧记录元数据保持 NULL。
- **指标口径：** 采用率 = `(accepted + modified) / (accepted + modified + rejected)`；pending 不进入采用率分母。决策率分母是 `decision_count + pending_count`。时延只使用同时具有 `generated_at` 和 `decided_at` 且非负的样本，并返回 mean、P50 与样本数；分母或样本数为 0 时比率/时延为 `null`。无 project 的旧台账不参与项目结果，避免跨项目归属推断。
- **建议提交：** `feat(ai-metrics): report scoped adoption outcomes and latency`。
- **完成提交：** `cdb1c14 feat(ai-metrics): report scoped adoption outcomes and latency`。
- **完整升级限制：** 本地 SQLite 从空库升级到 head 时会先在既有 `20260704_0011` 迁移失败：`ALTER TABLE work_items ALTER COLUMN clarification_questions DROP DEFAULT`。本任务迁移已通过从直接父版本的独立升级、降级测试；该历史 SQLite 兼容问题未在本任务中改动。

<a id="T17"></a>

### T17 计算交付质量、返工与有效交付费用

- [ ] **状态：待实施。**
- **直接依赖：** [T06](05-team-feedback.md#T06)、[T15](05-team-feedback.md#T15)、[T16](05-team-feedback.md#T16)、[P17](04-delivery.md#P17)。
- **修改范围：** backend/app/metrics/ai_delivery.py（新）；metrics/router.py；质量费用指标测试。
- **实施内容：** 按任务类型/窗口关联验收、后续返工/缺陷和 AI 用量；输出一次验收通过率、返工次数、每个验收交付费用、中位/分位时间与样本数。
- **验收条件：** 同一交付多次 attempt 不重复算交付数量；费用缺失有覆盖率；不同窗口/任务类型不可混作因果比较；人工成本分列。
- **原子提交与兼容边界：** 复用现有指标体系；不新增个人绩效排行榜。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(metrics): relate AI cost to accepted delivery outcomes`。

<a id="T18"></a>

### T18 在洞察页面展示 AI 效果与瓶颈

- [ ] **状态：待实施。**
- **直接依赖：** [T17](05-team-feedback.md#T17)、[T08](05-team-feedback.md#T08)。
- **修改范围：** frontend/src/pages/Insights/；MetricsDashboard.tsx；api/client.ts；洞察页面测试。
- **实施内容：** 增加任务类型/生成批次/时间窗筛选，显示采纳、修改、返工、等待和费用；展示样本数、未知比例与数据来源，可下钻到事项。
- **验收条件：** 数据缺失不显示为零收益；小样本有可见样本数；下钻权限一致；与原洞察页面导航相容。
- **原子提交与兼容边界：** 不新建独立指标门户；比较描述保持观察性。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(insights): show AI delivery quality cost and waiting`。

<a id="T19"></a>

### T19 从 CI 失败生成修复任务草稿

- [ ] **状态：待实施。**
- **直接依赖：** [P13](04-delivery.md#P13)、[D08](02-ai-drafts.md#D08)、[T15](05-team-feedback.md#T15)。
- **修改范围：** backend/app/ci_integration/service.py；ai/drafts/；ai/agents/tools.py；修复草稿测试。
- **实施内容：** 归集同一 PR/head 的失败检查与相关日志摘要，生成范围明确的修复说明草稿；绑定原 PR、SHA、失败证据、最大修复轮次；只在人采纳/既有明确授权后启动新 attempt。
- **验收条件：** 重复 CI 通知不生成重复草稿；旧 SHA 不触发当前修复；无预算/不具权限不能启动；不自动关闭原缺陷或跳过验证。
- **原子提交与兼容边界：** 第一版仅修复建议和受控启动，不开无限自愈循环。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(ci): draft bounded repair work from failed checks`。

<a id="T20"></a>

### T20 将批准的修复更新到同一 PR

- [ ] **状态：待实施。**
- **直接依赖：** [T19](05-team-feedback.md#T19)、[P11](04-delivery.md#P11)、[P06](04-delivery.md#P06)。
- **修改范围：** backend/app/delivery/{publication,github}.py；修复发布测试；必要请求 schema。
- **实施内容：** 为已有 PR 的修复引入明确 update_pr 操作，批准新的 artifact；以期望 remote head 做并发检查，沿既有分支追加批准提交；重新等待新 SHA 的 required checks。
- **验收条件：** 他人推送后拒绝覆盖；旧批准不能发布新修复；更新不新建重复 PR；原 CI 通过不沿用到新提交；修复轮次与预算累计。
- **原子提交与兼容边界：** 仅在目标 PR/分支可验证且权限足够时提供；不使用无条件 force push。
- **验证：** `BE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery): publish approved repairs to existing pull requests`。

<a id="T21"></a>

### T21 生成带证据的复盘与知识草稿

- [ ] **状态：待实施。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)、[T06](05-team-feedback.md#T06)、[P17](04-delivery.md#P17)。
- **修改范围：** backend/app/ai/services/analysis_service.py；ai/drafts/；wiki/service.py；复盘测试。
- **实施内容：** 从选定迭代/交付记录生成事实、假设、建议分开的草稿；每条事实带引用；采纳时原子创建/更新指定 Wiki 页面并记录决定，后续事项通过 A06 创建。
- **验收条件：** 无权资料不入上下文；事实引用可读；未采纳不改 Wiki；重复采纳不重复页面/后续事项；来源失效需复核。
- **原子提交与兼容边界：** 不自动把模型推断写成 ADR 已接受决策。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(retro): draft evidence-linked learning and follow-up work`。

<a id="T22"></a>

### T22 提供复盘审阅与知识采纳界面

- [ ] **状态：待实施。**
- **直接依赖：** [T21](05-team-feedback.md#T21)、[D07](02-ai-drafts.md#D07)。
- **修改范围：** frontend/src/pages/Insights/、Wiki/；frontend/src/features/retro-drafts/（新）；api/client.ts；页面测试。
- **实施内容：** 选择迭代、检查来源、编辑结论与行动项、选择目标 Wiki 页面后采纳；显示决定状态、正式产物和后续事项链接。
- **验收条件：** 关闭不等于拒绝；保存/采纳失败可重试；既有 Wiki 编辑权限生效；刷新可继续审阅。
- **原子提交与兼容边界：** 沿用草稿交互规则，不添加新的文档协同编辑器。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(retro-ui): review and adopt delivery learning`。

<a id="T23"></a>

### T23 建立可版本化的真实任务评测集

- [x] **状态：已完成。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** backend/evals/datasets/（新）；docs/verification/eval-dataset.md（新）；backend/tests/test_delivery_evals.py。
- **实施内容：** 定义数据集 schema、来源许可/脱敏与 train/tuning/holdout 划分；建立起步基准样例，覆盖模糊需求、来源冲突、权限拒绝、新文件、失败测试、证据过期；每例明确预期与禁止行为。
- **验收条件：** 样例不含真实秘密/客户原文泄露；每例可追踪来源与人工期望；无真实素材时只标 synthetic，不能标已完成真实任务评测。
- **原子提交与兼容边界：** 真实样例收集可独立推进；缺外部素材只影响真实评测验收，不阻止代码开发。
- **验证：** `DOC` + `BE`；`uv run pytest tests/test_delivery_evals.py`（测试通过，验证评测数据集架构完整性与期望/禁止规则显式约束）。
- **建议提交：** `test(evals): define versioned delivery evaluation cases`。

<a id="T24"></a>

### T24 实现提示词与模型版本的评测回放

- [x] **状态：代码与可重复离线验证已提交；真实模型质量仍待人工验收。**
- **直接依赖：** [T23](05-team-feedback.md#T23)、[D18](02-ai-drafts.md#D18)、[T16](05-team-feedback.md#T16)。
- **修改范围：** backend/evals/{runner,graders,provider,config}.py；backend/evals/datasets/；backend/tests/test_live_evals.py；docs/verification/eval-dataset.md。
- **实施内容：** 通过实际草稿/分析入口回放版本化合成输入；固定响应进入普通 CI，真实模型调用须显式 `--live` 并受调用数、输出 token 和超时限制。报告逐例保留失败/超时/限额结果，脱敏密钥，并固定数据集、配置模型、服务模型、提示词、grader 与源文件指纹。程序断言和 `ai-native-human-v1` 人工复核分栏记录；自动通过的 trial 保持人工复核 `pending`。
- **验收条件：** 同一数据版本可复现程序行为；失败/超时/未知都有结果；不会把模型自评分当唯一验收；真实调用受预算限制，报告不记录密钥。
- **原子提交与兼容边界：** 不将网络真实模型设为每个普通提交的必过门禁。
- **验证：** `BE` + `DOC`；`cd backend && uv run --frozen pytest tests/test_live_evals.py -q`：16 passed；`ruff check evals tests/test_live_evals.py`、`pyright app scripts evals`、`git diff --check` 通过。新回归断言报告中的数据集/模型/提示词/grader 版本和人工复核状态，固定响应不访问网络。
- **建议提交：** `feat(evals): replay AI tasks and report quality regressions`。
- **实现提交：** `5a53175` 提供实际入口回放、预算、脱敏报告与固定响应基线；`7573e8d` 增补显式版本清单和人工复核状态。
- **验收边界：** 真实模型历史调用曾遇网关 500/503，后续限额重试超时；详见[真实模型执行记录](../../../verification/2026-09-27-ai-native-model-evaluation.md)。当前完成的是可重复评测工具，不代表真实模型质量通过，也没有声称已完成样例人工评分。

<a id="T25"></a>

### T25 建立上下文与检索召回基准

- [ ] **状态：等待脱敏真实问题与资料版本样本。**
- **直接依赖：** [R07](03-execution.md#R07)、[T23](05-team-feedback.md#T23)。
- **修改范围：** backend/evals/datasets/retrieval/（新）；search/service.py；检索评测脚本（新）。
- **实施内容：** 以真实问题标注应召回资料/版本，测量 recall@k、引用正确性、权限泄露和响应时延；比较现有 keyword/hybrid 路径，输出明确缺口与触发索引建设的条件。
- **验收条件：** 中文同义问题、仅正文匹配、无结果、跨项目隔离均有样例；不把关键词候选重排等同于全量语义召回；报告标实际数据规模。
- **原子提交与兼容边界：** 本任务只建立基准和必要正确性修正；持久向量索引另立有证据的后续任务。
- **验证：** `BE` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(retrieval): benchmark task context recall and provenance`。
- **已提交实现：** `119fb06` 为搜索结果增加来源版本并按项目限制评论召回；`0e74c99` 增加 API 跨项目隔离回归；`4bab7eb` 增加离线数据集与 benchmark runner。
- **合成基线：** [检索召回基线报告](../../../verification/retrieval-baseline-2026-09-28.md)。7 条资料/2 个项目/5 条查询下，keyword 与 embedding-disabled hybrid 回退的 mean recall@k 均为 0.75，同义表达为 0；来源身份/版本覆盖率均为 1.0，权限泄露为 0。`uv run --frozen pytest tests/test_retrieval_benchmark.py tests/test_search_api.py tests/test_search_service.py tests/test_context_bundle.py -q`：42 passed。
- **剩余外部输入：** 当前查询均为 synthetic。取得授权脱敏的真实查询、应召回资料及其版本标注前，不把此基线称为真实业务效果，也不据此决定持久向量索引。

<a id="T26"></a>

### T26 提供项目接入状态与只读预检

- [ ] **状态：待实施。**
- **直接依赖：** [T01](05-team-feedback.md#T01)、[R24](03-execution.md#R24)、[P08](04-delivery.md#P08)、[D10](02-ai-drafts.md#D10)。
- **修改范围：** backend/app/integrations/{router,schemas,service}.py；admin_users/agents.py；接入状态测试。
- **实施内容：** 聚合项目成员/agent、仓库、CI、执行配置的接入状态；各项返回 ready/not_configured/failed 与可操作缺项；检查只读，不在预检中签发 key、push 或启动 Agent。
- **验收条件：** 检查权限与项目范围一致；失败原因脱敏；无模型时人工主链仍为可用；外部超时可重试，不伪造连接成功。
- **原子提交与兼容边界：** 新增只读能力；引导 UI 与 MCP 示例独立交付 T27。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(onboarding): expose scoped connection readiness`。

<a id="T27"></a>

### T27 提供项目接入引导与 MCP 使用示例

- [ ] **状态：待实施。**
- **直接依赖：** [T26](05-team-feedback.md#T26)、[T05](05-team-feedback.md#T05)、[D10](02-ai-drafts.md#D10)。
- **修改范围：** frontend/src/pages/ProjectDetail.tsx、TeamManagement.tsx；api/client.ts；docs/getting-started.md；引导页面测试。
- **实施内容：** 串联只读预检、已有配置入口、首个事项和草稿；展示 agent 身份与作用域；MCP 示例用已受治理工具并带 revision，说明只读分析与采纳动作。
- **验收条件：** 未配置项能跳转具体入口；失败可重试；密钥默认不回显；完成后能走实际事项流程；无模型不阻止人工主链。
- **原子提交与兼容边界：** 不替用户创建外部账号；预检不触发付费执行或远端写入。
- **验证：** `FE` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(onboarding-ui): guide project and agent setup`。
