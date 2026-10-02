# 剩余工作开发交付入口（2026-10-02）

本轮按剩余计划完成开发侧工作及验证准备。**此文是开发交付映射，不是正式验收签署**。用户后续亲自负责验收、真实部署和团队试运行；这些动作不作为本轮开发完成前提。试点模型已确定为 `z.ai/glm-5.3-flash`，现有 `.env` 不修改。

## 候选版本与证据边界

验证阶段修改未提交。用户后续明确授权提交，代码已分8个原子提交，实际SHA、文件及测试映射见 [提交清单](2026-10-02-development-commits.json)。`af5e4d9ba637c41b724e1769752145d1da79d5f8` 是继承代码基线，不代表本轮实现提交。

- [候选清单](2026-10-02-development-candidate.json)：实际基线、补丁 SHA256、源码摘要、变更文件及排除范围。
- [候选补丁](2026-10-02-development-candidate.patch)：本轮受控源文件差异，不包含计划目录、dotenv、数据库备份和无关用户文件。
- [固定源码逐文件哈希](2026-10-02-rw04-source-manifest.json)：RW-04 实际验证输入；执行结束后须与当前受控源文件核对一致。
- [开发覆盖核查](2026-10-02-remaining-acceptance-audit.md)：逐项断言、发现的缺口与后续补证记录。

候选 JSON、补丁和 manifest 中的实际内容是版本标识的权威来源；后续源文件改变后，应更新候选并执行受影响验证，不能继续沿用旧门禁结论。

## 最终验证状态

| 验证 | 当前材料 | 结论边界 |
|---|---|---|
| RW-03 同冻结提示核心真实模型 | 预定最终文件 `2026-10-02-rw03-final-frozen-core.json`，由主执行者运行及写入 | 已完成64例同冻结调用，结构及创建类型/优先级/数量100%；自动全检查35/64，存在词规则误报及真实残余问题，逐例审阅另见下方。不能宣称全部语义通过 |
| RW-04 固定候选完整工程门禁 | 实际日志 `/tmp/rdtools-rw04-final-gates.log`；逐文件 manifest 如上 | 完整运行644秒13PASS/1FAIL，随后仅修复单测时序并补跑前端三门禁30秒全部PASS；14项均有适用通过证据，非一次完整全绿。见最终报告 |
| 后端硬边界补证 | `backend/tests/test_remaining_ai_boundaries.py`；覆盖核查报告末尾 | 实测9通过，1.34秒；动态撤权、非法RQL执行spy、拆分正式第二次写入失败回滚、采纳统计幂等 |
| 提示归因 | `backend/tests/test_requirement_prompt_attribution.py` | 三个真实API入口的usage上下文与持久草稿提示版本对应；最终候选完整门禁负责统一覆盖 |
| RW-07 应用schema隔离恢复 | [恢复报告](2026-10-02-rw07-application-restore.json) | 已实测通过：113表、410约束、21条合成代表记录；迁移 `20261001_0034`，附件引用与恢复字节一致。不能称真实客户全库恢复 |

## 十项待验收任务文件与测试映射

任务状态来源为 [tasks.json](../plans/2026-09-28-jira-replacement/tasks.json)。`ready_for_acceptance` 表示可交用户复验，不表示已 accepted。下表同时列继承实现和本轮补证；测试文件存在及断言核查不自动等于本轮完整门禁通过。

