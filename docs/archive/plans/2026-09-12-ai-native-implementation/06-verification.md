# 跨模块验证、真实验收与发布准备

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 7 项：O01/O02 已提交，O03–O07 待实施。下方另附 I05 的补充回归证据，不计入 O 任务数量。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

## I05：运行输入、worker 授权与检索范围回归（2026-09-27）

本轮集成验证固定三个边界：创建/重试必须沿用当时保存的事项快照；worker 在工具或 ACP 执行前重新求当前身份、key scope 与项目权限的交集；上下文检索先限制项目范围，事项文字不能扩大允许动作。

测试覆盖 Agent 和 CodeAgent 的创建及重试输入、key scope 在运行中收窄、审批等待期间撤销 key、CodeAgent 在 key 撤销后不读取冻结事项或启动 ACP，以及 scope 外项目在读取 Wiki 前被拒绝。测试只用固定响应和 mock ACP，不代表真实模型质量验收。

在 `backend/` 下重复执行以下命令，可单独验证 I05 关键边界：

```bash
uv run --frozen pytest -m ai_native_i05 -q
```

2026-09-27 记录：该命令连续两次各 **17 passed, 2770 deselected**。完整受影响文件集 `tests/test_context_bundle.py tests/test_execution_context.py tests/test_worker_dispatch.py tests/test_code_agent.py tests/test_execution_retry.py` 为 **79 passed**；新增 `tests/test_frozen_run_migration.py` 再通过，六个目标文件合计 **80 passed**。迁移测试从当前父 revision `ad6d0209c56b` 的最小 schema 出发，升级、降级并再次升级；同时断言两张 run 表的快照字段、索引和外键。`ruff check`、`compileall` 与 `git diff --check` 通过，Alembic 只有单一 head `fa17b30182ce`。实现提交：`c7ebb5a`。

2026-09-28 复跑：新增 `ai_native_i05` pytest marker，覆盖 Agent/CodeAgent 创建与重试冻结输入、worker 副作用前重授权、审批时撤销 key，以及 API-key 多项目 scope 下检索允许/拒绝路径；连续两次均为 **10 passed**。I05 六文件集（含目标迁移的升级/降级/再升级）为 **82 passed**。完整后端 PostgreSQL gate 未由这组 SQLite 测试替代。

同日的事件回归 `uv run --frozen pytest -m ai_native_event -q` 连续两次各 **18 passed, 2 skipped, 2814 deselected**；两个 skip 是需要显式 `RDTOOLS_TEST_REDIS_URL` 的真实 Redis 探针。临时 Redis 容器上的跨进程通知与独立 EventStreamService 补读另为 **2 passed**。以上使用固定响应/mock ACP，不构成真实模型或生产 PostgreSQL 验收。

R19 共享事件通知提交 `850323d`。本地真实 Redis 跨进程探针验证订阅确认、游标通知与数据库补读；默认回归仍可在未配置 Redis 时降级并通过。

迁移验证边界：空 SQLite 数据库的完整历史链在既有 `ad6d0209c56b` revision 尝试删除字段默认值时触发 SQLite 不支持的 `ALTER COLUMN ... DROP DEFAULT`，因此本轮没有把完整 SQLite 链或 PostgreSQL migration gate 标为通过。I05 迁移回归从该父 revision 直接测试新增迁移，真实 PostgreSQL 验收仍未完成。

<a id="O01"></a>

### O01 增加真实前后端浏览器测试基础

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** frontend/playwright.config.ts（新）；frontend/e2e/fixtures/（新）；package.json、package-lock.json；后端测试启动入口；CI。
- **实施内容：** 为独立测试数据库启动真实前后端；通过测试专用配置注入固定 AI 响应，生产配置不得启用；创建隔离用户/项目；提供 test:e2e 命令和失败截图/trace。浏览器行为栈用当前 ORM metadata 建表，Alembic 历史迁移由单独迁移门禁验证。
- **验收条件：** 最小登录→事项读取用例通过；测试环境不访问业务数据库/真实模型；失败保留可诊断材料；测试入口无法被生产配置误开。
- **原子提交与兼容边界：** 新增测试基础，不替换现有 Vitest/pytest；浏览器依赖版本在实施时核实并锁定。
- **验证：** `BE` + `FE` + `E2E` + `OPS`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(e2e): run the application against isolated browser fixtures`。

<a id="O02"></a>

### O02 验证可日常使用的研发主链

- [x] **状态：已提交。**
- **直接依赖：** [A20](01-foundation.md#A20)、[A22](01-foundation.md#A22)、[A23](01-foundation.md#A23)、[A25](01-foundation.md#A25)、[A26](01-foundation.md#A26)、[A27](01-foundation.md#A27)、[D07](02-ai-drafts.md#D07)、[O01](06-verification.md#O01)。
- **修改范围：** frontend/e2e/main-delivery-chain.spec.ts（新）；docs/verification/main-chain.md（新）。
- **实施内容：** 真实浏览器操作项目→来源/事项→人工排期→测试草稿编辑采纳→测试失败→缺陷回链→人工发布记录；覆盖刷新、权限拒绝和请求失败后的恢复。
- **验收条件：** 同一条事项能够从来源追到发布记录；需要的关键状态不靠直接数据库修改；固定响应测试与手工验收步骤分别记录。
- **原子提交与兼容边界：** 可在完整 Agent 运行和 SDLC 扩展完成前交付；这里不要求真实模型/远端 PR。
- **验证：** `E2E` + `FULL`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(delivery): verify the daily development lifecycle`。

