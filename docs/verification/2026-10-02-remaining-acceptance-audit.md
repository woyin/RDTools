# 剩余十项开发验收覆盖核查（2026-10-02）

范围：RW-06 所列十项。核查 tasks.json 的逐条 acceptance、测试实际断言、产品边界和现有模型报告。本文为开发证据核查，不是验收人签署；本轮用户已明确后续自行验收。没有运行全量测试，也不以旧任务状态证明完成。当前固定版门禁与新冻结模型报告由主执行者更新。

## 逐项覆盖与缺口

| 任务 | 已核实的实际断言/证据 | 仍需闭合的开发证据 |
|---|---|---|
| JR-U11 | navigation.spec.ts 在侧栏打开时使用 banner 精确创建按钮；勾选继续创建后标题清空且 dialog 仍可见，第二次创建后详情标题吻合；命令面板 key 跳转后断言详情 key/title，再通过帮助打开关闭验证监听就绪并断言 g/b 看板 URL。useKeyboardShortcuts.test.jsx 输入聚焦 c/g/b/? 不触发创建或导航。 | F6 的 repeat 30/30 和固定 af5e4d9 连续三轮记录见 execution-log；后续新增 E2E 不应冒充该历史稳定性结果。新候选完整门禁需单独记录。 |
| JR-Q03 | backlog.spec.ts 创建/拖入迭代、启动、第二活跃迭代拒绝、完成未完项回 Backlog 并用 API 对账；main-delivery-chain 事项/测试/缺陷/发布闭环；time-tracking、personnel-planning、dependencies、management-reports、project-timeline、workflow-statuses 分别检查持久字段和 UI。 | tasks.verification 的 jira-day.spec.ts 文件不存在，应修正为真实旅程映射。分散场景支持功能覆盖，但不能声称一个旅程完成同项目的传统计划、工时/容量/依赖/报表总对账；完整管理旅程由新增前端测试闭合。 |
| JR-AI01 | test_batch_intake_adoption_is_all_or_none_and_keeps_reviewed_drafts：生成两条 pending 后 WorkItem 查询为空；第二条 invalid parent 导致 batch 422，正式事项仍为空、两 draft pending；修正后仅两项。QuickCreateDialog.test.tsx 预览时 adopt 未调用，编辑保存 payload 与批量采纳请求字段吻合。 | 冻结版20创建逐例语义报告；浏览器多条预览/编辑/采纳成功与失败需真实后端联测。已有 main-delivery-chain 只覆盖单条 intake 成功。 |
| JR-AI02 | management reviewed 报告30对 top5召回1.0、误报0，首次29/30、单例补测保留历史；API回归只保留真实候选、分数钳制、功能禁用不调用模型；DuplicateWarning.test.jsx 点击前不创建关联、点击发送 duplicates+target_id，通知可见。 | 查重“一键关联→详情 links 列表→刷新仍可见”尚未由现有断言证明。work-item-detail.spec.ts 使用 relates_to 通用关联，不能代替该回调链。隐私模型输入需 canary/spy 证明，而不仅过滤返回ID。 |
| JR-AI03 | 管理40例实际调用 nl_query router 后解析/编译固定DB比较完整ID集合，executable/exact/scope均100%；test_executable_but_wrong_query_is_a_quality_failure 证明可执行错误查询不能被判对；scope OR/ORDER BY 加括号回归。test_search_api invalid RQL 返回422/ai_invalid_rql。 | invalid-RQL test 尚未 spy 后续执行，源码 parse/compile exception 后早退出可见；可补编译/执行spy。NL源码只给模型字段指南，不传项目事项，前置权限检查、最终显式 project_id +compile可见性；需越权请求model-call=0及上下文 canary 回归。 |
| JR-AI05 | test_triage_is_scoped_version_bound_and_only_applies_after_confirmation：虚构成员剔除、姓名由DB回填、生成后type/priority/owner保持原值，非法owner review422，确认才变、重放不增 revision。feature disabled calls0；source更新后采纳409/pending。管理30例三字段采纳前正确率100%。 | 新 test_remaining_ai_boundaries 已闭合“真实 triage 采纳→JR-AI10统计→重放只一次”：decision_count +1、by_task_type.work_item_triage=1、generation_batch存在。组件服务质量报告仍不能代替整个草稿路由旅程。 |
| JR-AI06 | API生成 children前DB为空；采纳两项且依赖 links target吻合；相同operation重放后仍仅两项；遗漏依赖422后children为空且draft pending。新边界测试 stale父409、cycle review422、illegal epic review422，全部无children/pending/revision不变。 | 非法review在写前拒绝已验证；若欲声称正式writer中后项失败全事务回滚，应另用已持久draft/模拟第二次create失败验证。现有 intake 原子测试不自动证明每个writer。权限撤销实际变化而非切viewer尚需补。24例冻结语义证据由RW-03提供。 |
| JR-AI12 | refinement生成后原title不变；review两字段仅采纳title，description仍None；幂等重放revision不增；source变化409后draft pending且用户新title保留。viewer拒绝decision403且pending。 | viewer静态拒绝不等于曾有编辑权然后撤销；需动态撤销成员后采纳403且无写入/无账目。现有 ai-drafts.spec.ts 全部是测试用例草稿，不是需求完善；需求完善浏览器拒绝/409/input保留/重放证据需新增。20例冻结语义审阅需更新。 |
| JR-AI11 | eval runner 与 tests 支持固定dataset hash、replay/resume错模型/hash拒绝、auth失败3停止、逐例结构/质量区分；旧64例报告确有model/version/usage/costunknown，stub64核心集。 | 旧 regraded 63/64 混合提示与补测，不能作为同冻结版首次报告。当前RW-03必须保留64首次输出、独立逐例语义和账目；开发复核不冒充验收人。 |
| JR-Q04 | 现有API覆盖创建批量原子、完善部分/冲突/幂等、拆分依赖/幂等；ai-drafts.spec.ts 的刷新恢复、暂存503、旧revision冲突、拒绝、重复采纳和metrics一次均对测试用例草稿有效。 | 不应把测试用例草稿旅程记作需求创建→完善→拆分的端到端。真实需求浏览器成功及生成失败保留输入、权限/预算/旧revision/重复决策由新增需求测试闭合；模型与工程、真实团队使用继续分开。 |