| 任务 | 实际实现文件/接缝 | 实际测试及本轮新增证据 |
|---|---|---|
| JR-U11 项目导航与快捷创建 | `frontend/src/layouts/MainLayout.jsx`、`components/CommandPalette.tsx`、`features/create-work-item/QuickCreateDialog.tsx`、`hooks/useKeyboardShortcuts.ts`、`lib/recentWorkItems.ts`、`lib/navigation.js` | `frontend/e2e/navigation.spec.ts`；`frontend/src/__tests__/features/create-work-item/QuickCreateDialog.test.tsx`、`hooks/useKeyboardShortcuts.test.jsx`、`lib/navigation.test.js`。F6 banner定位/监听就绪修复及repeat10的30/30、三轮完整门禁属2026-10-01历史证据；本轮门禁另报 |
| JR-Q03 传统/敏捷/缺陷管理旅程 | 既有传统时间线、人员规划、工时、依赖、工作流、Backlog和报表功能；本轮无对应产品行为改变 | **新增 `frontend/e2e/project-management-journey.spec.ts`**：同项目安排负责人/计划日期、依赖及实际工时，用真实API对账；另有 `project-timeline`、`personnel-planning`、`time-tracking`、`dependencies`、`management-reports`、`workflow-statuses`、`backlog`、`main-delivery-chain`、`search`及`navigation` E2E。新增传统旅程不冒充F6历史三轮稳定性 |
| JR-AI01 文本生成事项草稿 | `backend/app/work_items/intake.py`、`intake_draft.py`、`router.py`；`app/ai/services/requirement_service.py`、`prompts.yaml`、`prompt_versions.py`；`frontend/src/features/create-work-item/QuickCreateDialog.tsx` | `backend/tests/test_ai_requirement_drafts.py` 批量原子/未确认无写入；`test_ai_structured_response.py`、`test_requirement_feature_evals.py`、`test_requirement_prompt_attribution.py`；**新增 `frontend/e2e/requirement-ai.spec.ts` 第1场景**：多条预览编辑、失败输入保留、确认后仅两项。最终创建20例来自RW-03最终冻结报告 |
| JR-AI02 查重提示与关联回显 | `frontend/src/components/DuplicateWarning.tsx`；`backend/app/ai/services/mutating_service.py`；事项links路由与详情关联列表 | `DuplicateWarning.test.jsx`、`test_ai_requirement_drafts.py` 真实候选/功能开关；`test_management_feature_evals.py` 项目可见性；**新增 requirement-ai 第4场景**：实际点击重复关联、详情正式links列表、刷新及API确认。30对质量证据见管理报告，首次与补测分开 |
| JR-AI03 自然语言查询 | `backend/app/search/router.py`、RQL解析/编译；`app/ai/services/nl_query_service.py`；搜索页 | `test_nl_query_service.py`、`test_search_api.py`、`test_management_feature_evals.py`、`frontend/e2e/search.spec.ts`；**新增 `test_remaining_ai_boundaries.py`**：隐藏项目canary不进模型上下文、越权调用模型次数不增、非法RQL不编译且无work_items执行。40条固定库完整结果集比较来自管理报告 |
| JR-AI05 分诊与人员建议 | `backend/app/work_items/ai_triage_drafts.py`；`app/ai/services/analysis_service.py`；共享草稿采纳与决策统计 | `test_ai_requirement_drafts.py`：合法负责人、未确认字段不变、版本冲突、重放；`test_management_feature_evals.py` 固定30例；**新增 remaining_ai_boundaries 分诊采纳统计场景**：实际采纳后决策仅一次、task_type/generation_batch可追踪。组件模型30例不冒充浏览器分诊旅程 |
| JR-AI06 合法拆分与依赖 | `backend/app/work_items/ai_requirement_drafts.py`；`app/ai/services/requirement_service.py`、`prompts.yaml`、`prompt_versions.py`；`app/ai/drafts/adoption.py` | `test_ai_requirement_drafts.py` 子项依赖/幂等；**新增 remaining_ai_boundaries**：stale409、cycle/非法层级422、动态撤权403，以及writer第二项失败后第一项/links/receipt/decision全部回滚；**新增 requirement-ai 第3场景**：依赖选项原子、重复采纳不重复建项；提示归因测试。最终24例含缺陷父级/歧义/依赖/安全拒绝 |
| JR-AI12 完善与部分字段采纳 | `backend/app/work_items/ai_requirement_drafts.py`；`app/ai/services/requirement_service.py`；`app/ai/drafts/*`；事项详情草稿面板 | `test_ai_requirement_drafts.py`：部分字段、409、幂等；**新增 remaining_ai_boundaries 动态撤权**：同主体生成后撤权，采纳拒绝且无正式修改/决策；**新增 requirement-ai 第2场景**：部分字段确认、保存失败保留编辑建议；提示归因测试。最终完善20例由RW-03逐例审阅 |
| JR-AI11 可重复核心评测 | `backend/evals/features/runner.py`、`management/runner.py`、`provider.py`、`datasets/*`；`backend/scripts/replay_management_evidence.py`；提示统一版本归因 | `test_requirement_feature_evals.py`、`test_management_feature_evals.py`、`test_ai_structured_response.py`、`test_requirement_prompt_attribution.py`：hash/model守卫、重放来源、鉴权连续失败停止、结构/质量分离、JSON/low参数及提示上下文。最终核心报告不得用旧混合版本regraded替代 |
| JR-Q04 需求AI端到端与质量材料 | 上述创建/完善/拆分共享草稿协议、合法writer及真实UI | **新增 `frontend/e2e/requirement-ai.spec.ts` 4场景**，与 `test_remaining_ai_boundaries.py` 9场景、既有需求草稿API原子/权限/冲突/幂等配套；真实模型质量使用最终冻结RW-03报告。测试用例草稿的 `ai-drafts.spec.ts` 只能证明对应测试用例草稿行为，不冒充需求AI旅程 |