2026-09-28 复跑：D19 更新了 O02 的事项入口为“持久 PO 草稿→保存审阅版本→采纳”，`ai-drafts.spec.ts` 的 2 个场景与 `main-delivery-chain.spec.ts` 合跑 **3 passed**；覆盖从采纳响应取正式事项 ID，避免误选隔离栈的种子/其他用例事项。

<a id="O03"></a>

### O03 记录真实团队一次完整迭代的验收

- [ ] **状态：待实施。**
- **直接依赖：** [O02](06-verification.md#O02)。
- **修改范围：** docs/verification/dogfood-iteration-01.md（新）。
- **实施内容：** 选择实际试用团队与迭代，记录数据窗口、事项范围、负责人和验收记录；收集必须回退表格/聊天补状态的环节，转成具体缺口任务；保留脱敏证据。
- **验收条件：** 至少一个实际迭代走完既定主链，关键状态在平台可追溯；遗留问题逐项记录，不把浏览器脚本或示例数据当真实团队使用。
- **原子提交与兼容边界：** 此为实际使用/证据任务，不是编码门禁；未取得团队/时间窗口时标 waiting_external，不阻止独立代码任务。
- **验证：** `LIVE` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(dogfood): record a real iteration acceptance`。

<a id="O04"></a>

### O04 验证一款真实 Agent 到真实 PR 的交付

- [ ] **状态：待实施。**
- **直接依赖：** [P18](04-delivery.md#P18)、[R25](03-execution.md#R25)、[T01](05-team-feedback.md#T01)。
- **修改范围：** docs/verification/agent-to-pr-live.md（新）；必要的外部 Adapter 契约回归。
- **实施内容：** 使用获准的隔离测试仓库、一款实际编码工具和模型执行小任务；人审查并批准，确认远端 PR/commit/CI；验证拒绝、修复后新证据及失败恢复的一条路径。
- **验收条件：** 记录工具/协议/模型版本、run/approval/PR/check ID 与最终结果；源仓库不被直接改写；真实结果与平台显示一致；不自动合并或部署。
- **原子提交与兼容边界：** 需要测试仓库、账户凭据和允许的实际调用预算；缺项仅阻塞本验收。若需修 Adapter，先建一个针对差异的原子修复任务并验证。
- **验证：** `LIVE` + `EXEC` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(acceptance): verify a real agent-to-PR delivery`。

<a id="O05"></a>

### O05 验证升级、备份恢复与回退

- [ ] **状态：待实施。**
- **直接依赖：** [R24](03-execution.md#R24)、[P17](04-delivery.md#P17)、[D18](02-ai-drafts.md#D18)、[A26](01-foundation.md#A26)。
- **修改范围：** docs/deployment.md；docs/verification/release-rehearsal.md（新）；迁移/部署脚本测试。
- **实施内容：** 从实施前 schema 的匿名化副本升级到目标 head；验证数据库与产物目录一致备份/恢复；排空旧 run 后切换 worker；关闭新功能并恢复兼容应用版本的演练。
- **验收条件：** 升级后 alembic check 无漂移；未处理草稿/已批准待执行/unknown 发布回执均可读且不误重放；产物哈希一致；清楚区分代码回退和数据回退。
- **原子提交与兼容边界：** 新增数据产生后优先前向修复，禁止把生产 downgrade 当默认回滚；真实生产部署仍是独立授权操作。
- **验证：** `M` + `PG` + `OPS` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(deploy): verify upgrade recovery and rollback procedures`。

<a id="O06"></a>

### O06 更新当前架构与历史计划入口

- [ ] **状态：待实施。**
- **直接依赖：** [O02](06-verification.md#O02)、[D19](02-ai-drafts.md#D19)、[P18](04-delivery.md#P18)、[T22](05-team-feedback.md#T22)、[T24](05-team-feedback.md#T24)、[T25](05-team-feedback.md#T25)、[T27](05-team-feedback.md#T27)。
- **修改范围：** README.md；CONTEXT.md；docs/architecture.md；相关 ADR 与旧计划入口。
- **实施内容：** 根据实际实现更新模块图、运行方式、领域术语及维护命令；历史计划分为 superseded/implemented/pending_live_acceptance；每条完成状态链接提交和验证记录。
- **验收条件：** 不将 O03/O04 未完成的真实验收标完成；架构描述与最终代码一致；主入口能找到当前计划/命令；链接检查通过。
- **原子提交与兼容边界：** 每个实现提交仍要同步其受影响文档；本任务只做跨文档一致性收尾，不作为延期文档的理由。
- **验证：** `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(architecture): align documentation with the delivery platform`。

<a id="O07"></a>

### O07 评估连续迭代的质量、等待与成本

- [ ] **状态：待实施。**
- **直接依赖：** [O03](06-verification.md#O03)、[O04](06-verification.md#O04)、[T18](05-team-feedback.md#T18)、[T20](05-team-feedback.md#T20)、[T22](05-team-feedback.md#T22)。
- **修改范围：** docs/verification/ai-delivery-outcomes.md（新）。
- **实施内容：** 在可比较任务类型和窗口下采集后续迭代，与初始试用对比等待、返工、一次验收与费用；报告样本量/未知比例；据瓶颈形成下一轮限定范围任务。
- **验收条件：** 所有结论可回到源记录；样本不足不宣称提效；质量下降不能被吞吐提升掩盖；是否增加索引/平台 Adapter 有具体证据。
- **原子提交与兼容边界：** 这是运营验证任务，不承诺预设提效百分比；没有观察窗口时保持待验收。
- **验证：** `LIVE` + `DOC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(outcomes): assess mixed-team delivery results`。
