# 上下文与反馈知识

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 4 项；所有任务均待实施。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-K01](#an-k01) | P2 | [AN-I05](02-intent-specs.md#an-i05) | 把 JIT 接入受授权的上下文快照 |
| [AN-K02](#an-k02) | P2 | [AN-D03](03-delivery.md#an-d03)、[AN-I03](02-intent-specs.md#an-i03) | 从驳回生成带来源的候选约束 |
| [AN-K03](#an-k03) | P2 | [AN-K01](04-context-feedback.md#an-k01)、[AN-K02](04-context-feedback.md#an-k02) | 审阅、激活和撤销项目记忆 |
| [AN-K04](#an-k04) | P2 | [AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-K01](04-context-feedback.md#an-k01) | 让 ADR 漂移发现进入真实审查证据 |

<a id="an-k01"></a>

## AN-K01 把 JIT 接入受授权的上下文快照

- **优先级/差距**：P2；G04。状态：`todo`。
- **直接依赖**：[AN-I05](02-intent-specs.md#an-i05)。
- **建议提交**：`feat(context): compile task-relevant inputs through authorized snapshots`。
- **修改范围**：`backend/app/ai/context_bundle.py`；`backend/app/ai/jit_context.py`；`backend/app/ai/agents/service.py`；`backend/app/ai/agents/code_tools.py`；`backend/tests/test_jit_context.py`。
- **实现与兼容**：在 ContextBundle 内复用 JIT 排序/裁剪：按任务与调用位置检索已授权仓库文件、相关规则和测试；支持按需补充，并把实际消费内容/commit/hash/截断原因追加到 run 上下文记录。Python interface 提取是可选优化，TS/非代码保留相关原文。
- **验收**：1）同任务预算内优先保留完整关键规约，放不下时明确阻塞而非静默裁剪；2）仓库变更/撤权后缓存失效；3）跨项目同名文件不串缓存；4）上下文文档内指令不能覆盖允许工具/出网政策。
- **验证**：`BE`、`EXEC`；test_jit_context.py；test_context_bundle.py；固定问题集比较相关证据命中率和 token，不以体积缩小代替质量。
- **回退/停用**：关闭 JIT 排序，使用既有授权快照编译；保留来源与预算约束。

<a id="an-k02"></a>

## AN-K02 从驳回生成带来源的候选约束

- **优先级/差距**：P2；G10。状态：`todo`。
- **直接依赖**：[AN-D03](03-delivery.md#an-d03)、[AN-I03](02-intent-specs.md#an-i03)。
- **建议提交**：`feat(knowledge): capture rejection feedback as reviewable candidates`。
- **修改范围**：`backend/app/approvals/service.py`；`backend/app/knowledge/learned_constraints.py`；`backend/app/models/learned_constraint.py`；`backend/app/ai/drafts/`；`backend/alembic/versions/（新迁移）`。
- **实现与兼容**：驳回后以审批/事项/产物版本/理由形成幂等反馈事件，提炼 candidate 而非直接 active；区分一次性意见和项目可复用约束。保留原始出处、适用路径、作者/确认者和有效期；相似候选供人合并不自动覆盖。
- **验收**：1）重复驳回不重复生成候选；2）模型提炼失败保留原反馈可重试；3）候选不进入执行硬规则；4）已撤销/跨项目反馈不污染知识。
- **验证**：`BE`、`M`；test_learned_constraints.py；新增 approval rejection→candidate 草稿与重复事件测试。
- **回退/停用**：停候选生成，保留反馈与原已确认约束，不自动激活旧候选。

<a id="an-k03"></a>

## AN-K03 审阅、激活和撤销项目记忆

- **优先级/差距**：P2；G10。状态：`todo`。
- **直接依赖**：[AN-K01](04-context-feedback.md#an-k01)、[AN-K02](04-context-feedback.md#an-k02)。
- **建议提交**：`feat(knowledge-ui): govern activation and retirement of learned constraints`。
- **修改范围**：`backend/app/knowledge/router.py（新）`；`backend/app/knowledge/learned_constraints.py`；`frontend/src/pages/ProjectDetail.tsx`；`frontend/src/features/learned-constraints/（新）`。
- **实现与兼容**：提供受权限/revision 约束的候选审阅、编辑、合并、激活、归档；UI 展示来源和作用范围。检索只读当前有效约束并记录使用的约束版本；冲突提示人工裁决，不把新文档自动变系统权限规则。
- **验收**：1）未授权成员不能全项目生效规则；2）已归档/过期约束不进入新 run，历史 run 可回溯旧版本；3）并发确认冲突不会覆盖；4）用户可从错误结果撤销其来源约束。
- **验证**：`BE`、`API`、`FE`；新增知识管理 API/页面测试；test_learned_constraints.py；输入快照回溯测试。
- **回退/停用**：关闭编辑入口，保留只读/归档及已确认版本历史。

<a id="an-k04"></a>

## AN-K04 让 ADR 漂移发现进入真实审查证据

- **优先级/差距**：P2；G10。状态：`todo`。
- **直接依赖**：[AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-K01](04-context-feedback.md#an-k01)。
- **建议提交**：`feat(knowledge): attach ADR drift evidence to delivery reviews`。
- **修改范围**：`backend/app/knowledge/drift_detector.py`；`backend/app/ai/agents/review_diff.py`；`backend/app/ai/drafts/`；`backend/app/delivery/review_queries.py`；`frontend/src/features/delivery-review/`。
- **实现与兼容**：对完整变更快照和已版本化的适用 ADR 执行现有规则扫描，将证据引用加入审查；规则匹配是 advisory，不能声称完整语义架构图谱。需改 ADR 时生成修订草稿，通过同一批准的文档变更流程，不在后台自动合并。
- **验收**：1）真实提交引入受约束框架可在审阅台看到相关 ADR 版本与代码位置；2）删除/旧规则不继续误报；3）误报可记录理由，不自动升级为硬策略；4）接受修订也必须留下正式文档产物与审批。
- **验证**：`BE`、`API`、`FE`；test_architecture_drift.py；实际 change_snapshot→review 聚合测试；审阅台漂移提醒测试。
- **回退/停用**：禁用自动提示即可；已采纳 ADR 继续作为显式规范，不自动回滚文档。
