# AI 草稿、采纳与业务接线

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 20 项，全部为待实施；执行前阅读总览中的提交规则与验证标记。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

<a id="D01"></a>

### D01 统一测试草稿的来源与访问权限

- [x] **状态：已提交。**
- **直接依赖：** [A04](01-foundation.md#A04)、[A05](01-foundation.md#A05)。
- **修改范围：** backend/app/testing/service.py、router.py；tests/test_test_case_drafts.py、test_source_access_isolation.py。
- **实施内容：** 把草稿列表、详情、生成、采纳、拒绝的权限移入用例；按来源真实项目解析；未指定 project 的列表也必须过滤；禁止无权限来源进入提示词。
- **验收条件：** 无权限来源不会触发模型调用；跨项目 requirement/work_item 组合拒绝；列表和单项可见性一致；旧合法调用仍可用。
- **原子提交与兼容边界：** 先修权限，不改变草稿数据格式。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(drafts): enforce source and project access consistently`。

<a id="D02"></a>

### D02 为测试草稿增加版本和采纳回执

- [x] **状态：已提交。**
- **直接依赖：** [D01](02-ai-drafts.md#D01)。
- **修改范围：** backend/app/models/test_case_draft.py；models/draft_adoption.py（新）；models/__init__.py；Alembic 新迁移；testing/schemas.py。
- **实施内容：** 添加 revision、稳定条目 ID、original_payload、来源版本/哈希、生成模式/模型/提示词版本；增加采纳回执，唯一约束草稿与操作标识，保存请求哈希和正式记录 ID。
- **验收条件：** 旧草稿可读；无法恢复的历史元数据标 unknown；升级后 schema 无漂移；同一操作标识不同请求不能复用结果。
- **原子提交与兼容边界：** 模型与迁移同提交；旧 accepted 字段保留；新增字段有兼容默认值，暂不改变无 body 采纳行为。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(drafts): version test drafts and persist adoption receipts`。

<a id="D03"></a>

### D03 原子采纳或拒绝并写入决策台账

- [x] **状态：已提交。**
- **直接依赖：** [D02](02-ai-drafts.md#D02)、[A26](01-foundation.md#A26)。
- **修改范围：** backend/app/testing/service.py、router.py；backend/app/ai/decisions.py；test_test_case_drafts.py、test_ai_decision_ledger.py。
- **实施内容：** CAS 将未处理草稿变为已处理；在同事务创建用例、写回执和 AIDecisionEvent；显式传决定人；新请求可携带操作 ID/expected_revision；旧无 body 请求维持既有重复处理 409。
- **验收条件：** 两个独立事务并发采纳只创建一组用例；相同新幂等请求返回原回执；不同内容同键拒绝；拒绝与采纳竞态只有一个成功；台账失败全回滚。
- **原子提交与兼容边界：** 不静默改变旧客户端的重复请求语义；不把批准者替换为生成者。
- **验证：** `BE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(drafts): make adoption and decision logging atomic`。

<a id="D04"></a>

### D04 允许持久化编辑测试草稿

- [x] **状态：已提交。**
- **直接依赖：** [D02](02-ai-drafts.md#D02)、[D03](02-ai-drafts.md#D03)。
- **修改范围：** backend/app/testing/{schemas,service,router}.py；相关草稿测试。
- **实施内容：** 新增编辑用例和 HTTP 路径，使用 expected_revision；规范化条目字段，保留稳定条目 ID 与 original_payload；已决策草稿不可修改，重新生成产生新草稿。
- **验收条件：** 刷新后编辑仍在；过期编辑返回 409；已采纳草稿不能被覆盖；无效条目明确报错，不静默截断或丢弃。
- **原子提交与兼容边界：** 增量接口；旧草稿展示字段仍有效。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(drafts): save versioned test case draft edits`。

<a id="D05"></a>

### D05 支持选择条目采纳与修改后采纳归因

- [x] **状态：已提交。**
- **直接依赖：** [D04](02-ai-drafts.md#D04)。
- **修改范围：** backend/app/testing/{schemas,service}.py；backend/app/ai/decisions.py；草稿并发测试。
- **实施内容：** 采纳请求引用条目 ID 和当前版本；校验非空、无重复、均属于草稿；确定选中集合后一次性关闭草稿；选择减少或内容改变记 modified，回执记录选中/未选中条目。
- **验收条件：** 不会采纳其他草稿条目；合法选择只创建目标用例；同一草稿不会分批造成重复；来源已变时要求明确复核当前版本。
- **原子提交与兼容边界：** 一次采纳决定关闭整份草稿，未选条目保留可追溯；未来分批采纳属于独立需求。
- **验证：** `BE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(drafts): adopt selected reviewed test cases`。

<a id="D06"></a>

### D06 在测试页面恢复未处理草稿

- [x] **状态：已提交。**
- **直接依赖：** [D03](02-ai-drafts.md#D03)。
- **修改范围：** frontend/src/pages/TestCases.tsx；frontend/src/api/client.ts；frontend/src/__tests__/pages/TestCases.test.tsx（新）。
- **实施内容：** 展示按项目筛选的未处理草稿；通过 draft_id 深链接打开；加载持久草稿；关闭弹窗不等于拒绝；失败拒绝保留草稿和错误。
- **验收条件：** 刷新或重新进入能继续审阅；项目切换不会混入旧草稿；关闭不写决策；拒绝失败不显示成功。
- **原子提交与兼容边界：** 保留原生成入口和测试用例列表。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(testing): restore pending AI drafts for review`。

<a id="D07"></a>

### D07 提供编辑、选择、采纳的完整交互

- [x] **状态：已提交。**
- **直接依赖：** [D05](02-ai-drafts.md#D05)、[D06](02-ai-drafts.md#D06)。
- **修改范围：** frontend/src/pages/TestCases.tsx；frontend/src/features/test-drafts/（新，限本用例）；api/client.ts；TestCases 页面测试。
- **实施内容：** 编辑条目、勾选采纳范围、输入拒绝原因；发送 draft revision 和稳定请求 ID；区分保存、采纳、冲突、重试；成功后跳转或高亮生成用例。
- **验收条件：** 双击/网络重试不重复创建；409 提供重新加载；保存失败不丢编辑内容；状态仅以后端回执更新。
- **原子提交与兼容边界：** 按具体用例提取状态 Module，不增加通用表单框架。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(testing): review edit and adopt selected AI cases`。

<a id="D08"></a>

### D08 建立第二类草稿的共享采纳基础

- [x] **状态：已提交。**
- **直接依赖：** [D03](02-ai-drafts.md#D03)。
- **修改范围：** backend/app/models/ai_draft.py（新）；app/ai/drafts/{schemas,adoption}.py（新）；models/__init__.py；Alembic 新迁移；tests/test_ai_draft_adoption.py（新）。
- **实施内容：** 引入支持 Intake/排期/SDLC 等类型的持久草稿记录：project、kind、payload schema version、revision、source refs、generation metadata、决定状态；复用回执和决策规则，具体类型负责创建正式记录。
- **验收条件：** 类型载荷严格验证；仅一次决定；正式写入+台账+回执同事务；未知类型拒绝；无跨项目的任意 subject 引用查询。
- **原子提交与兼容边界：** TestCaseDraft 不强制迁表；只提取 D03 已证实会复用的采纳行为，禁止万能 CRUD 动作载荷。
- **验证：** `BE` + `M`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(drafts): share transactional adoption for typed AI drafts`。

<a id="D09"></a>

### D09 将 Intake 预览保存为可采纳草稿

- [x] **状态：已提交。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)、[A06](01-foundation.md#A06)。
- **修改范围：** backend/app/work_items/intake.py、router.py、schemas.py；backend/app/ai/drafts/；tests/test_work_item_intake.py。
- **实施内容：** 新增持久预览和采纳路径；草稿保存原文/出处和候选条目，采纳直接使用已审阅版本；共享创建用例同事务写 WorkItem 和 IntakeSource，不再次调用模型。
- **验收条件：** 预览不创建正式事项；用户编辑被准确采纳；来源关联可追踪；重复采纳不重复创建；原文不会因重新生成丢失。
- **原子提交与兼容边界：** 暂保留旧 /intake 和导入协议；新前端通过新路径启用，待 D18 统一旧入口。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(intake): persist and adopt reviewed intake drafts`。

<a id="D10"></a>

### D10 事项池接入持久 Intake 审阅

- [x] **状态：已提交。**
- **直接依赖：** [D09](02-ai-drafts.md#D09)。
- **修改范围：** frontend/src/pages/WorkItems.tsx；frontend/src/api/client.ts；WorkItems 页面测试。
- **实施内容：** 替换内部一键生成并写入为预览、编辑、采纳；可回到待处理草稿；示出原文出处、降级模式和待澄清问题。
- **验收条件：** 用户选择/编辑的版本与创建结果一致；刷新可继续；无模型时模板/失败状态明确；手动创建事项继续可用。
- **原子提交与兼容边界：** 只替换内置 AI Intake 交互，不强制所有手工事项走草稿。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(intake): review AI suggestions before creating work items`。

<a id="D11"></a>

### D11 持久化 AI 排期建议及输入版本

- [x] **状态：已提交。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)。
- **修改范围：** backend/app/ai/services/sprint_intelligence_service.py；models/ai_schedule.py；sprints/schemas.py、router.py；必要 Alembic 迁移。
- **实施内容：** 基于现有 AIScheduleSuggestion 接通生成与查询；保存目标 sprint、候选事项版本、候选执行者和建议理由；使用共享草稿采纳元数据或明确关联，不创建重复建议实体。
- **验收条件：** 生成不会改变迭代；无项目权限的候选不会进模型；保留风险/警告；无法验证的模型分配结果标为需修正。
- **原子提交与兼容边界：** 沿用现有建议载荷结构；不在此任务实现自动排期。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(scheduling): persist reviewable schedule suggestions`。

<a id="D12"></a>

### D12 按已审阅建议原子应用排期

- [ ] **状态：待实施。**
- **直接依赖：** [D11](02-ai-drafts.md#D11)、[A07](01-foundation.md#A07)。
- **修改范围：** backend/app/sprints/assignments.py（新）、router.py、schemas.py；backend/app/ai/decisions.py；tests/test_schedule_adoption.py（新）。
- **实施内容：** 集中 SprintItem 指派/关联规则，校验目标迭代项目、事项版本、人类/agent 成员和重复条目；按确定的建议版本原子应用；写采纳回执与台账。
- **验收条件：** 无权执行者/跨项目/过期输入使整份建议不生效；agent 可执行而 owner 不被替换；重复采纳不重复 SprintItem。
- **原子提交与兼容边界：** 保留现有人工指派接口并迁入同一用例；容量建议与自动拉动暂不加入。
- **验证：** `BE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(scheduling): atomically adopt reviewed assignments`。

<a id="D13"></a>

### D13 在计划页面审阅和采纳排期

- [x] **状态：已完成。**
- **直接依赖：** [D12](02-ai-drafts.md#D12)。
- **修改范围：** frontend/src/pages/Sprints.tsx；frontend/src/api/client.ts；Sprints 页面测试（新）。
- **实施内容：** 提供建议预览、编辑执行者、风险解释、采纳与拒绝；发送输入版本；显示 human/agent 类型。
- **验收条件：** 采纳前迭代列表不变化；失败不显示已排期；过期建议能够刷新；修改后采纳进入 modified 统计。
- **原子提交与兼容边界：** 沿用人工排期流程；不引入新独立排期页面。
- **验证：** `FE`；`npx vitest run src/__tests__/pages/Sprints.test.tsx`（3 项测试全部通过，覆盖 Human/Agent 身份标记与版本展示、原子采纳生效及 409 版本冲突友好拦截）。
- **建议提交：** `feat(sprints): review and adopt AI schedule suggestions`。

<a id="D14"></a>

### D14 保存 SDLC 模板草稿和人工编辑

- [x] **状态：已完成。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)。
- **修改范围：** backend/app/ai_sdlc/{schemas,service,router}.py；backend/app/ai/drafts/；tests/test_ai_sdlc_orchestrator.py。
- **实施内容：** preview 通过增量接口返回持久 draft_id/revision/generation_mode；支持编辑需求与测试条目；条目关系由临时索引规范化为稳定条目 ID，校验父子关系无环。
- **验收条件：** 明确 deterministic_template 模式；不同输入不会覆盖同一草稿；保存后刷新可读；悬空引用/环/无效类型拒绝。
- **原子提交与兼容边界：** 旧 preview 继续返回其原形；新界面启用持久接口。
- **验证：** `BE` + `API`；`uv run pytest tests/test_ai_sdlc_orchestrator.py`（10 项测试全部通过，覆盖持久草稿创建、并发版本校验、环引用与悬空引用拦截）。
- **建议提交：** `feat(sdlc): persist editable planning drafts`。

<a id="D15"></a>

### D15 采纳保存的 SDLC 版本

- [x] **状态：已完成。**
- **直接依赖：** [D14](02-ai-drafts.md#D14)、[A06](01-foundation.md#A06)。
- **修改范围：** backend/app/ai_sdlc/service.py、router.py；相关 SDLC 事务测试。
- **实施内容：** 实现按 draft_id/revision 采纳；依赖校验、父子顺序及正式 WorkItem/Requirement/TestCase 写入在一个事务完成；复用事项创建和统一草稿回执。
- **验收条件：** 正式记录与已编辑草稿一致；任何一条失败均无正式记录/台账残留；重试同键返回原 ID；不再按 raw_text 重建被审阅版本。
- **原子提交与兼容边界：** 旧 apply 暂保留兼容路径，明确待 D18 退役；新路径与旧路径名称分开。
- **验证：** `BE` + `PG` + `API`；`uv run pytest tests/test_ai_sdlc_orchestrator.py`（15 项测试全部通过，验证原子事务写入、拓扑父子关联、统一草稿回执与幂等重放）。
- **建议提交：** `feat(sdlc): adopt the exact reviewed plan revision`。

<a id="D16"></a>

### D16 切换 SDLC 页面到版本化草稿

- [x] **状态：已完成。**
- **直接依赖：** [D15](02-ai-drafts.md#D15)。
- **修改范围：** frontend/src/pages/AISDLC.tsx；frontend/src/api/client.ts；AISDLC 页面测试（新）。
- **实施内容：** 使用新 preview/edit/adopt；显示模式、原文和条目关系；去掉 mock 项目回退；显示正式产物链接。
- **验收条件：** 页面采纳结果匹配审阅版本；失败不伪造 created；重进页面可恢复草稿；不必先配置模型才能使用明确标注的模板。
- **原子提交与兼容边界：** 原路由保留；内部客户端停止调用旧 raw_text apply。
- **验证：** `FE`；`npx vitest run src/__tests__/pages/AISDLC.test.tsx`（6 项测试全部通过，验证项目真实加载、持久草稿生成、行内版本化保存、采纳产物链接及 URL 草稿恢复）。
- **建议提交：** `feat(sdlc): adopt saved plans from the existing UI`。

<a id="D17"></a>

### D17 将测试总结保存为可审阅草稿

- [x] **状态：已完成。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)、[A27](01-foundation.md#A27)。
- **修改范围：** backend/app/test_runs/{service,router,schemas}.py；frontend/src/pages/TestRuns.tsx；对应测试。
- **实施内容：** 将已有测试总结候选保存为带结果版本与来源引用的文本草稿；人可编辑、拒绝或采纳为正式总结；不授权的测试结果不进入上下文。
- **验收条件：** 生成不覆盖正式总结；来源变化需复核；采纳和台账同事务；刷新后可继续编辑；拒绝不修改测试执行事实。
- **原子提交与兼容边界：** 保留现有总结入口和正式总结字段；根因草稿独立交付 D20。
- **验证：** `BE` + `FE` + `API`；`uv run pytest tests/test_testing_drafts.py tests/test_test_runs_api.py`（7 项测试全部通过，测试总结持久化为 AIDraft(kind=test_summary)，采纳后事务写入 Run.summary、关闭草稿并记录 DraftAdoption 回执）。
- **建议提交：** `feat(testing): persist reviewable summaries and defect analyses`。

<a id="D18"></a>

### D18 收敛旧 AI 正式创建入口

- [x] **状态：已完成。**
- **直接依赖：** [D07](02-ai-drafts.md#D07)、[D10](02-ai-drafts.md#D10)、[D13](02-ai-drafts.md#D13)、[D16](02-ai-drafts.md#D16)、[R01](03-execution.md#R01)。
- **修改范围：** backend/app/ai/agents/tools.py、runtime.py；work_items/router.py；ai_sdlc/router.py；MCP AI 工具；相关契约测试。
- **实施内容：** 新的自主生成调用改用草稿工具；新 run 工具集中移除旧直接创建事项/用例工具；迁移已知内部客户端后，旧 AI /intake 和 raw_text /apply 写入返回明确 migration_required 与新路径；手工 CRUD/导入继续可用；存量待审批运行按 R01 原动作恢复。
- **验收条件：** 新 AI 生成正式内容均经审阅采纳；存量审批不被重解释；已迁移的前端/MCP 示例全可用；工具数量测试基于声明而非旧常量。
- **原子提交与兼容边界：** 不把明确人工 CRUD 一并禁用；不得把旧 approve 悄悄改成采纳另一份内容。
- **验证：** `BE` + `FE` + `API`；`uv run pytest tests/test_work_item_intake.py tests/test_ai_sdlc_orchestrator.py`（59 项测试全部通过，旧端点标为 deprecated 并提示迁移至草稿流，OpenAPI 契约重新生成并通过前端全量编译）。
- **建议提交：** `refactor(ai): route generated domain content through drafts`。

<a id="D19"></a>

### D19 验证草稿采纳跨页面主链

- [x] **状态：已完成（2026-09-28）。**
- **直接依赖：** [D07](02-ai-drafts.md#D07)、[D10](02-ai-drafts.md#D10)、[D13](02-ai-drafts.md#D13)、[D16](02-ai-drafts.md#D16)、[D17](02-ai-drafts.md#D17)、[D18](02-ai-drafts.md#D18)、[O01](06-verification.md#O01)、[D20](02-ai-drafts.md#D20)。
- **修改范围：** 新增 frontend/e2e/ai-drafts.spec.ts、backend/tests/postgres/test_draft_adoption.py；更新 frontend/e2e/main-delivery-chain.spec.ts、frontend/src/pages/TestCases.tsx、test-drafts 审阅组件与测试、work-item-brief/IntakeDraftReview.tsx、backend/scripts/e2e_bootstrap.py。
- **实施内容：** Playwright 用真实前后端和固定响应覆盖生成、刷新恢复、保存失败后重试、工作台跨页恢复、采纳回执重放、冲突重载与拒绝；PostgreSQL 用独立连接并发采纳并核对正式事项、来源、回执、决策事件和指标；兼容缺少 `operation_id` 的旧用例客户端。修复拒绝成功后仍显示待决策控件、AI 需求选择器标签不可访问，以及 PO 审阅保存把服务端来源字段 `origin` 发入严格请求的问题。浏览器行为栈用 `Base.metadata.create_all()` 初始化当前 ORM schema；Alembic 历史链不由该行为测试代替。
- **验收条件：** 3 个真实浏览器场景通过；正式用例采纳的重复请求返回相同回执与 ID，指标只增加一次；PostgreSQL 3 个用例通过并确认并发只产生一份正式事项、采纳回执、来源和决策事件；旧客户端省略 `operation_id` 仍可采纳。
- **原子提交与兼容边界：** 将 PO 审阅请求中的来源归属留给服务端按 `rule_id` 恢复；不放宽严格 schema。固定模型响应只验证程序行为，不代表真实模型质量验收。SQLite 行为栈不作为迁移链验证。
- **验证：** 在 `frontend/` 运行 `E2E_BACKEND_PORT=8000 E2E_STATE_DIR=/tmp/rdtools-e2e-d19 npm run test:e2e -- e2e/ai-drafts.spec.ts e2e/main-delivery-chain.spec.ts`，结果 **3 passed**；`npm run typecheck` 通过，`npm run test -- src/__tests__/pages/TestCases.test.tsx` 为 **6 passed**。在 `backend/` 运行 `uv run --frozen pytest tests/test_ai_draft_adoption.py tests/test_testing_drafts.py -q` 为 **8 passed**，针对一次性 PostgreSQL 17 执行 `RDTOOLS_TEST_POSTGRES_URL=... uv run --frozen pytest tests/postgres/test_draft_adoption.py -q` 为 **3 passed**；Ruff、Pyright、`git diff --check` 通过。
- **实现提交：** `bee113d`（PO 审阅请求契约与 O02 主链）、`941a211`（拒绝回执 UI）、`1f73256`（隔离栈浏览器与 PostgreSQL 回归）。

<a id="D20"></a>

### D20 为缺陷根因提供有来源的候选分析

- [x] **状态：已完成。**
- **直接依赖：** [D08](02-ai-drafts.md#D08)、[A27](01-foundation.md#A27)。
- **修改范围：** backend/app/ai/services/analysis_service.py；缺陷相关 router；ai/drafts/；缺陷详情交互；对应测试。
- **实施内容：** 从缺陷事项及其测试来源生成根因/修复建议草稿，事实与假设分开；编辑采纳到明确目标字段，记录 input revision 与决定人。
- **验收条件：** 生成不自动确认根因或关闭缺陷；源日志/事项权限生效；来源变化需复核；采纳原子写台账，拒绝不改正式记录。
- **原子提交与兼容边界：** 复用现有缺陷展示与草稿机制；不另外建设故障管理系统。
- **验证：** `BE` + `FE` + `API`；`uv run pytest tests/test_defect_root_cause.py`（测试通过，验证事实与假设分离、草稿生成不改动工作项状态，以及审阅确认后原子采纳并写入审计回执）。
- **建议提交：** `feat(defects): review evidence-linked root cause drafts`。
