# 意图、规约与可执行验收

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 7 项；实施状态见各任务卡及 [实施记录](execution-log.md)。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-I01](#an-i01) | P0 | 无 | 规约版本变化使旧验证失效 |
| [AN-I02](#an-i02) | P1 | [AN-I01](02-intent-specs.md#an-i01) | 提供受授权和版本约束的规约用例 |
| [AN-I03](#an-i03) | P1 | [AN-I02](02-intent-specs.md#an-i02) | 将 PO 澄清作为可恢复的审阅草稿 |
| [AN-I04](#an-i04) | P1 | [AN-I03](02-intent-specs.md#an-i03) | 在事项内完成意图澄清和范围确认 |
| [AN-I05](#an-i05) | P0 | [AN-F04](01-foundation-execution.md#an-f04)、[AN-R01](01-foundation-execution.md#an-r01)、[AN-I02](02-intent-specs.md#an-i02) | 执行消费固化且受授权约束的任务输入 |
| [AN-I06](#an-i06) | P1 | [AN-I01](02-intent-specs.md#an-i01)、[AN-I02](02-intent-specs.md#an-i02)、[AN-I05](02-intent-specs.md#an-i05)、[AN-R08](01-foundation-execution.md#an-r08)、[AN-R09](01-foundation-execution.md#an-r09) | 用真实执行回执验证规约 |
| [AN-I07](#an-i07) | P2 | [AN-I03](02-intent-specs.md#an-i03)、[AN-I06](02-intent-specs.md#an-i06) | 把 QA 骨架升级为已验证或明确未验证的测试草稿 |

<a id="an-i01"></a>

## AN-I01 规约版本变化使旧验证失效

- **优先级/差距**：P0；G03。状态：`verified`。
- **直接依赖**：无；可从当前基线开始。
- **建议提交**：`fix(specs): invalidate verification when assertions change`。
- **修改范围**：`backend/app/work_items/specs.py`；`backend/app/models/executable_spec.py`；`backend/alembic/versions/（新迁移）`；`backend/tests/test_executable_specs.py`。
- **实现与兼容**：以规范化 Given/When/Then/type/payload/验证方式形成 rule 内容版本或摘要；payload 用各 assertion_type 的严格 schema 校验。保留稳定 rule_id，但实质变化清除当前验证状态。旧无版本 passed 标为 legacy_unverified；未实现的自动验证类型明确 unsupported。
- **验收**：1）expected 200→500 后变 unverified；2）只调整无语义字段不凭空失效，输入规范化规则固定；3）缺少可执行 payload 不得标可自动通过；4）旧版数据安全升级，空规约集不算验收通过。
- **验证**：`BE`、`M`；test_executable_specs.py；有历史 passed 记录的迁移测试。
- **回退/停用**：旧规则只读兼容；不得回填假通过状态。

<a id="an-i02"></a>

## AN-I02 提供受授权和版本约束的规约用例

- **优先级/差距**：P1；G03。状态：`todo`。
- **直接依赖**：[AN-I01](02-intent-specs.md#an-i01)。
- **建议提交**：`feat(specs): expose governed versioned acceptance rules`。
- **修改范围**：`backend/app/work_items/specs.py`；`backend/app/work_items/router.py`；`backend/app/work_items/schemas.py`；`backend/mcp_server/tools/delivery_tools.py`；`backend/tests/test_executable_specs_api.py（新）`。
- **实现与兼容**：通过共同用例提供规约读取/替换/人工确认；传 expected_work_item_revision、规则集摘要和 operation_id。绑定事项更新与审计同事务；MCP brief 输出规则版本、payload、unsupported 原因，外部调用不能自报 automated passed。
- **验收**：1）跨项目/只读身份拒绝写入；2）并发编辑 409且不留下半个规则集；3）HTTP/MCP 返回相同版本，旧字符串验收保留可读；4）重复采纳不重复创建 rule。
- **验证**：`BE`、`API`、`PG`；新增规约 API/MCP 入口契约测试；test_executable_specs.py；并发替换规则集。
- **回退/停用**：关闭新写入入口，保留旧文本展示及新规则历史。

<a id="an-i03"></a>

## AN-I03 将 PO 澄清作为可恢复的审阅草稿

- **优先级/差距**：P1；G03。状态：`todo`。
- **直接依赖**：[AN-I02](02-intent-specs.md#an-i02)。
- **建议提交**：`feat(intake): persist reviewable clarification and spec drafts`。
- **修改范围**：`backend/app/ai/agents/po_agent.py`；`backend/app/work_items/intake_draft.py`；`backend/app/ai/drafts/`；`backend/app/models/ai_draft.py`；`backend/app/work_items/router.py`。
- **实现与兼容**：复用 AIDraft 保存意图、澄清问题、答案、范围/非目标、规则提案和来源 revision；采纳在同事务更新 brief/规约/决定回执。模型失败显示降级草稿，未解决的关键问题阻止委托执行但不阻止保存想法。
- **验收**：1）刷新后问题/答案/编辑版本仍在；2）只采纳已审阅版本，源事项变化时拒绝过期采纳；3）启发式模板明确标 heuristic；4）PO 不直接批准运行或写入 passed。
- **验证**：`BE`、`API`、`M`；test_po_agent.py；新增 PO 草稿生成/编辑/采纳/过期测试，M 仅发生持久 schema 变化时执行。
- **回退/停用**：停用 PO 入口，保留草稿和手工 brief 编辑。

<a id="an-i04"></a>

## AN-I04 在事项内完成意图澄清和范围确认

- **优先级/差距**：P1；G03、G08。状态：`verified`（代码与自动化；未做 LIVE 验收）。
- **直接依赖**：[AN-I03](02-intent-specs.md#an-i03)。
- **建议提交**：`feat(work-items): review intent and acceptance before delegation`。
- **修改范围**：`backend/app/ai/drafts/schemas.py`；`backend/tests/test_work_item_intake.py`；`frontend/src/pages/WorkItems.tsx`；`frontend/src/features/work-item-brief/`；`frontend/src/api/client.ts`；生成 API 类型；前端 API/WorkItemBrief 测试。
- **实现与兼容**：将意图输入、澄清回答、规则预览/修改/采纳放在同一事项流程；展示来源/版本/降级和缺少的执行条件。保留普通人工创建/编辑，明确确认后才可委托；不新增独立聊天主页。
- **验收**：1）用户无需 API 手工操作即可形成受管 brief；2）未答关键问题显示具体阻塞；3）409 保留本地编辑并支持重新基于新版本确认；4）刷新能继续未完成草稿。
- **验证**：`FE`、`API`；前端 135 tests passed；后端 Intake/Agent/CodeAgent 相关定向集合 139 passed；lint、typecheck、build、OpenAPI 类型生成、Ruff、Pyright 与 diff 检查通过。未运行全量后端或 LIVE 验收，详情见实施记录。
- **回退/停用**：关闭澄清增强入口，继续手工 brief，不删除草稿。

<a id="an-i05"></a>

## AN-I05 执行消费固化且受授权约束的任务输入

- **优先级/差距**：P0；G03、G04。状态：`verified`（代码与自动化；未做生产 LIVE 验收）。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)、[AN-R01](01-foundation-execution.md#an-r01)、[AN-I02](02-intent-specs.md#an-i02)。
- **建议提交**：`feat(execution): bind runs to authorized immutable task inputs`。
- **修改范围**：`backend/app/ai/context_bundle.py`；`backend/app/ai/agents/router.py`；`backend/app/ai/agents/service.py`；`backend/app/code_agent/service.py`；`backend/app/core/execution_context.py`；`backend/app/models/agent_run.py`；`backend/tests/test_context_bundle.py`；`backend/tests/test_execution_context.py`；`backend/tests/test_worker_dispatch.py`；`backend/tests/test_code_agent.py`；`backend/tests/postgres/test_i05_context_authorization.py`。
- **实现与兼容**：受管执行入口用事项版本、规约摘要、仓库基线、执行约束、允许动作、预算和来源组成不可变 ContextBundle，run 引用 input_version/bundle_id。保存发起身份/API key scope 上限；worker 使用时与当前权限求交，执行工具前再次校验。读取 Wiki、仓库和测试运行材料前，分别应用现有 `projects:view`、`repositories:view`、`testing:view` 授权及项目/key scope；被拒资源在查询前跳过。文本指令不能改变执行权限。
- **验收**：1）旧 run 重试不能偷偷读取新 brief；编辑需新 run；2）用户同时有多个项目但 key 只允许一个时不跨项目取资料；3）审批等待期间撤权后不能产生新副作用；4）repo/文本要求泄密或扩大动作时服务端仍拒绝；5）直接 API/MCP 委托与 UI 规则一致。
- **验证**：`BE`、`API`、`M`、`PG`；`ai_native_i05` 固定集合 14 passed、无 PG URL 时 1 skipped；同集合显式 PostgreSQL URL 下 14 passed；另外 API/worker/CodeAgent/MCP 权限定向集合 149 passed。包含创建/重试复用快照、工具副作用前 key scope 复权、审批等待时撤权、跨项目检索范围求交，以及 Wiki/仓库/测试运行资源拒绝时不查询对应表。Ruff、Pyright（0 errors/0 warnings）和 diff 检查通过。没有 MCP 直接创建 AgentRun 的工具，因此未声称该不存在入口的端到端运行验收；生产部署与真实模型 LIVE 未验收。
- **回退/停用**：停止新的受管执行；保留存量快照，不能降级成无限制自由 goal。

<a id="an-i06"></a>

## AN-I06 用真实执行回执验证规约

- **优先级/差距**：P1；G03、G07。状态：`todo`。
- **直接依赖**：[AN-I01](02-intent-specs.md#an-i01)、[AN-I02](02-intent-specs.md#an-i02)、[AN-I05](02-intent-specs.md#an-i05)、[AN-R08](01-foundation-execution.md#an-r08)、[AN-R09](01-foundation-execution.md#an-r09)。
- **建议提交**：`feat(specs): verify rules from version-bound execution receipts`。
- **修改范围**：`backend/app/work_items/specs.py`；`backend/app/models/spec_verification.py（新）`；`backend/app/code_agent/verification.py（新）`；`backend/app/delivery/artifacts.py`；`backend/alembic/versions/（新迁移）`。
- **实现与兼容**：首先实现首个仓库使用的 unit_test 检查 Adapter：命令来自可信项目配置而非任意模型 shell 字符串；绑定 rule_version、run/attempt、完整 head/tree、配置版本、exit_code、测试数量/skip 和输出产物。api_contract/regex 尚无可信 runner 时返回 unsupported，manual 保留独立授权签名。
- **验收**：1）真实失败、全 skip、零测试、基础设施错误均不算 passed；2）旧 SHA/规则版本回执不可给新版本背书；3）只有受管 runner 回执可写 automated result，外部布尔值被拒；4）人工验证有验证者和理由，和自动验证可区分。
- **验证**：`BE`、`M`、`EXEC`；新增 spec_verification runner 集成测试：通过/失败/skip/超时/陈旧规则；隔离仓库实际执行测试。
- **回退/停用**：停用自动验证，规则回到未验证并可人工评估；保留所有历史回执。

<a id="an-i07"></a>

## AN-I07 把 QA 骨架升级为已验证或明确未验证的测试草稿

- **优先级/差距**：P2；G03。状态：`todo`。
- **直接依赖**：[AN-I03](02-intent-specs.md#an-i03)、[AN-I06](02-intent-specs.md#an-i06)。
- **建议提交**：`feat(qa): validate generated tests against base and head revisions`。
- **修改范围**：`backend/app/ai/agents/qa_agent.py`；`backend/app/testing/service.py`；`backend/app/ai/drafts/`；`backend/tests/test_qa_agent.py`。
- **实现与兼容**：使用真实代码 Interface 与规约生成测试草稿，复用草稿编辑/采纳；在隔离的 base/head 两份工作区运行，区分目标断言失败与导入/基础设施错误。不能依据调用者布尔值授予 red_green_verified。
- **验收**：1）骨架、NotImplemented、skip 仅为待完善；2）验证过的测试能在 base 因目标行为失败，在 head 通过；3）改变提示词不自动改已采纳测试；4）生成边界测试与具体规则可回溯。
- **验证**：`BE`、`EXEC`；test_qa_agent.py；真实小仓库 red/green、全 skip 与错误模块导入用例。
- **回退/停用**：关闭合成或 red-green 自动执行，保留人工测试编辑和草稿。
