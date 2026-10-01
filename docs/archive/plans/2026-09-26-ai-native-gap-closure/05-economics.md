# 用量、预算与效果

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 7 项；AN-C01 与 AN-C02 已完成自动化门槛，AN-C03 至 AN-C07 待实施。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-C01](#an-c01) | P0 | [AN-F04](01-foundation-execution.md#an-f04) | 记录非流式模型调用的可归因用量 |
| [AN-C02](#an-c02) | P1 | [AN-C01](05-economics.md#an-c01) | 记录流式调用的最终或未知用量 |
| [AN-C03](#an-c03) | P1 | [AN-C01](05-economics.md#an-c01)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-R09](01-foundation-execution.md#an-r09) | 归集外部编码 Agent 的实际使用量 |
| [AN-C04](#an-c04) | P0 | [AN-C01](05-economics.md#an-c01)、[AN-C02](05-economics.md#an-c02)、[AN-C03](05-economics.md#an-c03)、[AN-R04](01-foundation-execution.md#an-r04)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-I05](02-intent-specs.md#an-i05) | 在实际执行前预留预算并可靠熔断 |
| [AN-C05](#an-c05) | P1 | [AN-D10](03-delivery.md#an-d10)、[AN-F04](01-foundation-execution.md#an-f04)、[AN-D12](03-delivery.md#an-d12) | 以交付事实重新定义效能指标 |
| [AN-C06](#an-c06) | P1 | [AN-C01](05-economics.md#an-c01)、[AN-C02](05-economics.md#an-c02)、[AN-C03](05-economics.md#an-c03)、[AN-C05](05-economics.md#an-c05) | 提供可核对的事项费用与结果聚合 |
| [AN-C07](#an-c07) | P1 | [AN-C05](05-economics.md#an-c05)、[AN-C06](05-economics.md#an-c06) | 展示真实成本和人工介入口径 |

<a id="an-c01"></a>

## AN-C01 记录非流式模型调用的可归因用量

- **优先级/差距**：P0；G09。状态：`verified`（代码和自动化门槛；未做生产 LIVE）。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)。
- **建议提交**：`feat(ai-usage): record attributable non-streaming model calls`。
- **修改范围**：`backend/app/ai/providers/base.py`；`backend/app/ai/providers/`；`backend/app/ai/usage.py`；`backend/app/ai/service.py`；`backend/app/ai/agents/service.py`；`backend/app/approvals/resume.py`；`backend/app/work_items/router.py`；`backend/app/work_items/intake_draft.py`；`backend/app/models/ai_usage.py`；`backend/app/ai/pricing.py`；`backend/app/execution/circuit_breaker.py`；`backend/app/execution/retry.py`；迁移 `20260928_0008`。
- **实现与兼容**：在 Provider seam 增加带 metadata 的结果/观察回调，保留文本调用兼容；现有所有非流式调用经同一计量用例记录 call_id、work_item/run/job/attempt/draft、provider/model/prompt 版本、tokens、latency、价格版本。Decimal 计价，缓存计价仅依可信 provider 语义，无价格为 unpriced。计量持久写入独立于业务采纳事务，不随采纳失败回滚。
- **验收**：1）生产路径 Provider 响应后新 session 可见 usage；2）失败/超时记录状态但不伪造零 usage；3）同 call_id 并发记账不重复，异归因拒绝；4）旧调用无项目归因明确 unallocated 而非强挂项目；5）未知价格不作为免费；6）业务事务回滚后已发生的模型消费仍可查询。
- **验证**：`BE`、`M`、`PG`；test_ai_usage.py；各 provider 测试覆盖真实响应形状的本地替身；新增 service→provider→ledger 集成测试。
- **回退/停用**：保留原文本 Interface；关闭费用展示而不清账本，缺数显示 unknown。
- **实现提交**：`ce63e5fc546fc3473b9cb60120dff49e586daeea`；证据见 [执行日志](execution-log.md#2026-09-28-an-c01-非流式模型调用可归因计量)。

<a id="an-c02"></a>

## AN-C02 记录流式调用的最终或未知用量

- **优先级/差距**：P1；G09。状态：`verified`（代码和自动化门槛；未做生产 LIVE）。
- **直接依赖**：[AN-C01](05-economics.md#an-c01)。
- **建议提交**：`feat(ai-usage): account for streaming and interrupted responses`。
- **修改范围**：`backend/app/ai/providers/`；`backend/app/ai/usage.py`；`backend/app/ai/agents/runtime.py`；`backend/tests/test_openai_provider.py`。
- **实现与兼容**：将 streaming 最终 usage、缓存统计、截断和取消事件接到计量用例；不同 provider 无 usage 时保留 unavailable/estimated 明细，不把文本长度估算标为 measured。流式结果保持现有文本消费兼容。
- **验收**：1）流正常结束记账一次；2）网络中断/客户端取消不漏掉已报告用量；3）重连不重复入账，未返回 usage 明确未知；4）模型输出与费用元数据不会混入用户文本。
- **验证**：`BE`；各 Provider streaming 固定协议片段测试；新增流中断、取消与重复 usage 回执测试。
- **回退/停用**：可禁用实时成本展示，保留最终/未知记录；不得显示零成本。
- **实现提交**：`fb7b18474af4e128991751c32c6a3452091f951c`；证据见 [执行日志](execution-log.md#2026-09-28-an-c02-流式模型最终与中断用量)。

<a id="an-c03"></a>

## AN-C03 归集外部编码 Agent 的实际使用量

- **优先级/差距**：P1；G09。状态：`todo`。
- **直接依赖**：[AN-C01](05-economics.md#an-c01)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-R09](01-foundation-execution.md#an-r09)。
- **建议提交**：`feat(ai-usage): attribute external coding usage without double counting`。
- **修改范围**：`backend/app/code_agent/acp_client.py`；`backend/app/code_agent/service.py`；`backend/app/ai/usage.py`；`deploy/sandbox/模型代理计量接口`。
- **实现与兼容**：从首款 ACP 明确 usage 事件或可信模型代理回执归集 coding run/attempt 费用；区分自报、代理实测和未知，不能同一请求既计 ACP 又计代理。未知 usage 的 Agent 用并发/时长/请求上限兜底，并显式不承诺精确费用硬限。
- **验收**：1）父业务 run 与子 coding run 费用汇总不重计；2）工具内模型调用能追溯至原 work item；3）无 usage 不显示为 0；4）无长期模型密钥进入容器或计量 payload。
- **验证**：`BE`、`EXEC`；首款 ACP 协议替身与代理 usage 测试；实际 Agent 计量对账见 L01。
- **回退/停用**：关闭具体来源计量时置 unknown，保留代理/墙钟上限与人工告警。

<a id="an-c04"></a>

## AN-C04 在实际执行前预留预算并可靠熔断

- **优先级/差距**：P0；G09。状态：`todo`。
- **直接依赖**：[AN-C01](05-economics.md#an-c01)、[AN-C02](05-economics.md#an-c02)、[AN-C03](05-economics.md#an-c03)、[AN-R04](01-foundation-execution.md#an-r04)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-I05](02-intent-specs.md#an-i05)。
- **建议提交**：`feat(budgets): reserve spend before calls and persist circuit breaks`。
- **修改范围**：`backend/app/execution/circuit_breaker.py`；`backend/app/execution/retry.py`；`backend/app/ai/usage.py`；`backend/app/ai/agents/runtime.py`；`backend/app/models/execution_budget.py（新）`；`backend/alembic/versions/（新迁移）`。
- **实现与兼容**：任务与项目预算独立建模；模型/付费工具执行前原子预留上界、完成后结算，跨 attempt 累加。按 F04 关联查询而非 job_id 充 run_id。未知价格/费用无可证明上界时暂停或使用显式允许的其他硬限政策；预算耗尽状态先提交再返回拒绝，不因 HTTPException 回滚。
- **验收**：1）首次 attempt 中循环同样受限；2）并发预留总额不超可用预算；3）取消/异常不释放已真实消费，过期预留先对账；4）HTTP 返回 429 后新 session 仍见冻结及原因；5）重试不能换 run 绕过同一委托预算，追加预算需授权审计。
- **验证**：`BE`、`API`、`M`、`PG`；test_task_circuit_breaker.py；test_execution_budget.py；真实双事务预留/结算、API异常提交、未知 usage 测试。
- **回退/停用**：停新付费调用、保留人工接管；不能以关闭熔断恢复自动执行。

<a id="an-c05"></a>

## AN-C05 以交付事实重新定义效能指标

- **优先级/差距**：P1；G09。状态：`todo`。
- **直接依赖**：[AN-D10](03-delivery.md#an-d10)、[AN-F04](01-foundation-execution.md#an-f04)、[AN-D12](03-delivery.md#an-d12)。
- **建议提交**：`fix(metrics): calculate efficiency from accepted delivery outcomes`。
- **修改范围**：`backend/app/metrics/ai_efficiency.py`；`backend/app/metrics/flow_stages.py`；`backend/app/metrics/router.py`；`backend/tests/test_ai_efficiency_metrics.py`。
- **实现与兼容**：指标版本化：自主验收率=无人工实质重做的受管验收成功/已进入执行且结果已知任务，强制人工审批不扣分；首遍通过使用首次完整门禁结果，包含失败任务。通过 lineage 关联审批等待，时间区间求并集并截断观察窗口；unknown/pending/sample_size 分列。使用结构化介入事件与产物来源；缺少完整覆盖时自主性记 unknown，不能从未见人工记录推断没有人工重做。
- **验收**：1）改变事项标题/负责人不被当作代码重写；2）run 自报 completed 无验收回执不计成功；3）失败不从首遍分母消失；4）重叠审批等待不双计，比例不超过 1；5）零样本显示 unavailable/样本0，历史口径可区分；6）未覆盖人工编辑来源的样本记 unknown，不自动进入自主分子。
- **验证**：`BE`、`API`；test_ai_efficiency_metrics.py；test_flow_stages_metrics.py；真实主链数据驱动聚合测试。
- **回退/停用**：保留旧指标 version 字段供历史比较；默认展示明确已验证的新口径。

<a id="an-c06"></a>

## AN-C06 提供可核对的事项费用与结果聚合

- **优先级/差距**：P1；G09。状态：`todo`。
- **直接依赖**：[AN-C01](05-economics.md#an-c01)、[AN-C02](05-economics.md#an-c02)、[AN-C03](05-economics.md#an-c03)、[AN-C05](05-economics.md#an-c05)。
- **建议提交**：`feat(analytics): expose attributable task cost and evidence coverage`。
- **修改范围**：`backend/app/metrics/router.py`；`backend/app/metrics/ai_costs.py（新）`；`backend/app/metrics/schemas.py（新）`；`backend/app/ai/pricing.py`。
- **实现与兼容**：按 work item 汇总父子 run/attempt/draft 费用、token、失败成本和已测覆盖率；返回价格版本、币种、时间窗、分页与明细追溯。每成功任务成本分子包含窗口内失败开销，分母为明确验收样本；人工成本无采集时只提供待填数据，不能估算 ROI。
- **验收**：1）台账总额与明细/汇总可对平；2）未知成本不会被 sum 当0隐去；3）重试/子 Agent 不重计；4）跨项目请求被拒；5）没有成功样本时单位成本为 null。
- **验证**：`BE`、`API`；新增 ai_costs 口径、分页、授权与明细对账测试。
- **回退/停用**：关闭新聚合，不改原始台账；保留历史价格版本。

<a id="an-c07"></a>

## AN-C07 展示真实成本和人工介入口径

- **优先级/差距**：P1；G08、G09。状态：`todo`。
- **直接依赖**：[AN-C05](05-economics.md#an-c05)、[AN-C06](05-economics.md#an-c06)。
- **建议提交**：`feat(analytics-ui): show measured costs and qualified delivery metrics`。
- **修改范围**：`frontend/src/pages/Metrics/AIEfficiencyDashboard.tsx`；`frontend/src/api/client.ts`；`frontend/src/__tests__/pages/AIEfficiencyDashboard.test.tsx`。
- **实现与兼容**：将“算力投入对照”的自主率替换为实际费用/分项/已测覆盖率与每成功任务成本；自主率/首遍显示样本和口径版本，支持跳到任务明细。缺少人工时间或对照基线时不显示投资回报率，不用 1-自主率推断人工重写。
- **验收**：1）费用来自新 API 且与明细一致；2）unknown、0、无样本有不同显示；3）窗口/项目快速切换不显示迟到的旧数据；4）失败/重试成本和人工接管可解释。
- **验证**：`FE`；AIEfficiencyDashboard.test.tsx：未知费用、零样本、失败样本、窗口切换、明细导航。
- **回退/停用**：关闭费用卡片保留旧指标但标明口径，不能恢复虚构 ROI 文案。
