# 可信界面与执行基础

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 18 项；实施状态见各任务卡及 [实施记录](execution-log.md)。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-F01](#an-f01) | P0 | 无 | 校正旧报告与能力命名的证据边界 |
| [AN-F02](#an-f02) | P0 | 无 | 审批失败时保留服务器事实 |
| [AN-F03](#an-f03) | P0 | 无 | 发布页面不再生成假发布记录 |
| [AN-F04](#an-f04) | P0 | 无 | 明确 run、job、attempt 与事项的关联 |
| [AN-R01](#an-r01) | P0 | [AN-F04](01-foundation-execution.md#an-f04) | 原子创建运行与持久任务 |
| [AN-R02](#an-r02) | P0 | [AN-F04](01-foundation-execution.md#an-f04) | 持久提交 worker 领取结果 |
| [AN-R03](#an-r03) | P0 | [AN-R01](01-foundation-execution.md#an-r01)、[AN-R02](01-foundation-execution.md#an-r02) | 按任务种类分派审批恢复并记录真实结果 |
| [AN-R04](#an-r04) | P0 | [AN-R02](01-foundation-execution.md#an-r02)、[AN-R03](01-foundation-execution.md#an-r03) | 将续租和旧 worker 写入隔离接入执行 |
| [AN-R05](#an-r05) | P0 | [AN-R03](01-foundation-execution.md#an-r03)、[AN-R04](01-foundation-execution.md#an-r04) | 外部动作前持久化意图并限定可重放行为 |
| [AN-R06](#an-r06) | P0 | [AN-R04](01-foundation-execution.md#an-r04)、[AN-R05](01-foundation-execution.md#an-r05) | 将过期任务恢复分类接入 worker |
| [AN-R07](#an-r07) | P0 | [AN-R01](01-foundation-execution.md#an-r01)、[AN-R03](01-foundation-execution.md#an-r03)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R06](01-foundation-execution.md#an-r06) | 将编码运行纳入持久执行任务 |
| [AN-R08](#an-r08) | P0 | [AN-R07](01-foundation-execution.md#an-r07) | 让实际 ACP 编码通过容器 Adapter 执行 |
| [AN-R09](#an-r09) | P0 | [AN-R08](01-foundation-execution.md#an-r08) | 实现不可绕过的出网限制与模型访问 |
| [AN-R10](#an-r10) | P0 | [AN-F04](01-foundation-execution.md#an-f04)、[AN-R04](01-foundation-execution.md#an-r04)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-R08](01-foundation-execution.md#an-r08) | 以真实任务关联执行取消 |
| [AN-R11](#an-r11) | P1 | [AN-R03](01-foundation-execution.md#an-r03)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R10](01-foundation-execution.md#an-r10) | 从实际运行生产持久事件 |
| [AN-R12](#an-r12) | P1 | [AN-R10](01-foundation-execution.md#an-r10)、[AN-R11](01-foundation-execution.md#an-r11) | 运行界面准确呈现恢复、断连与取消 |
| [AN-R13](#an-r13) | P0 | [AN-R06](01-foundation-execution.md#an-r06)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-R10](01-foundation-execution.md#an-r10)、[AN-R11](01-foundation-execution.md#an-r11)、[AN-I05](02-intent-specs.md#an-i05)、[AN-C04](05-economics.md#an-c04) | 交付可运行的 worker 和产物持久部署 |
| [AN-R14](#an-r14) | P2 | [AN-R04](01-foundation-execution.md#an-r04)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-C04](05-economics.md#an-c04) | 按执行者容量控制真实派发 |

<a id="an-f01"></a>

## AN-F01 校正旧报告与能力命名的证据边界

- **优先级/差距**：P0；G11。状态：`verified`。
- **直接依赖**：无；可从当前基线开始。
- **建议提交**：`docs(ai-native): distinguish simulations from accepted delivery`。
- **修改范围**：`docs/verification/ai-native-lifecycle.md`；`docs/plans/2026-09-25-ai-native-evolution-rounds-21-35.md`；`docs/architecture.md`。
- **实现与兼容**：将既有生命周期报告明确为函数组合模拟；为 21–35 轮逐项标注实现、生产调用、自动验证、LIVE 四种证据。保留历史结果和日期，追加纠正说明，不改写历史 SHA。
- **验收**：1）不得把 done 模拟称为真实发布；2）独立 review 已存在、容器未接入和 PR 本地行为描述准确；3）链接到本次证据，旧 ID 用计划日期限定。
- **验证**：`DOC`；检查本地链接、基线 SHA 与正文的证据一致性。
- **回退/停用**：纯文档可恢复原版本，保留纠正记录。

<a id="an-f02"></a>

## AN-F02 审批失败时保留服务器事实

- **优先级/差距**：P0；G08。状态：`verified`。
- **直接依赖**：无；可从当前基线开始。
- **建议提交**：`fix(approvals-ui): preserve server state on failed actions`。
- **修改范围**：`frontend/src/pages/Approvals.tsx`；`frontend/src/__tests__/pages/Approvals.test.tsx（新）`。
- **实现与兼容**：删除加载、创建、决定和 AI review 失败分支中的 mock/伪成功；展示 loading/empty/error/stale，失败保留用户输入、原审批状态并允许重试。成功只采用服务器响应。
- **验收**：1）403/409/500/断网均不把审批变为 approved；2）失败不生成本地审批或 AI 肯定结论；3）刷新与深链接定位审批以实际 ID 工作。
- **验证**：`FE`；新增 Approvals.test.tsx 覆盖上述四类错误和成功回执。
- **回退/停用**：可回退交互布局，不能恢复伪成功逻辑。

<a id="an-f03"></a>

## AN-F03 发布页面不再生成假发布记录

- **优先级/差距**：P0；G08。状态：`verified`。
- **直接依赖**：无；可从当前基线开始。
- **建议提交**：`fix(releases-ui): show errors instead of local release records`。
- **修改范围**：`frontend/src/pages/Releases.tsx`；`frontend/src/__tests__/pages/Releases.test.tsx（新）`。
- **实现与兼容**：移除默认 mockProjects/mockReleases 和创建失败后的 local ID；服务器读失败保留明确过期标记或错误，创建失败保留表单。
- **验收**：1）空数据与请求失败可区分；2）创建失败列表不新增记录且表单不清空；3）成功后刷新仍能读取同一发布 ID。
- **验证**：`FE`；新增 Releases.test.tsx：空项目、加载失败、重复点击、创建失败与成功。
- **回退/停用**：保留读取与重试；不能回退为演示数据混入正式页面。

<a id="an-f04"></a>

## AN-F04 明确 run、job、attempt 与事项的关联

- **优先级/差距**：P0；G01、G09。状态：`verified`。
- **直接依赖**：无；可从当前基线开始。
- **建议提交**：`feat(execution): persist explicit run job and attempt lineage`。
- **修改范围**：`backend/app/models/execution_job.py`；`backend/app/models/agent_run.py`；`backend/app/models/coding_agent_run.py`；`backend/app/models/ai_usage.py`；`backend/alembic/versions/（新迁移）`；`backend/tests/test_run_lineage.py`。
- **实现与兼容**：为 Job 建立可约束的 business/coding run 关联，使用互斥约束和明确 job→attempt 关系；usage 补 job/attempt/work_item 归因。仅从可验证 payload 回填，歧义旧数据保持 legacy_unresolved，不猜 ID；保留旧字段读取窗口。
- **验收**：1）两个不同 UUID 的 run/job 能双向定位；2）跨项目或两个 run 类型同时绑定被拒；3）旧数据升级不丢失，无法回填者可查询但不自动执行。
- **验证**：`BE`、`M`、`PG`；test_run_lineage.py；tests/postgres/test_run_lineage_fk.py；新增 legacy payload 回填迁移测试。
- **回退/停用**：兼容增加字段，先停新写入；旧数据保留，不以 downgrade 删除关联。

<a id="an-r01"></a>

## AN-R01 原子创建运行与持久任务

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)。
- **建议提交**：`fix(execution): enqueue agent runs in one transaction`。
- **修改范围**：`backend/app/ai/agents/service.py`；`backend/app/ai/agents/router.py`；`backend/app/ai/agents/schemas.py`；`backend/tests/test_job_dispatch.py`；`backend/app/models/agent_run.py`；`backend/alembic/versions/（持久执行模式迁移）`；`backend/tests/postgres/test_job_dispatch.py`。
- **实现与兼容**：在 durable 模式一次事务写 run 和 job，去除提前 commit；请求支持 operation_id+规范化输入哈希，冲突拒绝。旧无项目探索入口继续旧语义，受管执行缺项目明确拒绝。legacy 模式明确标记。
- **验收**：1）提交前任一点故障均无孤儿 run/job；2）新 session 返回可见的一组实体；3）同键同内容返回同 run、同键异内容 409。
- **验证**：`BE`、`API`、`PG`、`M`；test_job_dispatch.py 改为真正两个 session；新增 PostgreSQL 重复入队竞态测试。
- **回退/停用**：关闭新入队入口，既有 durable job 仍由 worker 排空。

<a id="an-r02"></a>

## AN-R02 持久提交 worker 领取结果

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)。
- **建议提交**：`fix(worker): commit leases before handing jobs to runners`。
- **修改范围**：`backend/app/execution/worker.py`；`backend/app/execution/jobs.py`；`backend/tests/test_worker_dispatch.py（新）`；`backend/tests/postgres/test_job_leases.py`。
- **实现与兼容**：claim 成功后在该 session 提交，再把 job_id/token 交给 runner；提交失败不启动执行。不在低层函数隐式 commit，事务由领取用例负责。
- **验收**：1）新执行 session 读到同一 token 与 attempt；2）领取提交失败时 runner 调用数为零；3）两个真实 PostgreSQL worker 同一任务只有一个有效持有者。
- **验证**：`BE`、`PG`；新增 test_worker_dispatch.py，禁止复用同一 session 掩盖关闭回滚；test_job_leases.py。
- **回退/停用**：可停止 worker；保留已提交任务并由恢复策略接管。

<a id="an-r03"></a>

## AN-R03 按任务种类分派审批恢复并记录真实结果

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-R01](01-foundation-execution.md#an-r01)、[AN-R02](01-foundation-execution.md#an-r02)。
- **建议提交**：`fix(worker): dispatch approved actions and preserve run outcomes`。
- **修改范围**：`backend/app/execution/worker.py`；`backend/app/approvals/service.py`；`backend/app/approvals/resume.py`；`backend/app/models/execution_job.py`；`backend/tests/test_worker_dispatch.py`；`backend/app/execution/jobs.py`；`backend/tests/test_approvals_extra.py`；`backend/tests/test_agent_slice_e2e.py`；`backend/tests/postgres/test_approval_worker.py（新）`。
- **实现与兼容**：用显式 action/kind handler 分派 agent_run 与 approval_resume；未知 kind 失败。审批恢复调用既有 resume 用例且只执行所批工具。对 run failed、awaiting_approval、completed 给出明确 job 结果；必要 waiting 状态与迁移同提交。
- **验收**：1）审批后不以空 goal 重启整个 Agent；2）未批准/已撤销/过期对象不执行；3）run failed 不显示 job succeeded，等待审批不报告交付完成；4）重复决定不重复执行。
- **验证**：`BE`、`M`、`PG`；test_approval_service.py / test_approvals_extra.py；test_agent_slice_e2e.py；新增 worker 驱动批准恢复、失败与暂停测试。
- **回退/停用**：暂停新恢复派发，已决定审批和恢复意图均保留；不退回进程内 fire-and-forget。

<a id="an-r04"></a>

## AN-R04 将续租和旧 worker 写入隔离接入执行

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-R02](01-foundation-execution.md#an-r02)、[AN-R03](01-foundation-execution.md#an-r03)。
- **建议提交**：`feat(worker): renew leases and fence execution writes`。
- **修改范围**：`backend/app/execution/worker.py`；`backend/app/execution/jobs.py`；`backend/app/ai/agents/service.py`；`backend/tests/postgres/test_job_leases.py`；`backend/app/approvals/resume.py`；`backend/tests/postgres/test_worker_lifecycle.py（新）`；`backend/tests/postgres/test_worker_shutdown.py（新）`。
- **实现与兼容**：统一数据库时间判定到期与租约；使用独立短事务周期续租；每步有副作用前及结果提交时验证当前 lease，失租停止推进。worker 优雅退出停止领取，给在途任务明确排空/取消期限。尚未经过持久任务与租约治理的编码委托在 durable 模式明确拒绝，AN-R07 接通后启用；legacy 兼容路径不受此门禁影响。
- **验收**：1）任务超过两个 lease 周期仍只执行一次；2）新 worker 接管后旧 token 不可写步骤/产物/终态；3）长模型调用不因占用主 session 阻断心跳。
- **验证**：`BE`、`PG`；真实双 worker、短 lease 与阻塞 Provider 故障注入；新增进程退出测试。
- **回退/停用**：停新派发并排空；不得取消 fencing 以恢复吞吐。

<a id="an-r05"></a>

## AN-R05 外部动作前持久化意图并限定可重放行为

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-R03](01-foundation-execution.md#an-r03)、[AN-R04](01-foundation-execution.md#an-r04)。
- **建议提交**：`feat(execution): persist tool intents and effect receipts`。
- **修改范围**：`backend/app/execution/checkpoints.py`；`backend/app/ai/agents/service.py`；`backend/app/ai/agents/runtime.py`；`backend/app/models/agent_run.py`；`backend/alembic/versions/（按需新迁移）`；`backend/app/approvals/resume.py`；`backend/app/execution/redaction.py（新）`；`backend/tests/postgres/test_tool_effect_receipts.py（新）`；`backend/tests/test_tool_receipts_migration.py（新）`；`backend/tests/test_agent_checkpoints.py`；`backend/tests/test_approvals_extra.py`；`backend/app/execution/worker.py`；`backend/tests/test_worker_dispatch.py`；`backend/tests/test_ai_agents_service_extra.py`；`backend/tests/test_ai_agents_runtime_extra.py`；`backend/tests/test_job_lineage_migration.py`。
- **实现与兼容**：以 run/attempt/step/operation_id/input_hash 形成步骤身份；执行前短事务提交意图，执行后持久结果。create 类 DB 写只有稳定操作回执才能标 idempotent；未知外部结果进入 reconciliation，恢复利用已完成步骤而非重新生成全部副作用。
- **验收**：1）kill 于外部写之前/之后可区分 intent 与 outcome；2）回放同一创建不会多建事项；3）同 operation_id 异参数拒绝；4）不保存隐藏推理，日志凭据脱敏。
- **验证**：`BE`、`M`、`PG`；test_agent_checkpoints.py；真实两个 session 的 crash window 用例。
- **回退/停用**：关闭自动重放；保留意图、结果和对账状态供人工处理。

<a id="an-r06"></a>

## AN-R06 将过期任务恢复分类接入 worker

- **优先级/差距**：P0；G01。状态：`verified`。
- **直接依赖**：[AN-R04](01-foundation-execution.md#an-r04)、[AN-R05](01-foundation-execution.md#an-r05)。
- **建议提交**：`fix(execution): classify expired work before reclaiming it`。
- **修改范围**：`backend/app/execution/recovery.py`；`backend/app/execution/jobs.py`；`backend/app/execution/worker.py`；`backend/app/execution/retry.py`；`backend/app/execution/input_identity.py（新）`；`backend/app/execution/checkpoints.py`；`backend/app/approvals/service.py`；`backend/app/models/agent_run.py`；`backend/alembic/versions/e8d6179f2a43_tool_effect_attempt.py（新）`；`backend/tests/test_recovery.py`；`backend/tests/postgres/test_recovery_claims.py（新）`；`backend/tests/postgres/test_approval_worker.py`；`backend/tests/postgres/test_job_leases.py`；`backend/tests/test_execution_retry.py`；`backend/tests/test_agent_checkpoints.py`；`backend/tests/test_worker_dispatch.py`；`backend/tests/test_tool_receipts_migration.py`；`backend/app/ai/agents/service.py`；`backend/app/ai/agents/runtime.py`。
- **实现与兼容**：claim 只领取已获准 pending 任务；过期任务先由恢复用例分类并 CAS 落库，不能在 claim 中无条件重领。完成结果复用；不确定外部效果保留待对账；安全恢复回放步骤，重试计数及退避持久。
- **验收**：1）外部写后断连不触发第二次写；2）活跃 lease 不被 recovery 抢走；3）重启后可恢复的任务继续原输入版本；4）已完成步骤和已拒绝任务不重复执行。
- **验证**：`BE`、`PG`；test_recovery.py；test_execution_retry.py；新增真实 PostgreSQL 恢复与领取竞态。
- **回退/停用**：停止自动重试，保留人工对账入口；不清空历史 attempt。

<a id="an-r07"></a>

## AN-R07 将编码运行纳入持久执行任务

- **优先级/差距**：P0；G01、G02。状态：`verified`。
- **直接依赖**：[AN-R01](01-foundation-execution.md#an-r01)、[AN-R03](01-foundation-execution.md#an-r03)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R06](01-foundation-execution.md#an-r06)。
- **建议提交**：`feat(code-agent): execute coding runs through durable jobs`。
- **修改范围**：`backend/app/code_agent/service.py`；`backend/app/code_agent/router.py`；`backend/app/code_agent/schemas.py`；`backend/app/execution/worker.py`；`backend/app/execution/jobs.py`；`backend/app/execution/checkpoints.py`；`backend/app/execution/recovery.py`；`backend/app/execution/retry.py`；`backend/app/ai/agents/drive_coding_agent.py`；`backend/app/ai/agents/service.py`；`backend/app/models/execution_job.py`；`backend/alembic/versions/f2a3b4c5d6e7_attempt_workspace.py（新）`；`backend/tests/test_code_agent.py`；`backend/tests/test_tool_receipts_migration.py`；`backend/tests/postgres/test_code_agent_worker.py（新）`；`backend/tests/postgres/test_worker_lifecycle.py`；`frontend/src/api/generated/schema.d.ts`。
- **实现与兼容**：注册 coding_run handler；CodingAgentRun 与 Job 原子创建；父 run 委托等待持久子任务结果，禁止依赖 _LIVE_RUNS 的存在。每 attempt 使用独立工作区，保留中断现场。
- **验收**：1）Web 退出后编码任务仍可由 worker 领取；2）父子 run 与工作项/仓库一致；3）相同委托只创建一个子 run；4）两个 attempt 不写同一工作目录。
- **验证**：`BE`、`API`、`PG`；HTTP→job→worker 集成测试；独立 session 父子运行/恢复测试；SQLite 目标组合 40 passed，PostgreSQL 全套 81 passed，迁移 3 passed；Ruff、Pyright、编译、前端 typecheck 通过。Git：`c5a277a`。
- **回退/停用**：只禁用新 coding 派发；在途任务保留 worker，legacy 记录只读兼容。

<a id="an-r08"></a>

## AN-R08 让实际 ACP 编码通过容器 Adapter 执行

- **优先级/差距**：P0；G02。状态：`verified`。
- **直接依赖**：[AN-R07](01-foundation-execution.md#an-r07)。
- **建议提交**：`feat(executor): run ACP sessions inside isolated containers`。
- **修改范围**：`.gitignore`；`backend/app/code_agent/acp_client.py`；`backend/app/code_agent/executors/base.py`；`backend/app/code_agent/executors/container.py`；`backend/app/code_agent/service.py`；`backend/app/core/config.py`；`backend/sandbox/Dockerfile（新）`；`backend/sandbox/README.md（新）`；`backend/tests/test_acp_client.py`；`backend/tests/test_config_production.py`；`backend/tests/test_container_executor.py`；`backend/tests/test_acp_container_integration.py（新）`。
- **实现与兼容**：为 ACP stdio 提供容器 transport，保证双向协议和退出码/日志可读；不是 docker run 后只 wait。显式 executor 配置选择 container/trusted_local，受管模式要求 container；固定镜像版本、非 root、唯一 workspace、只读根、资源与磁盘约束。
- **验收**：1）实际 mock ACP 子程序在容器完成一次工具往返；2）容器内无法读宿主哨兵或 socket；3）退出/超时有真实结果，workspace 产物归属正确；4）容器模式失败不静默退回宿主。
- **验证**：`BE`、`EXEC`；本地目标组合 73 passed，真实容器集成 3 passed（ACP 双向往返、文件隔离、退出码、停止超时及 durable worker）；真实 PostgreSQL coding worker 1 passed；Ruff、Pyright、编译通过。复跑：`RDTOOLS_RUN_CONTAINER_TESTS=1 uv run pytest -q tests/test_acp_container_integration.py`。Git：`f4305ca`。
- **回退/停用**：禁用新容器任务，保留已启动容器的精确取消与回收；trusted_local 仅显式开发环境。

<a id="an-r09"></a>

## AN-R09 实现不可绕过的出网限制与模型访问

- **优先级/差距**：P0；G02。状态：`verified`（代码与自动测试；外部模型 LIVE 仍未通过）。
- **直接依赖**：[AN-R08](01-foundation-execution.md#an-r08)。
- **提交**：`feat(sandbox): broker attempt-scoped model egress`（`9982884`）。
- **修改范围**：容器 executor、模型代理、sandbox 镜像、ACP/settings wiring、Compose Provider env 注入及可重复单测/容器探测。
- **实现与兼容**：使用独立 internal 网络和受控出口代理/模型凭据代理，使容器唯一允许出口在网络层受约束；容器使用 attempt 绑定短时凭据，不得到平台长效密钥。去掉 internal/allowed hosts 的 NO_PROXY 绕行，拒绝任意代理和 bridge 生产模式；首款 Provider 流式访问需可用。
- **验收**：1）允许模型端点可实际访问受控测试服务；2）忽略代理变量后直连公网/宿主/DB/metadata 均失败；3）DNS/重定向到私网、过期凭据和跨 attempt 凭据被拒；4）进程/日志/产物不含平台密钥。
- **验证**：`test_container_egress.py + test_model_proxy.py + test_config_production.py + test_acp_client.py + test_container_executor.py` 为 77 passed；`RDTOOLS_RUN_CONTAINER_TESTS=1 uv run --frozen --extra dev pytest -q tests/test_acp_container_integration.py` 为 4 passed（21.58 秒），实际 Docker 网络探针验证受控 SSE、直连公网/宿主数据库/metadata 均失败及密钥不入容器环境/日志/产物；Ruff、Pyright 0 errors / 0 warnings、compileall、Compose 配置解析与 `git diff --check` 通过。
- **验证边界**：`.env` 的模型调用曾在 30 秒超时，本次代理测试使用本地受控响应，未通过真实外部模型的端到端验收。Compose 当前只负责注入 Provider 配置；Docker CLI/daemon 和容器化 worker 的宿主目录映射留给 AN-R13。
- **回退/停用**：关闭联网编码；保留离线检查，不回退到开放网络。

<a id="an-r10"></a>

## AN-R10 以真实任务关联执行取消

- **优先级/差距**：P0；G01、G08。状态：`verified`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)、[AN-R04](01-foundation-execution.md#an-r04)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-R08](01-foundation-execution.md#an-r08)。
- **建议提交**：`fix(execution): cancel linked attempts before reporting completion`。
- **修改范围**：`backend/app/ai/agents/router.py`、`service.py`、`schemas.py`；`backend/app/execution/jobs.py`、`worker.py`、`retry.py`；`backend/app/code_agent/router.py`、`service.py`、`schemas.py`；取消 API、PostgreSQL worker 与真实容器集成测试。
- **实现与兼容**：由业务 run 关联查找 Job；可见权限不等于取消权限。活跃任务记录持久 `cancel_requested`，worker 独立观察并取消对应 ACP/container，进程清理完成后才写 `cancelled`；完成 CAS 与取消请求竞争时由数据库行状态决定胜者。父取消向活跃编码子任务传播；尚未领取的重试可直接取消，已取消任务不能由重试/恢复重新启动。
- **验收**：1）run_id 不等于 job_id 时仍取消正确对象；2）只读用户/其他项目不能取消；3）已取消任务不再写 PR 或被 retry/recovery 重启；4）cancel_requested 与 cancelled 是不同可查询事实。
- **验证**：取消 API、job/retry/recovery 与编码 run 消费方集合 82 passed；真实 PostgreSQL worker 生命周期 7 passed；真实 Docker ACP/container 集合 5 passed；Pyright 0 errors / 0 warnings、Ruff、compileall、`git diff --check` 通过。代码提交：`4a4c4c7`。
- **边界**：未重跑全后端或完整 PostgreSQL 套件；取消信号、attempt 记录与容器回收已在本地测试环境验证，不代表生产部署或外部模型 LIVE 验收。
- **回退/停用**：停止新执行，等待已请求取消任务收敛；保留取消标记。

<a id="an-r11"></a>

## AN-R11 从实际运行生产持久事件

- **优先级/差距**：P1；G01、G08。状态：`verified`（代码与自动测试；生产部署和外部模型 LIVE 未验收）。
- **直接依赖**：[AN-R03](01-foundation-execution.md#an-r03)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R10](01-foundation-execution.md#an-r10)。
- **建议提交**：`feat(execution): emit durable events from real run transitions`。
- **修改范围**：`backend/app/execution/events_stream.py`；`backend/app/ai/agents/service.py`；`backend/app/approvals/resume.py`；`backend/app/code_agent/service.py`；`backend/app/events/router.py`；`backend/app/ai/agents/router.py`；`backend/app/code_agent/router.py`；`backend/app/execution/worker.py`；相应 service、replay、approval 和容器测试。
- **实现与兼容**：Agent 与 ACP 编码运行的排队、开始、步骤、暂停、批准恢复、取消和终态现在进入 `run_events`。游标按整个 run 递增并标记 attempt；事务成功提交后才广播，回滚丢弃待发通知。重放 API 同时支持 Agent 与 CodeAgent，并沿用各自的运行可见权限；旧 SSE 消费者仍收到原事件字段并增加稳定 `id`/`seq`。
- **验收**：1）Web/通知重启后自 cursor 无遗漏重放；2）重复通知不重复事件，attempt 切换游标不冲突；3）事务回滚不广播成功结果；4）只读越权无法订阅/重放。
- **验证**：Agent 和 CodeAgent 真实 service 执行后可从新 session/API 按游标重放；覆盖 attempt 切换、审批恢复事件、越权回放拒绝和回滚不广播。73 个 SQLite/API/服务测试通过；PostgreSQL worker/编码/审批并发 12 个测试通过；ACP Docker 集成 5 个测试通过。Ruff、Pyright（0 errors / 0 warnings）、compileall 和 diff 检查通过。
- **回退/停用**：可停实时通知但保留数据库重放；不可删历史事件。

<a id="an-r12"></a>

## AN-R12 运行界面准确呈现恢复、断连与取消

- **优先级/差距**：P1；G08。状态：`todo`。
- **直接依赖**：[AN-R10](01-foundation-execution.md#an-r10)、[AN-R11](01-foundation-execution.md#an-r11)。
- **建议提交**：`fix(agent-ui): isolate cursors and reflect confirmed run state`。
- **修改范围**：`frontend/src/features/agent-runs/useAgentRunStream.ts`；`frontend/src/features/agent-runs/AgentRunExecutionPanel.tsx`；`frontend/src/__tests__/features/AgentRunExecution.test.tsx`。
- **实现与兼容**：按 run_id 重置/隔离 cursor 与异步请求，忽略旧 run 迟到响应；明确 stale/断连，重连重放；取消请求只展示处理中。提供 awaiting_approval/reconciliation/budget 阻塞原因与可用下一步，持续状态由服务器驱动。
- **验收**：1）A→B 切换不混事件且不跳过 B 的开头；2）终态停止无用轮询，刷新可继续读取；3）取消失败/处理中/已停止可区分；4）审批深链接能恢复正确 run。
- **验证**：`FE`；AgentRunExecution.test.tsx：竞态切换、断线重连、不同 attempt、取消未确认与确认。
- **回退/停用**：可回退新增控件，不能恢复本地伪造 terminal 状态。

<a id="an-r13"></a>

## AN-R13 交付可运行的 worker 和产物持久部署

- **优先级/差距**：P0；G01、G02。状态：`todo`。
- **直接依赖**：[AN-R06](01-foundation-execution.md#an-r06)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-R10](01-foundation-execution.md#an-r10)、[AN-R11](01-foundation-execution.md#an-r11)、[AN-I05](02-intent-specs.md#an-i05)、[AN-C04](05-economics.md#an-c04)。
- **建议提交**：`feat(deploy): ship durable workers and persistent execution storage`。
- **修改范围**：`compose.yaml`；`backend/Dockerfile`；`backend/app/core/config.py`；`backend/app/core/observability/health.py`；`docs/deployment.md`；`deploy/sandbox/`。
- **实现与兼容**：加入独立 worker、明确的 executor 管理面与共享 workspace/artifact 卷，保持 Web 无容器管理权限；rootless/受控运行器的宿主信任边界写清。生产检查配置与镜像兼容，健康检查包含 worker 心跳/队列等待。通过门禁后才启用 durable 开关。
- **验收**：1）全新环境按文档能实际运行持久任务；2）重建 Web/worker 后产物可读、任务可恢复；3）备份同时包含数据库与产物且对应哈希可核对；4）生产不允许无 worker 却接受 durable 任务。
- **验证**：`BE`、`OPS`、`EXEC`；生产配置测试；Compose 非秘密测试配置验证；隔离栈重启/卷保留 smoke。
- **回退/停用**：先停止新派发，排空/取消再回滚进程；保留卷和新数据，禁自动 downgrade。

<a id="an-r14"></a>

## AN-R14 按执行者容量控制真实派发

- **优先级/差距**：P2；G01。状态：`todo`。
- **直接依赖**：[AN-R04](01-foundation-execution.md#an-r04)、[AN-R07](01-foundation-execution.md#an-r07)、[AN-C04](05-economics.md#an-c04)。
- **建议提交**：`feat(execution): enforce actor capacity when admitting jobs`。
- **修改范围**：`backend/app/execution/jobs.py`；`backend/app/sprints/capacity.py`；`backend/app/models/executor_capacity.py`；`backend/tests/test_capacity.py`。
- **实现与兼容**：复用现有 capacity，用 executor/project 的并发槽与任务预算决定 admission；明确无配置默认值。释放与回收槽位受租约保护；人类评审容量只影响排期/建议，不冒充已执行的硬限额。
- **验收**：1）双 worker 下同执行者不超过并发上限；2）崩溃/取消后槽位可恢复且不双释放；3）不同执行者或迭代的预算不被最小值误伤；4）排队有结构化原因且可见。
- **验证**：`BE`、`PG`；test_capacity.py；新增 PostgreSQL admission/lease 竞争测试。
- **回退/停用**：收紧默认并发为 1，保留等待任务，不强制启动超额任务。
