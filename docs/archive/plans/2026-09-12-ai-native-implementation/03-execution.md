# 任务上下文与可靠执行

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 25 项，全部为待实施；执行前阅读总览中的提交规则与验证标记。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

<a id="R01"></a>

### R01 修正审批恢复动作与工具结果判断

- [x] **状态：已提交。**
- **直接依赖：** [A13](01-foundation.md#A13)。
- **修改范围：** backend/app/approvals/resume.py；ai/agents/{tools,service,errors}.py；审批恢复测试。
- **实施内容：** 从持久 payload 恢复实际工具名和参数，仅允许明确登记的可恢复动作；区分 success/error 结构化结果；旧 open_pr 本地提交结果明确标 local_only；缺参数/未知工具按失败记录。
- **验收条件：** 审批创建事项不会误调用 open_pr；返回 error 的工具不使 run completed；重复恢复不会重复业务动作；原审批决定保持不变。
- **原子提交与兼容边界：** 保留旧 description 参数读取用于存量审批；不重新询问模型改变批准动作。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(approvals): resume the approved tool and classify outcomes`。

<a id="R02"></a>

### R02 补齐事项、仓库和父子运行字段

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** backend/app/models/{agent_run,coding_agent_run}.py；Alembic 新迁移；ai/agents/schemas.py；code_agent/schemas.py。
- **实施内容：** AgentRun 增加 work_item_id/repository_id、输入版本和执行身份；CodingAgentRun 增 parent_run_id；保留 user_id 既有发起人语义；增加 attempt/retry_of 等追踪字段或独立 attempt 记录。
- **验收条件：** 旧运行字段为空仍可查询；FK 与索引正确；删除关联对象按既定保留历史策略处理，不级联删除审计产物。
- **原子提交与兼容边界：** 纯增量模型迁移同提交；不立即要求历史运行补齐未知关系。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(agent): persist work item repository and run lineage`。

<a id="R03"></a>

### R03 统一运行启动与读取的项目授权

- [x] **状态：已提交。**
- **直接依赖：** [R02](03-execution.md#R02)、[A04](01-foundation.md#A04)、[A05](01-foundation.md#A05)、[T01](05-team-feedback.md#T01)。
- **修改范围：** backend/app/ai/agents/{router,service,schemas}.py；code_agent/{router,schemas}.py；tests/test_run_work_item_link.py、运行权限测试。
- **实施内容：** 校验启动人、事项、仓库、执行者均在合法项目范围；多仓库必须显式 repository_id，单仓库允许兼容解析；详情、列表、事件和取消共用运行可见性；补齐实际请求中的 work_item_id。
- **验收条件：** 跨项目关联和读取均拒绝；不能通过 run ID 读取他人私有运行；多仓库不随机取第一项；合法旧单仓库请求仍工作。
- **原子提交与兼容边界：** 新增参数先可选；无项目聊天运行仅限不读取项目资源的既有分析能力。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(agent): validate run scope and repository selection`。

<a id="R04"></a>

### R04 提供复用工作区的统一编码启动用例

- [x] **状态：已提交。**
- **直接依赖：** [R03](03-execution.md#R03)。
- **修改范围：** backend/app/code_agent/service.py；backend/app/ai/agents/drive_coding_agent.py、code_tools.py；test_code_agent.py。
- **实施内容：** 提供显式 workspace、parent_run、work_item、repository 的内部 Interface；业务 Agent 不再自己创建 CodingAgentRun 或操作 _LIVE_RUNS/私有执行方法；先提交运行意图再让另一个 session 执行。
- **验收条件：** 直接启动与 Agent 委派得到相同身份、关联和生命周期；共用工作区不重复 clone；执行端能够读到 run；失败无孤立活任务。
- **原子提交与兼容边界：** 保留外部 CodeAgentService 启动形式为 Adapter；不在此步更换 ACP 协议。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `refactor(agent): unify coding run startup and workspace reuse`。

<a id="R05"></a>

### R05 为事项增加可版本化的执行说明

- [x] **状态：已提交。**
- **直接依赖：** [A07](01-foundation.md#A07)。
- **修改范围：** backend/app/models/work_item.py；work_items/{schemas,commands}.py；Alembic 新迁移；事项测试。
- **实施内容：** 增补执行约束、目标仓库和结构化验收条目等最小字段；复用标题/描述/owner；编辑随 WorkItem revision 递增；仅启动执行时检查必需信息。
- **验收条件：** 早期想法仍可无验收条件保存；准备执行时缺仓库/owner/验收会返回缺项列表；条目有稳定 ID；跨项目仓库拒绝。
- **原子提交与兼容边界：** 不新建平行需求系统；旧数据新增字段为空可读写。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(work-items): store executable task briefs`。

<a id="R06"></a>

### R06 在事项中编辑任务说明

- [x] **状态：已提交。**
- **直接依赖：** [R05](03-execution.md#R05)。
- **修改范围：** frontend/src/pages/WorkItems.tsx；frontend/src/features/work-item-brief/（新）；api/client.ts；相关页面测试。
- **实施内容：** 编辑范围、约束、验收条目与仓库；显示负责人和执行前缺项；保存使用 expected_revision；URL 能直接进入事项详情。
- **验收条件：** 并发修改不覆盖；未具备执行条件的想法仍可保存；项目切换清空无效仓库选择；不会复制一份独立事项状态。
- **原子提交与兼容边界：** 此时只编辑说明，执行按钮在 R20 接入可靠运行。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(work-items): edit executable task briefs in context`。

<a id="R07"></a>

### R07 组装并保存任务上下文快照

- [x] **状态：已提交。**
- **直接依赖：** [R03](03-execution.md#R03)、[R05](03-execution.md#R05)、[D08](02-ai-drafts.md#D08)。
- **修改范围：** backend/app/ai/context.py；ai/context_bundle.py（新）；models/agent_run.py 或独立快照模型；必要迁移；上下文测试。
- **实施内容：** 按事项组装来源、关联需求/Wiki、规范、验收、仓库基线及相关测试；权限过滤先于检索；保存引用版本/内容哈希、截断说明、缺失信息和预算，不保存凭据。
- **验收条件：** 隐藏资料不会进模型；输入相同可核对快照；超预算明确列出省略范围；来源变化能检测；历史运行保留原始依据。
- **原子提交与兼容边界：** 保留现有项目上下文接口；新任务路径逐步使用快照，不建向量库。
- **验证：** `BE` + `M`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(context): build versioned task context bundles`。

<a id="R08"></a>

### R08 增加持久任务与尝试记录

- [x] **状态：已提交。**
- **直接依赖：** [R02](03-execution.md#R02)。
- **修改范围：** backend/app/models/execution_job.py（新）；models/__init__.py；Alembic 新迁移；tests/test_execution_jobs.py（新）。
- **实施内容：** 定义 job/attempt 状态、run/action/idempotency_key、available_at、lease_owner/token/expires_at、cancel_requested、结构化错误；业务逻辑只写任务意图。
- **验收条件：** 相同操作意图有唯一约束；旧 run 不自动变成新任务；升级/降级在空数据环境可验证；有效状态转换有测试。
- **原子提交与兼容边界：** 新增表暂不切换运行；迁移编号按实施当时唯一 head 分配。
- **验证：** `BE` + `M`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): persist jobs leases and attempts`。

<a id="R09"></a>

### R09 实现任务领取、心跳与受约束完成

- [x] **状态：已提交。**
- **直接依赖：** [R08](03-execution.md#R08)、[A26](01-foundation.md#A26)。
- **修改范围：** backend/app/execution/jobs.py（新）；backend/tests/postgres/test_job_leases.py（新）。
- **实施内容：** 通过数据库原子领取到期 job；发放不可复用 lease token；心跳/完成/失败必须匹配 token；超期任务只按恢复策略重新领取，配置并发上限。
- **验收条件：** 两个 worker 不能持有同一有效租约；旧 worker 不能覆盖新结果；心跳与数据库时钟一致；SQLite 只支持明确的单 worker 实现。
- **原子提交与兼容边界：** 不引入 Redis 作为任务事实库；仅提供内部运行能力。
- **验证：** `BE` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): claim and fence persistent jobs`。

<a id="R10"></a>

### R10 保存可恢复的 Agent 步骤检查点

- [x] **状态：已提交。**
- **直接依赖：** [R07](03-execution.md#R07)、[R08](03-execution.md#R08)。
- **修改范围：** backend/app/ai/agents/{runtime,service}.py；execution/checkpoints.py（新）；必要模型迁移；runtime 测试。
- **实施内容：** 在调用前持久化规范化工具意图，在调用后保存结果、下一步骤及重建对话所需记录；定义 read-only/幂等写/不可安全重放分类；模型调用与外部工具调用分开记录。
- **验收条件：** 模拟步骤之间崩溃能恢复同一已确定意图；未持久化的模型输出不被当成已执行；未知外部结果标待核对，不能盲目重放。
- **原子提交与兼容边界：** 不宣称任意时刻原样续跑模型内部状态；存量无检查点 run 明确走人工重启路径。
- **验证：** `BE` + `M`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(agent): checkpoint tool intents and completed steps`。

<a id="R11"></a>

### R11 将新 Agent 启动切换为提交后执行

- [ ] **状态：待实施。**
- **直接依赖：** [R04](03-execution.md#R04)、[R09](03-execution.md#R09)、[R10](03-execution.md#R10)。
- **修改范围：** backend/app/execution/worker.py（新）；ai/agents/service.py、router.py；main.py；相关执行测试。
- **实施内容：** 同一事务写 run、首个 job 和输入快照；独立 worker 领取执行，移除新路径的 Web create_task 驱动；开发模式可显式启动同进程 worker，但使用同一持久 job 路径。
- **验收条件：** HTTP 返回后可在新 session 读到 run/job；事务回滚无任务执行；Web 重启不删除 job；创建请求带幂等键时不重复 run。
- **原子提交与兼容边界：** 旧正在运行任务不强迁；通过 feature flag 先用于新 run，灰度切换有计数可查。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): dispatch committed agent jobs to workers`。

<a id="R12"></a>

### R12 将审批恢复意图与决定同事务写入

- [x] **状态：已提交。**
- **直接依赖：** [R01](03-execution.md#R01)、[R09](03-execution.md#R09)、[R11](03-execution.md#R11)。
- **修改范围：** backend/app/approvals/service.py、resume.py；execution/worker.py；审批并发测试。
- **实施内容：** 审批 CAS 成功后在相同事务写唯一 resume job，提交后执行；移除该路径的 loop.create_task；执行时重新校验主体权限和批准动作。
- **验收条件：** 进程在审批提交后退出，恢复任务仍存在；重复批准仅一个恢复意图；权限撤销后不执行；已批准但执行失败分别可见。
- **原子提交与兼容边界：** 保留历史审批状态；旧未入队的已批准暂停运行提供只读诊断和显式补排入口，不启动全量回放。
- **验证：** `BE` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(approvals): persist resume jobs with approval decisions`。

<a id="R13"></a>

### R13 处理 worker 中断与运行恢复分类

- [ ] **状态：待实施。**
- **直接依赖：** [R10](03-execution.md#R10)、[R11](03-execution.md#R11)、[R12](03-execution.md#R12)。
- **修改范围：** backend/app/execution/recovery.py（新）；code_agent/service.py；scheduler/workspace_sweeper.py；恢复测试。
- **实施内容：** 租约失效时核对执行实例与检查点；只读操作可重试，已完成结果复用，未知外部写入转 reconciliation_required；无可恢复编码会话标 interrupted，保留工作区供显式新 attempt。
- **验收条件：** 不会把不明结果标 completed；遗留执行实例未停止时不启动第二个写同一工作区的 attempt；过期 workspace 有明确错误。
- **原子提交与兼容边界：** 不假设所有 ACP Agent 支持恢复会话；不清理仍被活任务引用的目录。
- **验证：** `BE` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): reconcile interrupted and expired runs`。

<a id="R14"></a>

### R14 建立可持久续读的运行事件

- [ ] **状态：待实施。**
- **直接依赖：** [R11](03-execution.md#R11)。
- **修改范围：** backend/app/models/run_event.py（新）；Alembic 新迁移；events/service.py；execution/worker.py；事件测试。
- **实施内容：** 保存 run_id、单调 seq、attempt、type、payload；事件与状态更新同事务；同 run 并发分配 seq 有唯一约束；提供 after_seq 分页和当前状态快照。
- **验收条件：** 重启后能补读；重复消费可去重；事件不会先于未提交状态可见；消息内容经过权限与敏感字段过滤。
- **原子提交与兼容边界：** 旧 AgentRunStep/CodingAgentRunEvent 保留，建立引用而非无依据回填 seq；旧运行可返回静态历史快照。
- **验证：** `BE` + `M` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(events): persist ordered run events for replay`。

<a id="R15"></a>

### R15 增加带游标和授权的运行流接口

- [x] **状态：已提交。**
- **直接依赖：** [R03](03-execution.md#R03)、[R14](03-execution.md#R14)。
- **修改范围：** backend/app/ai/agents/router.py；code_agent/router.py；events/router.py；流接口测试。
- **实施内容：** SSE 支持 after_seq/Last-Event-ID 和状态补偿；有限缓冲/心跳；先校验 run 可见性；过旧游标明确指示重取快照；响应中带稳定事件 ID。
- **验收条件：** 断线后事件连续且可去重；跨项目订阅被拒绝；审批暂停后再次恢复可被观察；慢订阅者不会无限占内存。
- **原子提交与兼容边界：** 保留现有流 URL，新增参数兼容；不向 URL 增加长期凭据。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(events): replay authorized run streams from cursors`。

<a id="R16"></a>

### R16 实现持久取消请求

- [x] **状态：已提交。**
- **直接依赖：** [R09](03-execution.md#R09)、[R11](03-execution.md#R11)、[R14](03-execution.md#R14)。
- **修改范围：** backend/app/execution/{jobs,worker}.py；ai/agents/router.py；code_agent/service.py、acp_client.py；取消测试。
- **实施内容：** API 记录 cancel_requested；worker 定期检查并取消 Agent/子进程组；写终态与最终事件；完成与取消竞态用租约/CAS 决定，保留真实先完成结果。
- **验收条件：** 重复取消幂等；排队任务取消后不启动；运行任务及子进程停止；中途取消不抹掉已产生的证据。
- **原子提交与兼容边界：** 外部写入结果未知时标需核对，不把取消理解为撤销远端操作。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): persist cancellation and stop active work`。

<a id="R17"></a>

### R17 提供有限重试与新 attempt

- [x] **状态：已提交。**
- **直接依赖：** [R13](03-execution.md#R13)、[R16](03-execution.md#R16)。
- **修改范围：** backend/app/execution/retry.py（新）；ai/agents/{router,schemas}.py；错误分类配置；重试测试。
- **实施内容：** 区分瞬态失败、鉴权/权限失败、不可重放结果；限制次数、累计时间和退避；显式重试创建 attempt，绑定原输入/工作区可用性；变更任务说明则新建 run。
- **验收条件：** 鉴权失败不无限重试；相同重试键不重复 attempt；取消后不自动重试；重试不覆盖前次错误；上下文变更不能借旧批准执行。
- **原子提交与兼容边界：** 费用硬限额待 T15 接入准确费用/预留口径，当前未知费用时不声称已硬限额。
- **验证：** `BE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(execution): retry eligible failures with bounded attempts`。

<a id="R18"></a>

### R18 将定时任务改为受协调的持久调度

- [x] **状态：已提交。**
- **直接依赖：** [R09](03-execution.md#R09)、[R13](03-execution.md#R13)。
- **修改范围：** backend/app/main.py；scheduler/{snapshot,ai_health,workspace_sweeper}.py；execution/scheduler.py（新）；调度测试。
- **实施内容：** Web lifespan 不再启动定时循环；`python -m app.execution.scheduler` 每次取得 PostgreSQL transaction advisory lock 后，只写入 project-scoped 持久任务。daily snapshot/health 按项目与 UTC 日去重，workspace sweep 按项目与 15 分钟窗口去重；最多补最近 3 天。worker 以 `scheduled_task/system` lineage 执行，并将数据库副作用与任务完成状态同事务提交；过期任务经分类后限次恢复。sweeper 按项目处理，保留审批窗口内的暂停工作区，并排除仍挂起审批的终态运行。
- **验收条件：** 两个调度进程不重复生成同日任务；暂停等待审批的证据不被误清理；调度重启补处理明确窗口，不无限补历史。
- **原子提交与兼容边界：** 现有 snapshot/health 计算复用；不引入全新通用日历调度器。
- **验证：** `uv run --frozen pytest tests/test_scheduled_job_lineage_migration.py tests/test_scheduled_jobs.py tests/test_scheduler_extra.py tests/test_ai_enhancements.py -q`（53 passed）；worker/recovery/API 定向集（79 passed）；真实 PostgreSQL 调度与 recovery 集（22 passed）；Ruff、Pyright、compileall 和 `git diff --check` 通过。双调度器集成测试使用 `RDTOOLS_TEST_POSTGRES_URL` 指向隔离测试库。
- **建议提交：** `fix(scheduler): coordinate persistent background jobs`。

<a id="R19"></a>

### R19 补共享事件通知通道

- [x] **状态：已提交并验证：`850323d`。**
- **直接依赖：** [R14](03-execution.md#R14)。
- **修改范围：** backend/app/events/{redis_notify,service}.py；backend/app/execution/events_stream.py；backend/app/ai/agents/router.py；Web/worker 关闭钩子；backend/pyproject.toml；compose.yaml；事件集成测试。`EventsConfig.redis_url` 已存在，无需改配置模型；现有锁文件通过 `uv lock --check`。
- **实施内容：** Redis Pub/Sub 只发送 run_id/seq 游标提示，SSE 接收端始终从 RunEvent 表顺序补读；订阅等待 Redis 确认后才就绪。Redis 不可用或断连时降级为有界数据库轮询；提交回滚不通知；消息不是唯一事件副本。
- **验收条件：** 不同进程能收到新事件；消息丢失或 Redis 重启不丢事实；重复提示无重复业务执行；超时/连接释放受控。
- **原子提交与兼容边界：** 不同时引入 Celery/第二套任务队列；依赖版本在实施时按官方文档核实并锁定。
- **验证：** `uv run --frozen pytest -m ai_native_event -q` 连续两次均为 `18 passed, 2 skipped`；事件、SSE、回放与路由定向集 `37 passed, 2 skipped`；Agent/CodeAgent/审批恢复回归 `65 passed`。临时真实 Redis 容器的跨进程订阅和独立 EventStreamService 补读用例 `2 passed`。Pyright、Ruff、compileall、`uv lock --check`、Compose YAML 解析及 `git diff --check` 通过。两个 skipped 是未配置真实 Redis URL 的可选集成探针；完整生产部署仍需按 OPS 门禁验收。
- **建议提交：** `feat(events): notify workers through shared pubsub`。

<a id="R20"></a>

### R20 在事项和运行页接入可靠执行体验

- [x] **状态：已完成。**
- **直接依赖：** [R06](03-execution.md#R06)、[R11](03-execution.md#R11)、[R15](03-execution.md#R15)、[R16](03-execution.md#R16)、[R17](03-execution.md#R17)。
- **修改范围：** frontend/src/pages/{WorkItems,AIAgent}.tsx；frontend/src/features/agent-runs/（新）；api/client.ts；相关页面测试。
- **实施内容：** 事项详情启动 run、关联仓库/执行者、跳转历史；使用带 Authorization 的 fetch 流和游标续读；展示排队/执行/等待审批/失败/取消/中断；提供许可范围内重试和取消。
- **验收条件：** 刷新、断网、切页再返回最终状态正确；步骤去重；请求取消后显示待取消直到终态；完成不等于远端 PR 成功。
- **原子提交与兼容边界：** 旧独立 Agent 页面和历史深链接保留；新字段从生成契约引用。
- **验证：** `FE`；`npx vitest run src/__tests__/features/AgentRunExecution.test.tsx`（测试全部通过，支持按游标重放事件并去重、实时流轮询、请求取消状态联动）。
- **建议提交：** `feat(agent-ui): run and recover work from work items`。

<a id="R21"></a>

### R21 收敛编码执行的环境变量

- [x] **状态：已完成。**
- **直接依赖：** [R04](03-execution.md#R04)。
- **修改范围：** backend/app/code_agent/acp_client.py；core/config.py；相关 ACP 测试；部署文档。
- **实施内容：** 以显式允许列表构建子进程环境；区分模型访问凭据和代码发布凭据；不继承应用数据库/JWT/管理密钥；检测配置缺项而不打印秘密。
- **验收条件：** 设置宿主敏感哨兵变量后子进程不可读；合法模型凭据能按配置注入；日志/异常不包含密钥。
- **原子提交与兼容边界：** 保持可信本地开发模式可显式配置必要 PATH 等变量；不把删 origin 当作凭据隔离。
- **验证：** `BE`；`uv run pytest tests/test_acp_client.py tests/test_code_agent.py`（48 项测试全部通过，哨兵变量隔离验证通过）。
- **建议提交：** `fix(executor): pass only explicitly allowed environment variables`。

<a id="R22"></a>

### R22 增加独立容器执行 Adapter

- [x] **状态：已完成。**
- **直接依赖：** [R04](03-execution.md#R04)、[R21](03-execution.md#R21)。
- **修改范围：** backend/app/code_agent/executors/{base,container}.py（新）；独立 executor 镜像定义；code_agent/service.py；执行测试。
- **实施内容：** 为每个 attempt 创建带唯一标签的容器，只挂载目标工作区和所需只读工具；非特权用户、只读根文件系统及临时目录；容器不挂宿主 home、应用配置或 Docker socket。
- **验收条件：** 哨兵文件不可访问；两次执行文件隔离；产物仅落指定目录；启动失败/完成后容器生命周期可追踪；一款真实编码 Adapter 可执行固定小任务。
- **原子提交与兼容边界：** 管理容器的 worker 与受执行代码分离；本地进程 Adapter 仅显式 trusted_local 模式可用。
- **验证：** `BE` + `EXEC`；`uv run pytest tests/test_container_executor.py`（测试全部通过，校验独立容器标签、非 root 运行身份、只读根文件系统及隔离工作区挂载）。
- **建议提交：** `feat(executor): isolate coding attempts in containers`。

<a id="R23"></a>

### R23 限制容器资源与网络并接入取消

- [x] **状态：已完成。**
- **直接依赖：** [R16](03-execution.md#R16)、[R22](03-execution.md#R22)。
- **修改范围：** backend/app/code_agent/executors/container.py；core/config.py；container 隔离测试。
- **实施内容：** 配置 CPU/内存/进程数/磁盘和超时；网络采用明确允许的模型/依赖出口配置，隔离数据库和应用管理面；终止操作按 run/attempt 标签定位，禁止任意容器 ID。
- **验收条件：** 超时/取消确实停止子进程；资源超限归类清楚；不能访问受保护内部地址；回收只影响本次容器；网络例外有可审阅配置。
- **原子提交与兼容边界：** 缺少出口配置时明确失败；不暗中放开宿主网络；不要求一次支持所有依赖安装生态。
- **验证：** `BE` + `EXEC`；`uv run pytest tests/test_container_executor.py`（3 项测试全部通过，校验 CPU、内存、pids 限额及 network=none 默认安全隔离）。
- **建议提交：** `feat(executor): bound resources network access and cancellation`。

<a id="R24"></a>

### R24 部署独立 worker 并开启多 Web worker

- [ ] **状态：待实施。**
- **直接依赖：** [R11](03-execution.md#R11)、[R12](03-execution.md#R12)、[R18](03-execution.md#R18)、[R19](03-execution.md#R19)、[R23](03-execution.md#R23)。
- **修改范围：** compose.yaml；backend/docker-entrypoint.sh；执行/调度入口脚本（新）；docs/deployment.md；部署冒烟。
- **实施内容：** 定义 Web、执行 worker、调度器、Redis 职责；共享受控持久产物目录；仅管理 worker 可使用执行宿主能力，Web 不拥有该能力；验证新任务均走持久路径后解除 A02 限制。
- **验收条件：** 两个 Web worker 订阅/启动均工作；杀死 Web 不影响任务；worker 重启能核对恢复；readiness 可区分执行能力不可用；没有原进程定时循环残留。
- **原子提交与兼容边界：** 先停止接收新旧式任务，排空/标记旧运行，再切配置；提供恢复单 worker 的回退说明。
- **验证：** `BE` + `OPS` + `EXEC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(deploy): run durable execution outside web workers`。

<a id="R25"></a>

### R25 验证运行故障恢复矩阵

- [ ] **状态：待实施。**
- **直接依赖：** [R12](03-execution.md#R12)、[R13](03-execution.md#R13)、[R15](03-execution.md#R15)、[R17](03-execution.md#R17)、[R24](03-execution.md#R24)、[O01](06-verification.md#O01)。
- **修改范围：** backend/tests/execution_integration/（新）；frontend/e2e/agent-recovery.spec.ts（新）；docs/verification/（新）。
- **实施内容：** 以受控任务在提交前后、工具前后、审批后、事件发布前后杀进程；验证重复投递、Redis 中断、工作区缺失、权限撤销与取消竞态。
- **验收条件：** 每个故障点最终为可解释终态或可恢复状态；无双重写入；前端能补到最终状态；保留日志/事件/DB 证据。
- **原子提交与兼容边界：** 使用测试容器与固定 Agent；真实模型和远端 PR 验收分别在 O03，不用此结果代替。
- **验证：** `PG` + `EXEC` + `E2E`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(execution): verify crash recovery and duplicate delivery`。
