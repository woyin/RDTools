# 自动化验证与真实试点

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 7 项；所有任务均待实施。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-V01](#an-v01) | P1 | [AN-I04](02-intent-specs.md#an-i04)、[AN-I06](02-intent-specs.md#an-i06)、[AN-D05](03-delivery.md#an-d05)、[AN-D10](03-delivery.md#an-d10)、[AN-R11](01-foundation-execution.md#an-r11) | 通过产品入口运行可重复的交付链评测 |
| [AN-V02](#an-v02) | P0 | [AN-R06](01-foundation-execution.md#an-r06)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-R10](01-foundation-execution.md#an-r10)、[AN-D03](03-delivery.md#an-d03)、[AN-D05](03-delivery.md#an-d05)、[AN-D06](03-delivery.md#an-d06)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04) | 覆盖重启、恶意输入与副作用不确定窗口 |
| [AN-V03](#an-v03) | P1 | [AN-F02](01-foundation-execution.md#an-f02)、[AN-F03](01-foundation-execution.md#an-f03)、[AN-R12](01-foundation-execution.md#an-r12)、[AN-I04](02-intent-specs.md#an-i04)、[AN-D12](03-delivery.md#an-d12)、[AN-V01](06-validation.md#an-v01) | 验证浏览器中的委托与决策完整旅程 |
| [AN-V04](#an-v04) | P2 | [AN-V01](06-validation.md#an-v01)、[AN-I07](02-intent-specs.md#an-i07)、[AN-K01](04-context-feedback.md#an-k01)、[AN-C06](05-economics.md#an-c06) | 运行真实模型质量与成本基准 |
| [AN-V05](#an-v05) | P0 | [AN-R13](01-foundation-execution.md#an-r13)、[AN-D05](03-delivery.md#an-d05)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04)、[AN-V01](06-validation.md#an-v01)、[AN-V02](06-validation.md#an-v02) | 验证部署升级、故障恢复与启用门槛 |
| [AN-L01](#an-l01) | P1 | [AN-V03](06-validation.md#an-v03)、[AN-V05](06-validation.md#an-v05) | 完成一条真实受控研发交付并记录限制 |
| [AN-L02](#an-l02) | P2 | [AN-L01](06-validation.md#an-l01)、[AN-R14](01-foundation-execution.md#an-r14)、[AN-D13](03-delivery.md#an-d13)、[AN-K03](04-context-feedback.md#an-k03)、[AN-K04](04-context-feedback.md#an-k04)、[AN-C07](05-economics.md#an-c07)、[AN-V04](06-validation.md#an-v04) | 用团队迭代数据验证实际价值 |

<a id="an-v01"></a>

## AN-V01 通过产品入口运行可重复的交付链评测

- **优先级/差距**：P1；G11。状态：`todo`。
- **直接依赖**：[AN-I04](02-intent-specs.md#an-i04)、[AN-I06](02-intent-specs.md#an-i06)、[AN-D05](03-delivery.md#an-d05)、[AN-D10](03-delivery.md#an-d10)、[AN-R11](01-foundation-execution.md#an-r11)。
- **建议提交**：`test(evals): exercise delivery through production entrypoints`。
- **修改范围**：`backend/evals/runner.py（新）`；`backend/evals/datasets/`；`backend/tests/test_ai_native_e2e_lifecycle.py`；`backend/tests/test_delivery_evals.py`；`docs/verification/ai-native-lifecycle.md`。
- **实现与兼容**：保留函数沙盘为单元组合测试，新增 HTTP/MCP→数据库→独立 worker→受控 Git/provider→真实回执的链路；固定模型仅替代外部智能，不替代业务用例。每个数据集 expected/forbidden 真正执行 grader，输出 run IDs、输入/产物哈希、结果和成本状态。
- **验收**：1）移除任一关键生产接线会导致相应用例失败；2）不会直接 insert passed/approved/done 代替入口；3）失败/暂停/取消/未知均有期望结果；4）最终 done 必有 D10 回执，PR 必有 provider 对象。
- **验证**：`BE`、`PG`、`EXEC`；新增 eval runner 入口测试；现有 simulation 保留并更名/注明范围；CI 上传可脱敏评测结果。
- **回退/停用**：可禁耗时 eval 作业，保留快速回归；不能以旧沙盘替代阶段通过。

<a id="an-v02"></a>

## AN-V02 覆盖重启、恶意输入与副作用不确定窗口

- **优先级/差距**：P0；G01、G02、G04、G05、G06、G11。状态：`todo`。
- **直接依赖**：[AN-R06](01-foundation-execution.md#an-r06)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-R10](01-foundation-execution.md#an-r10)、[AN-D03](03-delivery.md#an-d03)、[AN-D05](03-delivery.md#an-d05)、[AN-D06](03-delivery.md#an-d06)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04)。
- **建议提交**：`test(execution): verify recovery and governance across failure windows`。
- **修改范围**：`backend/tests/postgres/`；`backend/tests/execution_integration/（新）`；`backend/tests/test_outbound_http_boundaries.py`；`.github/workflows/ci.yml`。
- **实现与兼容**：建立入口级故障矩阵：领取后 kill、外部写后断连、批准后重启、双 worker、过期 head、错 repo webhook、取消与重试竞态、恶意仓库指令、跨项目 scope、预算耗尽。复用之前提交的局部测试，补真正跨进程路径，产物保留可诊断日志。
- **验收**：1）每个不确定窗口无重复 PR/正式记录；2）撤权/失租/预算阻断后无新副作用；3）忽略代理环境变量仍不能直连禁用目标；4）故障恢复无永远 running；未知状态可人工对账；5）所有 critical forbidden 断言零违例。
- **验证**：`BE`、`PG`、`EXEC`；有界超时的进程/网络故障注入矩阵；CI 独立受控容器与 PostgreSQL job，失败上传脱敏轨迹。
- **回退/停用**：可将环境性失败标基础设施故障并阻断启用，不能改成 skip 后宣布阶段成功。

<a id="an-v03"></a>

## AN-V03 验证浏览器中的委托与决策完整旅程

- **优先级/差距**：P1；G08、G11。状态：`todo`。
- **直接依赖**：[AN-F02](01-foundation-execution.md#an-f02)、[AN-F03](01-foundation-execution.md#an-f03)、[AN-R12](01-foundation-execution.md#an-r12)、[AN-I04](02-intent-specs.md#an-i04)、[AN-D12](03-delivery.md#an-d12)、[AN-V01](06-validation.md#an-v01)。
- **建议提交**：`test(e2e): cover supervised AI delivery and failure recovery`。
- **修改范围**：`frontend/e2e/ai-native-delivery.spec.ts（新）`；`frontend/playwright.config.ts`；`.github/workflows/ci.yml`；`backend/scripts/e2e_bootstrap.py`。
- **实现与兼容**：在隔离实际前后端/worker 栈，用固定模型与受控外部服务完成输入→澄清→执行→审阅→批准→真实回执展示→验收；准备失败、过期批准、断线恢复及取消场景。禁止浏览器测试直接改库替用户或 worker 完成关键动作。
- **验收**：1）用户不靠手工 API 补写审批/状态来完成旅程；2）刷新/断连/404/409/500 不展示假完成；3）显示同一事项、run、artifact、PR 与预算/用量引用，完整费用看板由 C07 另验；4）错误 trace 可用于重现。
- **验证**：`FE`、`E2E`；npm run test:e2e -- e2e/ai-native-delivery.spec.ts；原 main-delivery-chain.spec.ts 兼容回归。
- **回退/停用**：可关闭新增入口，保留旧合法工作流；失败不得用 mock UI 消除。

<a id="an-v04"></a>

## AN-V04 运行真实模型质量与成本基准

- **2026-09-27 前置进展**：已增加可重复的 7 类合成组件用例、离线回归及真实 Provider 运行器，并用用户 `.env` 发出 21 次基准调用。上游 HTTP 500/503 导致 21 次均未评估业务质量；完整基准仍未通过，状态保持 todo。范围、全部失败记录和复跑命令见[真实模型评测记录](../../../verification/2026-09-27-ai-native-model-evaluation.md)及[评测指南](../../../verification/eval-dataset.md)。

- **优先级/差距**：P2；G11。状态：`todo`。
- **直接依赖**：[AN-V01](06-validation.md#an-v01)、[AN-I07](02-intent-specs.md#an-i07)、[AN-K01](04-context-feedback.md#an-k01)、[AN-C06](05-economics.md#an-c06)。
- **建议提交**：`feat(evals): compare versioned model behavior and task outcomes`。
- **修改范围**：`backend/evals/runner.py`；`backend/evals/datasets/`；`backend/evals/graders/（新）`；`docs/verification/eval-dataset.md`。
- **实现与兼容**：为 PO/QA/review/context 建立实际任务执行与 deterministic grader，主观项由人工校准；固定 model/prompt/tool/dataset 版本，保留每次 trial，不筛成功样例。脱敏真实任务与合成攻击分层，默认离线测试；真实模型基准需显式配置预算。
- **验收**：1）schema 正确但错误业务结果被判失败；2）每任务至少3次 trial 的候选基准报告包含所有结果（次数是本项目起点）；3）版本对比同时报告成功/禁止行为/延迟/费用/未知覆盖；4）模型可用性失败与业务质量失败分列。
- **验证**：`BE`、`EVAL`；离线 grader 自检；配置许可后运行真实模型 trials，输出机器与人工可读报告；无凭据保持待跑。
- **回退/停用**：保留上个已验收模型/提示词配置；不删除差结果或复用旧结果冒充新版本。

<a id="an-v05"></a>

## AN-V05 验证部署升级、故障恢复与启用门槛

- **优先级/差距**：P0；G01、G02、G11。状态：`todo`。
- **直接依赖**：[AN-R13](01-foundation-execution.md#an-r13)、[AN-D05](03-delivery.md#an-d05)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04)、[AN-V01](06-validation.md#an-v01)、[AN-V02](06-validation.md#an-v02)。
- **建议提交**：`test(ops): gate AI delivery on upgrade and recovery evidence`。
- **修改范围**：`docs/deployment.md`；`docs/verification/ai-native-operations.md（新）`；`.github/workflows/ci.yml`；`compose.yaml`；`backend/tests/postgres/test_migrations.py`。
- **实现与兼容**：在一次性旧 schema 数据副本升级，核对唯一 head 与 schema；跑要求的全量 CI、真实容器/PG 门禁、备份恢复、worker 重启和产物读取。运行凭据仍为测试专用。写明 feature flags、停止新派发/排空/回退步骤与每个能力的启用条件。
- **验收**：1）数据库与产物备份恢复后回执可核对；2）从旧部署升级不会自动重放已批准副作用；3）生产配置缺 worker/代理/卷时拒绝启用相关入口；4）完整 CI 与新增强隔离门禁有当前 SHA 结果。
- **验证**：`DOC`、`FULL`、`M`、`PG`、`OPS`、`EXEC`；当前 README/.github 全量门禁；空库+历史数据升级与恢复演练；容器 sentinel/网络/取消验收。
- **回退/停用**：先关闭新派发，排空或受管取消；回退应用版本保留新表/卷，必要时前向修复。

<a id="an-l01"></a>

## AN-L01 完成一条真实受控研发交付并记录限制

- **优先级/差距**：P1；G06、G11。状态：`todo`。
- **直接依赖**：[AN-V03](06-validation.md#an-v03)、[AN-V05](06-validation.md#an-v05)。
- **建议提交**：`docs(acceptance): record a real supervised AI delivery pilot`。
- **修改范围**：`docs/verification/ai-native-live-pilot.md（新，验收后写入）`。
- **实现与兼容**：以测试仓库、实际模型和首款实际 Agent 运行有代表性的小缺陷/测试任务，经过真实人的范围确认与批准、真实 PR/checks/合并；若任务政策需发布，采集实际测试环境部署回执。至少演练一次失败恢复或同 PR 修正，记录所有 URL/ID/SHA/版本/费用。
- **验收**：1）可沿 work item→input→run→artifact→approval→PR→checks→验收回执完整追溯；2）没有手工改库/补成功状态；3）真实费用与模型账单或代理记录可对账，差额明示；4）缺任何外部条件记 waiting_external，不能以模拟代替。
- **验证**：`LIVE`；按 V01 同一验收条件在真实环境执行；由实际试点负责人确认产物符合任务目标。
- **回退/停用**：试点入口可关闭；已产生 PR/部署保留真实状态，由授权人决定后续，不自动反向操作。

<a id="an-l02"></a>

## AN-L02 用团队迭代数据验证实际价值

- **优先级/差距**：P2；G09、G10、G11。状态：`todo`。
- **直接依赖**：[AN-L01](06-validation.md#an-l01)、[AN-R14](01-foundation-execution.md#an-r14)、[AN-D13](03-delivery.md#an-d13)、[AN-K03](04-context-feedback.md#an-k03)、[AN-K04](04-context-feedback.md#an-k04)、[AN-C07](05-economics.md#an-c07)、[AN-V04](06-validation.md#an-v04)。
- **建议提交**：`docs(outcomes): report observed quality cost and human effort`。
- **修改范围**：`docs/verification/ai-native-team-outcomes.md（新，观察后写入）`。
- **实现与兼容**：选同一团队/相近任务类型，记录至少一个完整迭代基线和两个试点迭代；记录全部纳入/排除条件、成功/失败/待定、人工编码/审阅/返工时间、周期、缺陷/回滚和每成功任务总成本。样本不足只报告观察，不作因果提效声明。
- **验收**：1）团队能独立使用主链，问题/接管原因有记录；2）指标可回溯原事实，与原始台账对平；3）自主率增长没有掩盖失败、缺陷或人工审阅负担；4）用预先登记的接受阈值决定扩大/保持/缩小自动范围，不按投入沉没成本决定。
- **验证**：`LIVE`；试点前登记任务纳入规则和可接受质量/成本阈值；观察结束复核全部样本与异常，不挑案例。
- **回退/停用**：缩小自主范围或关闭自动修复，保留人工模式和历史数据。