## 模型质量、历史与提示归因

试点评测和试点运行模型均为 GLM，合成样本已获用户授权。质量评测与stub CI分开；报告用量保留，缺少定价时费用标未知。

管理查重/查询/分诊的输入、算法及提示适用性见 [管理证据重放](2026-10-02-rw03-management-replay.json)；[管理审阅报告](2026-10-02-management-features-glm-reviewed.json)保留首次查重29/30、单例重试后30/30、查询40/40和分诊30/30的原始来源。不能将重试后数字冒充首次可靠性，也不能将同一旧输出重放说成新模型调用。

提示版本由 `backend/app/ai/prompt_versions.py` 统一，真实API attribution测试比较调用上下文与持久草稿版本；精确最终版本和提示文件哈希以候选/最终报告为准。

以下材料保留为历史发现及关闭过程：[旧核心语义复核](2026-10-02-core-ai-agent-review.md)、[首次冻结语义复核](2026-10-02-rw03-semantic-review.md)、[创建语义复核](2026-10-02-rw03-create-semantic-review.md)、旧 `glm-final/regraded/closed` 及早期 `live-diagnostic` 报告。历史报告不能覆盖最终冻结报告结果，也不删除失败证据。

## 运维交接与用户后续动作

- [部署指南](../deployment.md)、[候选运维规程](../release-candidate-operations.md)：独立candidate.env、已确定GLM、单worker、生产配置、健康边界、身份权限、配对备份/恢复及升级回退，新产生数据保护。
- [试运行与正式采用规程](../project-trial-runbook.md)：用户后续实际项目、验收/观察/签署记录。不填模板冒充真实采用。
- [AI评测说明](../ai-quality-evaluation.md)：模型评测执行、费用与继承证据边界。

正式部署目标及真实数据规模由用户后续决定。开发侧已完成隔离应用schema恢复准备，不连接正式库、不修改现有dotenv、不声称覆盖团队一年容量或真实团队采用。

## 主执行者最终补记区

[最终门禁报告](2026-10-02-rw04-final-gates.md)：BE3250/112既有skipped、PG105、FE237、E2E34通过；完整运行及修正补跑来源分开，未宣称一次全绿。最终文件哈希一致；完整运行后仅SprintReports单测变更，其余受影响输入均未变。

[最终核心64例](2026-10-02-rw03-final-frozen-core.json)为同冻结parse.v5/refine.v4/decompose.v7，64次有报告用量，P50 6.984秒/P95 13.691秒，费用未知。[创建20例复核](2026-10-02-rw03-final-create-review.md)、[完善20/拆分24复核](2026-10-02-rw03-final-refine-split-review.md)保留未说明呈现/默认排序/刷新规则、行为弱化及一例非法子项输出。非法层级被正式草稿校验拒绝，不会采纳写入；其他建议仍需人工逐项编辑审阅。核心自动全检查为9+10+16=35/64，含词汇误报，不修改标注消除失败，不等于语义正确率。

本轮开发功能、回归、质量评测和交接已补齐；不将模型质量残差或用户后续验收伪装为关闭。30个受控变更文件可通过候选patch恢复，计划目录不包含在补丁中。验证阶段未Git提交；用户后续授权的8个代码提交见提交清单，文档另行提交。未推送、不改.env、不部署。

## 提交后的验证适用性

2026-10-02用户要求“commit之后，看看AI生成质量该如何提升”。代码提交内容与30文件候选补丁和1087文件验证manifest一致；提交没有修改已测试源内容，因此复用之前完整运行与相关补跑的证据，不额外运行耗时全量测试。计划目录继续按既有约束留工作区。生成质量提升分析另行开展，既有模型缺陷未因提交而消失。