## 新增最小后端边界回归

文件 `backend/tests/test_remaining_ai_boundaries.py`，复用 existing committed_api（每API请求真实 commit/rollback）和固定 provider，不调用外网。

- decomposition source更新后采纳返回409，正式children为空、draft pending/revision不变。
- 双向循环 review 返回422，正式children为空、draft不变。
- 第二子项改为非法epic review返回422，正式children为空、draft不变。
- triage实际采纳并同operation重放，project_decision_metrics仅新增一个决策，task_type和generation_batch可追踪。

本轮命令：`cd backend && uv run pytest tests/test_remaining_ai_boundaries.py -q`，**4 passed，1.39s**。初次分诊使用通用E2EStub产生 ai_invalid_triage_response；该fixture未实现分诊格式，改专用固定 JSON provider后通过，此项不是产品故障。没有修改产品或既有测试。

## 推荐最小复现接缝

1. 查重详情联测：在同项目建source/target，固定 detect-duplicates 返回target；真实页面点击“关联为重复”，断言 detail-links 包含target key，reload再次断言，并读 links API核对 duplicates。
2. NL权限：建私有项目和非成员主体，provider.calls spy，POST nl-query必须403且calls=0；授权项目成功输入中不得出现隐蔽项目 canary title/ID。非法RQL可spy数据库仅允许权限/配置查询，不能执行WorkItem查询。
3. 动态权限撤销：用非owner editor生成draft，持久化后删除ProjectMember或改viewer；同主体采纳403、draft pending、正式字段不变、decision账目不增。适用于refinement/decomposition/triage，不仅切换不同viewer用户。
4. 正式拆分原子性：持久draft先含合法子项，再在writer第二次create处注入异常，走真实request rollback；核对子项、links、receipt、decision均零，pending草稿仍存在。测试应覆盖事务语义，避免只检查HTTP状态。

后续新增测试和冻结报告须在候选包中追加实测结果；本表历史缺口不会因任务status变化自动消失。

## 后续闭合：动态撤权与NL上下文（同轮）

在同一新测试文件追加三例，**7 passed，0.89s；Ruff通过**。

- 需求完善、拆分分别先由当前owner实际生成 pending草稿，再将project.owner_id转交他人、原主体变viewer；随后同主体采纳403。断言草稿payload/status保持、来源title/revision不变、children为空、decision_count为0。使用真实持久权限变化，替代静态切换viewer的弱证据。
- NL创建隐藏项目和隐藏事项canary；授权项目查询成功后检查实际provider.messages中无隐藏name/title/id；对隐藏项目查询403，provider调用次数不增。证明授权边界发生在模型调用之前。
- 测试fixture共享同一AsyncSession跨请求，而生产每请求新session。直接改变权限后须清理request-scoped permission cache，模拟下次真实请求；未清理时的缓存命中不能当作产品跨请求撤权漏洞。没有改产品权限逻辑。

上述结果关闭本报告表中动态撤权和NL上下文/无越权调用证据缺口。正式拆分writer中途异常回滚、非法RQL执行spy、前端需求/管理端到端与查重回显仍分别由负责者补齐；本报告不修改任务状态。

## 最终补证：正式写入中途失败与非法RQL执行边界

先检索现有测试：通用 `test_formal_writer_failure_rolls_back_decision` 的writer在正式建项前立即抛异常；`test_decomposition_missing_dependency_rolls_back_all_formal_writes`在建项前拒绝选项；`test_nl_query_rejects_invalid_rql_without_execution`仅断言HTTP422。因此新增以下两条，避免重复覆盖已有断言。

- `test_decomposition_second_formal_create_failure_rolls_back_request`：真实API创建并提交拆分draft；仅在正式writer第二次create注入HTTP503。第一子项实际执行并取得UUID后失败，交由API dependency的commit/rollback边界处理。断言第一子项UUID查无记录、parent children为空、links为空、adoption receipt和decision event为空，原draft pending、revision/payload未变。证明已发生的正式写入真正回滚，区别于写前校验拒绝。
- `test_invalid_generated_rql_stops_before_compile_and_work_item_execution`：固定provider产生带分号非法RQL；spy `compile_rql` 不被调用，记录session.execute/scalar实际SQL并断言无work_items查询；允许权限、AI配置和project key前置数据库操作。响应422/ai_invalid_rql。

最终命令 `cd backend && uv run pytest tests/test_remaining_ai_boundaries.py -q`：**9 passed，1.34s**；`uv run ruff check tests/test_remaining_ai_boundaries.py`：通过。至此上述后端硬边界证据均闭合。没有修改产品或既有测试；源码修改已停止，后续候选固定版本验证由主执行者统一进行。

## 冻结语义报告核查更新

新增开发逐例报告 `2026-10-02-rw03-semantic-review.md` 完整检查冻结batch的refine20/split24。后端9项边界补证仍成立；但模型语义不能仅凭自动通过视作已闭合：split02排他管理员权限、split14授权成员无条件成功、split15可见循环标出弱化、split12通知事实排除、split05默认倒序五项须修复并保留补测来源。用户本轮只要求开发完成、后续自行验收，因此不等待签署，也不将这些开发发现掩盖为已accepted。本追加保留历史审计和补测事实。
