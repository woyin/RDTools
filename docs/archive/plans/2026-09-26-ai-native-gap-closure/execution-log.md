# 实施记录

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线：`672c3298acea06fe694f9639e7b280101ac3f717`。实施日期：2026-09-26 起。
用户已授权根据本计划开发。以下按任务记录实际实现、验证和提交；原分析报告是基线快照，不随实现改写历史结论。

## M0：纠正事实与规约版本

| 任务 | 当前状态 | 已交付行为 | 验证与边界 |
|---|---|---|---|
| AN-F01 | verified | 校正生命周期沙盘、21–35 轮证据及架构能力说明，保留历史 SHA/日期 | 文档链接与任务状态检查；未声称真实发布 |
| AN-F02 | verified | 审批读写失败不造记录或结论；保留表单；显示过期数据；按 approval_id 深链接读取目标；加载期间禁止可能被旧响应覆盖的创建 | Approvals.test.tsx：15 passed；网络/403/409/500、恢复、深链接与迟到读取 |
| AN-F03 | verified | 发布页移除演示兜底；失败保留输入；未知数量不报零；重复提交防护；项目切换丢弃旧响应 | Releases.test.tsx：6 passed；成功记录刷新后保留 |
| AN-I01 | verified | 规则内容摘要与递增版本；严格断言载荷；实质变更清除当前验证；历史 passed 改为 legacy_unverified；未实现自动验证明确 unsupported，布尔值不能授予自动通过 | 规约及迁移检查 23 passed；含空库、历史记录升级、Alembic check；人工授权入口和实际自动验证回执分别由 I02/I06 实现 |

内容摘要 v1：仅修剪 Given/When/Then 两端空白，保留内部空白；JSON 对象键排序，数组顺序与字符串内容保持；包含 assertion_type、经严格 schema 补全默认值的 payload 和 verification_method。稳定 rule_id 不变，摘要变化才增加 rule_version。旧记录的原 payload 和验证时间保留供历史查看；无摘要的旧规则需重新校验后才能验证。

自动断言载荷契约：unit_test 使用可信项目配置的 `check_id` 和非空 `test_ids`；api_contract 使用 HTTP `method`、相对 `path`、整数 `expected` 状态码；regex_output 使用合法 `pattern`；manual_observation 可附 `instructions`。载荷未知字段或错误类型被拒绝；缺载荷可保存为待完善规则，但不能自动验证。当前尚无可信执行回执 Adapter，全部自动类型均报告不可用。

### 本次实际检查

- 前端目标测试：20 passed；随后新增加载竞态测试，审批目标测试为 15 passed。此前同一实现的全量前端测试为 126 passed，新增测试未包含在该全量数字中。
- 前端 typecheck、build、lint 通过。lint 曾与 Playwright 清理产物目录发生扫描竞态，现已排除生成的测试产物目录并重跑通过。
- 后端全量：`uv run --frozen --extra dev python -m pytest -q`，2579 passed、17 skipped，197.67 秒。17 个 PostgreSQL 测试未提供 URL 时被跳过，不计作 PG 通过。
- 后端规约/PO/QA/沙盘/MCP 消费方：39 passed；新增摘要稳定性测试后，规约及迁移目标集合 23 passed。
- 编译与 Ruff 通过；修改的规约模块 Pyright 0 errors。全仓库 Pyright 的原有问题修正后为 0 errors、0 warnings。
- 全量运行期间的其他模块门禁修正另以定向测试复核，不把先前导入的旧模块测试当作新代码证据。
- 浏览器 E2E：2 passed（12.7 秒），覆盖登录与人工研发主链，使用固定 AI 响应。463 个本地链接/锚点、56 项任务图及 Markdown/JSON 状态检查通过。另行运行的 PostgreSQL 套件为 17 passed；F04 推进时发现迁移 fixture 残留版本表，修正后结果另记，不把旧迁移测试通过视作完整空库证据。没有 LIVE 验收。

## 验证基础的必要修正

在临时导出的原始 HEAD 上运行相同 Pyright，复现 **17 errors / 3 warnings**。规约解析的 10 个错误随 I01 修正；其余为 QA UUID 转字符串、恢复步骤的 Sequence 类型、worker 租约非空约束、架构检查动态方法的类型不可见、迭代响应枚举转换、Release 导出缺失。修正不改变已规划执行流程，租约提交问题仍由 R02 处理。

重新生成 API 类型时发现基线未包含已有根因草稿与效率指标接口，已按现有 OpenAPI 补齐，前端 typecheck 通过。

浏览器门禁首次在迁移和种子完成后报 webServer 提前退出。实际原因是启动脚本 Popen 后退出，留下 Uvicorn；已停止该次孤儿测试服务，改为 exec 替换进程，由 Playwright 管理启动与退出。Vite 显式绑定 127.0.0.1，与 Playwright 探针一致，消除本机 IPv6 localhost 导致的启动超时。建议作为单独的基础门禁提交：`fix(validation): restore type checks and own e2e server lifetime`，不将其记为 V05 全部完成。

原默认 Docker/Colima 环境不可连接。为计划验证创建独立 `rdtools-tests` Colima profile，未切换默认 context，未挂载宿主目录；其中 `rdtools-plan-postgres` 只在 localhost:54329 暴露测试数据库。它用于迁移和后续并发任务验证，不是部署验收环境。

## 后续顺序

AN-F01–F04、AN-I01、AN-R01–R04 共 9 项已通过对应验证；下一项为 R05 的操作身份和持久副作用回执，然后按 R06 接通恢复分类。容器隔离、实际托管 PR、受管交付和团队效果没有真实验收证据。

## AN-F04：显式运行关联（verified）

新增 Job→业务或编码 run 的互斥关联及同项目复合外键；usage 增加 job/attempt/work_item 归因，attempt 必须属于该 job。生产入队点写入明确关联；claim 跳过 legacy_unresolved。迁移仅从同项目且无矛盾的 payload 回填，保留所有原 payload；已有新关联时拒绝丢失数据的 downgrade。

已通过 SQLite 关联/入队/迁移检查及 PostgreSQL 约束和租约场景。最终完整 PG：22 passed（47.97 秒）；关联/入队/审批/恢复/重试消费方 72 passed；历史迁移与兼容降级 4 passed；全仓库 Pyright/Ruff 和编译通过。PG 迁移测试发现的 fixture 缺陷已修复：空库同时移除 Alembic 版本表，各用例独立升级，并追加 Alembic check，避免仅因旧 head 标签得到通过。

实际 PostgreSQL Alembic check 进一步发现 5 张既有表的 timestamptz 与 BaseModelMixin 不一致。新增 TimezoneAwareModelMixin 并仅应用于这些已发布为带时区字段的表，保持物理数据类型和历史值；没有转换存量时间数据。PG 空库 upgrade/check 最终 3 passed，相关模型消费方 32 passed，SQLite 空库与 webhook 4 passed。

## AN-R01：原子入队（verified）

数据库触发器复现了 Job 插入失败后仍留下一条已提交 Run；已移除 durable 路径提前提交，Run+Job 同事务写入。HTTP operation_id 按发起人隔离，同键同规范化输入复用 run/job，同键异内容返回 409；真实 PG 双连接竞争和延迟到 commit 的失败注入 3 passed。明确请求 durable 必须有项目且开关启用；无项目探索保留 legacy，模式持久保存并由响应返回，为此扩展了该任务的模型/迁移及 M 门禁。

真实 PG 入队首次还发现 AgentRun 的无时区 started_at 不接受带时区 Python 值；服务写入统一为 UTC 的无时区值，与既有 schema 一致。API 类型已生成；迁移与静态检查通过。第一批完整后端回归 2588 passed、27 skipped（213.24 秒），未提供 PG URL 的跳过不计作通过。两项 legacy HTTP 轮询测试改为文件数据库的独立连接：最小探针证明内存 SQLite StaticPool 的读 session 退出会回滚并发写 session 尚未提交的状态；原完成状态断言保持。

## AN-R02：提交领取结果（verified）

worker 将领取 Job/Attempt/租约的事务提交后才交给执行 session；提交失败不会打开执行 session。文件数据库跨 session 的执行与提交故障测试 2 passed；实际 PostgreSQL 两个 poller 竞争同一任务，合计执行一次，且仅有一个已结束的 attempt。第一批完整后端结果见 R01。

## AN-R03：审批恢复与真实任务结果（verified）

worker 按 action/kind 分派，approval_resume 直接执行持久审批中对应的工具，使用已建立的 run 关联；不以空 goal 重启模型。未知 kind、损坏引用、业务运行失败均保存明确失败。awaiting_approval 是独立 Job/Attempt 状态，暂停不报告成功。字段原为 String(20)，新增值无需 DDL；以空库迁移和 Alembic check 验证模型一致性。

恢复用例锁定 run 和 approval，核对 approved、审批人、发起人、项目、双向关联与当前审批窗口；撤销、未批准、被新审批替代、过期请求不执行。审批人仍须有当前 approve 权限；工具使用原发起人身份，不能借审批人的更高权限执行。审批保持 approved 与工具失败是两个事实。普通 custom 审批没有运行关联时只完成审批，不误建任务。真实 PG 还发现决定时间与既有无时区列不兼容，写入已统一为 UTC 无时区值。

原有 resume 测试的种子补齐真实已批准记录的状态、approver、decided_at 和 run 链接；决策测试仍从 pending 开始。没有放宽新的审批检查。另修正生命周期测试中未恢复的全局 Provider 替换，防止后续用例使用已耗尽的脚本响应。

- R03 目标组合 69 passed；后增“原发起人撤权后，审批人更高权限不能代借”测试，worker 当前 12 passed。
- R03 全量后端阶段快照：2598 passed、29 skipped（213.70 秒），包含当时已收集的 11 项 worker 测试；不包含随后新增的权限用例及 R04 时钟修复。它们另行定向复核，不把此数字冒充后改代码的全量结果。
- 实际 PG 并发决定、重复恢复 2 passed；纳入 R04 时钟修复后的最终完整 PG 为 31 passed（33.98 秒），含空库 upgrade/check、历史升级、关联约束、队列/审批并发与偏移时钟。早一轮完整 PG 暴露时钟问题，记录在 R04，不把失败轮次算作通过。
- 当前前端全量 127 passed（4.44 秒）；typecheck、lint、build 通过。两页新的加载状态检查避免 effect 启动前的一帧把旧读取当作已完成。
- 尚无外部模型、远程 PR 或 LIVE 验收；未创建 Git 提交。

## AN-R04：执行租约（verified）

已先修正时间源：PostgreSQL 队列到期、续租、完成和取消时间使用数据库 clock_timestamp，避免与数据库默认 available_at 混用 worker 主机时间。实际测得测试 PG 比主机快约 14 毫秒，原租约套件可复现 5 failed/1 passed；前后偏移一小时的显式时钟注入也均失败。修复后完整租约文件 8 passed（8.85 秒）。SQLite 继续使用同一宿主 UTC 时钟。

随后已接入独立事务心跳、每次意图/步骤/终态写入的租约检查及事务内写入锁。PG 时间比较统一由数据库执行；SQLite 同步 identity map 改用 fetch，避免 Python 对无时区读取值和带时区参数比较。租约过期后不能续租复活、进入 running 或记录完成。普通运行和审批恢复使用同一 JobLease；失租错误直接传播，不被业务异常捕获后伪装为成功/失败结果。步骤事务在短提交中释放 Job 锁，长模型调用不阻塞续租。

实际 worker 进程处理 SIGTERM/SIGINT：先停领取，再给当前任务默认 30 秒排空，`--drain-timeout` 可调整。到期取消执行并回滚未提交事务，未完成租约保留给后续恢复，不伪造 terminal。实际子进程 + 本地 OpenAI 协议服务的限时完成/超时退出 2 passed（5.15 秒）。

发现原 `drive_coding_agent` 会在独立 session 提交编码结果，无法继承当前租约。durable 模式在派发前以 coding_dispatch_unavailable 明确失败，待 AN-R07 接入持久编码任务后启用；legacy 行为保留。DeliveryArtifact 目前没有生产写入调用，后续 D01 的产物落库必须复用此租约边界，不能用本轮步骤测试冒充产物验收。

R04 目标检查：PG 租约/长调用/接管/审批恢复/进程退出组合 21 passed（21.43 秒）；SQLite worker/执行任务/恢复/重试 33 passed（7.83 秒）；包含既有 Agent/审批消费方的组合 96 passed（10.60 秒）。静态检查与编译通过；最终完整 PG 已通过：42 passed（47.30 秒），含历史升级和 schema 检查；完整后端最终为 2599 passed、42 skipped（258.03 秒）。42 项 PG 跳过有前述显式测试 URL 下的单独通过结果；没有将跳过当通过。中断的副作用对账、恢复分类和重新派发由 R05/R06 继续完成，本项不代表这些能力已上线。

R03 收尾补充：当前时钟修复后的 worker/执行任务/恢复/重试定向回归 33 passed（4.17 秒）；Pyright 0 errors/0 warnings、Ruff 和编译通过。当前实际前后端 E2E 2 passed（16.6 秒），仍是固定模型的登录及人工交付主链，不能替代 AN-V03 的受管 AI 完整旅程。已有 8 项 verified、R04 in_progress、47 项 todo；所有实现仍在工作区。

### 下一项 AN-R05 的已确认接线点

- 普通 durable 工具在 `_record_intent` 先受租约约束提交意图，步骤写入再提交；目前仍缺稳定 operation_id、输入摘要、attempt 关联和业务副作用回执。这些内容不能以“已有 checkpoint”代替。
- 审批工具从 `resume_agent_run → _execute_resumed_tool` 执行，没有经过普通 runtime 的 intent_recorder；R05 必须覆盖此入口，不能只改普通工具循环。
- 现有 create_work_item/create_test_case 被直接列为 idempotent_write，但尚无业务回执去重，需保守分类直到同事务回执与真实创建接通。
- AgentRunStep 没有操作键或输入摘要字段，后续模型变更须在 c3187ad460e2 后新增迁移；旧步骤只保留历史读取，不凭旧 observation 猜回执。

### 当前累计状态

9/56 项 verified，47 项 todo。当前后端完整回归 2599 passed，实际 PostgreSQL 完整回归 42 passed；Pyright 0 errors/0 warnings、Ruff、编译、git diff --check 通过。前端代码自上次 127 项全量测试、typecheck/lint/build 与 2 项 E2E 后未修改，沿用该组证据。计划校验通过 56 项 ID/DAG/字段/范围/状态/提交标题一致性及 455 个本地链接/锚点；迁移唯一 head 为 c3187ad460e2。没有 Git 提交或 LIVE 验收。

## 2026-09-27 用户追加：配置真实模型与可重复测试

从 `.env` 读取 CPA 三项模型配置，经独立配置对象注入生产 OpenAI Provider；新增 `python -m evals.runner --live`、版本化 7 用例、deterministic graders、全部 trial 的 JSON/Markdown 报告及默认离线回归。数据均为合成；没有接入业务数据库或执行生成代码。实际模型暴露 CPA 的 `{success, data}` 响应包装不兼容，先复现再修正；失败响应日志仅留类型，避免泄露上游正文。

使用 `cline-pass/deepseek-v4.1-flash` 发起首轮 3 trials/例，共 21 次：HTTP 500 一次、503 二十次，全部 provider_error，业务质量未评估。对照探测进一步确认 `auth_unavailable`；一次独立 `OK` 仅作为连通证据，不计业务通过。完整原始轮次及兼容修正前后的区别见[执行记录](../../../verification/2026-09-27-ai-native-model-evaluation.md)。API Key 未进入归档，未自动换模型或挑选成功结果。

本轮新增 15 项离线测试；与既有 Provider 组合 21 passed。后端全量 2614 passed、42 skipped、1 warning（203.19 秒）；全量后仅评测 forbidden 未评估展示修正由定向组合复核。新增 evals 纳入 Pyright/Ruff CI，当前静态检查、编译及 diff 检查通过。PG worker 子进程定向 2 passed（4.29 秒）；其余 PG 仍引用 R04 的历史通过证据。全量 aiosqlite 线程退出 warning 单独记录，不宣称无警告。

这属于 AN-V04 的前置工作，不满足完整生产链、实际生成测试执行、检索/记忆与成本归因依赖。9/56 verified、47 todo 不变；下一轮真实基准需要该模型路由恢复或显式提供可用模型标识，随后运行同一命令保留新报告。详细复跑步骤见[评测指南](../../../verification/eval-dataset.md)。未提交 Git。

## 2026-09-27 按用户要求保存实施检查点

真实模型评测及其离线回归已单独提交为 `5a53175`。本次用户要求“先 commit”，因此将剩余计划、前 9 项实现和进行中的 AN-R05 保存为 WIP 检查点；这不是 AN-R05 完成提交，也没有 LIVE 验收。当前任务状态为 9 verified、1 in_progress、46 todo。此前记录中的“工作区”与“未提交”描述保留为当时状态；本检查点所含实现由该 Git 提交固定，不把多任务快照解释为已完成逐项原子交付。

AN-R05 已加入操作键、输入摘要、job/attempt 关联、创建副作用与回执同事务、未知外部结果禁止自动重放及敏感输出过滤。已有针对性验证：实际 PostgreSQL 回执/审批/worker 组合 17 passed；检查点与 SQLite 历史迁移组合 9 passed；Pyright/Ruff 通过。这些是提交前实施阶段的证据，不是本次重跑的全量结果。

本次提交前重新执行两个已知失败用例，仍为 2 failed（1.04 秒）：`test_start_run_generic_exception_marks_failed` 仍期待原始异常正文，`test_drive_approval_with_cached_workspace` 仍期待保存 thought。两者尚未适配新的输出过滤契约；最近较广消费方回归为 129 passed、2 failed，AN-R05 之后尚未运行完整后端门禁。

继续实施时还须核实并修正审批恢复的授权边界：持久化意图会提交事务并释放初始审批锁，应在真正执行副作用前重新确认当前批准和权限，补充并发验证。该项是代码分析发现的待验证风险，不能由已通过的回执测试代替。AN-R05 保持 in_progress，后续 AN-R06 及其他任务尚未交付。

## AN-R05：操作身份与副作用回执（verified）

普通 Agent 与审批恢复共用持久工具入口。每个操作保存稳定 operation_id、规范化 input_hash 及发起它的 job/attempt；意图先提交，DB 创建与回执同事务提交，完成操作复用记录结果。同键异参数拒绝；外部执行开始后没有结果的步骤要求对账，不自动重放。旧步骤没有凭空回填操作身份或回执，迁移在已有新回执时拒绝有损降级。实际 SIGKILL 覆盖外部动作前、动作后及回执提交后三个窗口；外部动作由独立文件写入代表，不等于实际托管 PR 验收。

两连接 PostgreSQL 故障注入已证明：意图提交后撤销审批，旧实现仍创建事项。修复后，在副作用事务内重新锁定并检查审批、动作、运行关联、有效期、发起人和审批人，同时清除跨事务权限缓存。撤销、参数变化、双方账号禁用、权限撤回及过期六种场景均阻止创建；重复批准与并发恢复仍只创建一次。

凭据和模型内部推理在步骤、审批载荷、工具结果与事件边界过滤。故障注入分别复现并修正 worker 将数据库异常正文写入任务、审批 diff 原样保存凭据和独立审查错误日志带出凭据；未知异常只记录类型。旧消费方测试已经按不再保存 thought / 原始异常正文的契约更新。脱敏覆盖约定的结构化键、凭据格式和推理标签，不声称任意非结构化秘密都能被识别。

本轮 PostgreSQL 全套 57 passed（91.29 秒），含创建去重、并发、崩溃窗口、批准恢复、租约和空库迁移。消费方组合 131 passed（22.10 秒）；worker 错误持久化修正后 13 passed（5.26 秒）；审批 diff / 审查日志最后修正后 Agent 消费方 54 passed（5.26 秒）。Pyright 0 errors / 0 warnings、Ruff、编译通过，Alembic 唯一 head 为 d47a61be209f。

第一次全量后端为 2617 passed、1 failed、57 skipped、1 warning（271.18 秒）。唯一失败是旧 lineage 测试把 SQLite 的整个降级链当成事务：前面的无损降级已提交，再被保护迁移拒绝时数据库不再位于 head。现检查原关联仍保留，再恢复 head 后执行 Alembic check；两个历史迁移测试 2 passed（14.54 秒）。未改变生产迁移来迁就测试。全量中的既有 aiosqlite 线程退出警告仍在；最终全量复核结果另补。

最终 R05 后端全量复核：`uv run --frozen --extra dev python -m pytest -q --tb=short`，2618 passed、57 skipped（515.54 秒），本次未出现线程退出警告，不能据此宣称其根因已修复。57 项跳过是未设置 PG URL 的测试，另有上述完整 PostgreSQL 57 passed。全量进程在 R06 开始前启动并收集、导入测试与生产模块；它证明 R05 收尾代码，不包含后来新增的 R06 测试或实现。R06 使用下述独立验证，尚未通过完整门禁。

## AN-R06：分类后恢复过期任务（verified）

已复现并修正 claim 直接领取过期工作、恢复分类漏掉 effect_started / needs_verification，以及重新排队绕过对账的路径。claim 现在只领取未取消的 pending；恢复扫描使用数据库时钟、行锁和 token/状态/到期条件 CAS，将不确定外部操作持久标记为 failed + reconciliation_required，关闭对应 attempt。直接 requeue 同样必须经过分类，已标记待对账的任务不能通过人工或自动 retry 绕过。

已完成的 run、等待审批、失败和取消终态在恢复时写回 job，不启动第二个 attempt；安全排队保留原 payload，并关闭过期 attempt。实际两个恢复连接竞争同一任务只有一个成功，下一次领取使用新 token 且 attempt_count 递增。旧租约测试改为显式经过恢复入口，保留失租 worker 不可覆盖结果的断言。

后续实现已把恢复扫描接入 worker 领取前的循环：安全任务保留原 payload、稳定操作键和输入版本，以指数退避启动新 attempt；完成的只读步骤复用为模型历史，持久安全写意图按原操作键补写原子回执，已保存的最终回答不再调用模型。步骤的 intent attempt 和实际完成 effect attempt 分别记录，新迁移不猜测回填旧数据。旧 idempotent 标签只有登记工具、真实参数哈希和操作键齐全才允许恢复，已完成写缺回执或外部结果未知时进入对账；人工重试也不能绕过未对账步骤。

审批恢复使用独立输入指纹绑定已批准动作和运行范围；已批准、尚在 awaiting_approval 的恢复任务过期后可再次领取，动作变化则失败，不会被普通 Agent 的输入格式误判。旧版无指纹的审批恢复任务保守失败，需人工处理。初次派发也检查指纹，审批状态和权限仍由实际恢复用例重新核验。

最终验证：PostgreSQL 全套 80 passed（110.69 秒），包含审批过期恢复、动作篡改、租约竞态和跨 attempt 回执；SQLite 定向恢复/重试/checkpoint/worker 42 passed（7.74 秒），后续输入校验补丁对应定向 33 passed（5.55 秒）；迁移历史测试 3 passed（11.10 秒）。后端全量 2624 passed、80 skipped、1 warning（234.17 秒）；80 项 PG 测试以显式 URL 独立执行，未把 skip 视为通过。全量后追加的普通 pending 任务输入指纹检查、人工重试原输入检查和类型收窄已由最终定向与完整 PG 覆盖。警告来自既有 aiosqlite 测试连接线程在 event loop 关闭后回调，未归因于本项，也未宣称已修复。Pyright 0 errors / 0 warnings、Ruff、编译及空库升级 + Alembic check 通过，唯一 head 为 e8d6179f2a43。R06 是代码与自动测试 verified，非 LIVE 验收。

累计 11/56 verified、45 todo。前 9 项保存在 `5c45188` 检查点；R05 收尾和 R06 实现在 `b0f6869`，本条 SHA 回填另以文档提交保存。没有 LIVE 验收。

## AN-R07：持久编码任务与隔离 attempt（verified）

启用 `execution.job_dispatch` 时，编码请求在同一事务创建 CodingAgentRun 和 coding_run Job；`operation_id` 对同一用户去重，同键异输入拒绝。Web 请求不依赖 `_LIVE_RUNS`。worker 校验发起人、项目、运行关联和原输入摘要，再以带租约的独立 session 执行 ACP。父 Agent 的 `drive_coding_agent` 通过幂等 child job 派发；子任务 outbox 与父步骤回执原子提交，父运行可等待另一 worker 的持久结果。恢复能够确认既有子任务并安全重放，重复委托不会新增 run。

每个执行 attempt 在提交租约后记录独立 workspace 路径，运行在该目录中；过期 attempt 的现场保留，下一 attempt 使用新目录。新增 `execution_attempts.workspace_path` 迁移，并保留既有 coding run 响应结构。HTTP 测试发现创建端点响应曾因懒加载 `run.events` 返回 500；端点现在在提交后显式加载事件，HTTP→job→worker 用例实际通过。跨项目委托仍在调用前失败并有 PG 回归覆盖。

本轮验证：`test_code_agent.py + test_execution_retry.py + test_worker_dispatch.py` 40 passed；真实 PostgreSQL 全套 81 passed（223.55 秒），包括父子委托、重复键、恢复、租约与迁移；迁移 SQLite 3 passed。Ruff、Pyright（0 errors / 0 warnings）、编译、前端 typecheck、diff 检查通过；Alembic 唯一 head 为 `f2a3b4c5d6e7`。代码提交 `c5a277a`。未运行完整后端全量，也没有容器、LIVE 编码或生产交付验收。

## 用户要求重试模型（2026-09-27）

同一 `.env` 的真实模型限额冒烟只发出 1 次请求，30 秒后超时；其余 6 个 trial 记录为限额未运行。7 个 trial 全部未评估业务质量，usage 与费用未知。独立报告和完整状态见[模型评测尝试](../../../verification/2026-09-27-ai-native-model-evaluation.md)。

累计 12/56 项 verified、44 项 todo。R07 已按任务单独提交；实际模型与受管编码的 LIVE 验收均未通过。

## AN-R08：ACP stdio 容器执行器（verified）

`ACPClient` 的 stdio 模式现在由明确配置的 `executor_mode` 选择 `trusted_local` 或 `container`。容器路径通过 `docker run -d -i` 创建带唯一 run/attempt 标签的隔离容器，再由 `docker attach` 建立同一 ACP JSON-RPC 的双向 stdin/stdout；JSON-RPC EOF 会解除未完成请求，不会永久挂起。容器状态用 `docker wait` 读取实际退出码。任务正常结束先关闭 ACP stdin 并限时收敛，超时/取消会停止并清理精确容器。容器启动失败直接失败，不调用宿主进程。

容器只挂载 attempt workspace 到 `/workspace`，运行 UID 1000，根只读，`/tmp` 为 512 MiB tmpfs，限制 CPU、内存与 PID，丢弃 Linux capabilities 并启用 no-new-privileges。容器环境过滤 API/平台凭据并重设 PATH/HOME；默认网络为 none。生产环境启用 coding agent 时，Settings 要求 `executor_mode=container`。新增基于 Python 3.14.7 的版本化 sandbox 基础镜像；它提供 Python/Git 运行时，具体 ACP CLI 需在衍生镜像中安装并固定版本，见 sandbox README。受控模型出口与短时凭据由 R09 负责。

实际 Docker 测试不是 mock executor：ACP agent 在容器内读写文件并回传工具/完成事件；容器无法读 workspace 外宿主哨兵，也看不到 Docker socket；单独命令的 exit 7 原样返回，限时停止会收敛为非零终态；durable worker 的完整编码运行在该 sandbox 完成，产物经宿主挂载回写。命令 `RDTOOLS_RUN_CONTAINER_TESTS=1 uv run pytest -q tests/test_acp_container_integration.py` 为 3 passed（21.95 秒）。ACP/config/executor/code-agent 目标组合 73 passed；实际 PG `test_code_agent_worker.py` 1 passed。Ruff、Pyright（0 errors / 0 warnings）、编译、diff 检查通过。未重跑完整 PG 或后端全量；本地 Docker 集成不代表远程生产部署，也没有实际外部编码模型 LIVE 验收。

代码单项提交 `f4305ca`。容器测试要求显式设置 `RDTOOLS_RUN_CONTAINER_TESTS=1`，默认后端回归不依赖 Docker；临时容器与测试镜像在 fixture teardown 中删除。

累计 13/56 项 verified、43 项 todo。R08 的代码和容器集成已验证；受控模型出口、worker 部署、取消、真实发布链、团队价值与 LIVE 交付仍未验收。

## AN-R09：attempt 隔离的受控模型出口（verified）

restricted 模式下，executor 为每个 coding attempt 创建唯一 Docker `--internal` 网络和独立模型代理 sidecar。编码容器只连接内部网络，代理同时连接内部网与外部 egress bridge，并以 `model-proxy` 别名提供 OpenAI-compatible HTTP API。代理只转发到显式 allowlist 内的 HTTPS origin；每次连接重新解析 DNS，拒绝任一非公网地址，连接锁定解析 IP 并用原域名完成 TLS SNI，禁止跟随 upstream redirect。请求路由只接受 `/v1/*`，大小、读取和响应时间受限，支持真实 chunked SSE 转发。

平台 Provider key 不进入 coding 容器环境、参数、日志或 workspace；executor 写入 attempt 旁受限目录中的临时文件，由只读 bind mount 交给非 root 代理，代理退出后删除。coding 容器只收到高熵、过期且 attempt 绑定的代理令牌。模型 upstream URL、Key 和 model 从 OpenAI-compatible Provider config 接入；Compose 现将 `CPA_BASE_URL`、`CPA_API_KEY`、单个 `CPA_MODELS` 注入应用。生产中启用 coding agent 时必须选择 `network_mode=restricted`，并要求已配置且 allowlist 命中的 HTTPS Provider。

测试覆盖 allowlist/scheme/URL 凭据与参数拒绝、private DNS、私网 redirect、expired/cross-attempt credential、跨界环境清理，以及真实代理请求的 chunked SSE。实际 Docker 探针通过受控测试模型返回 SSE；绕开任何代理变量的 raw socket 对 `1.1.1.1:443`、`host.docker.internal:55432` 与 `169.254.169.254:80` 均连接失败。探针同时检查编码容器环境、容器 inspect、代理日志和 workspace 产物中不含平台模型 Key。

本轮验证：策略/config/ACP 目标组合 77 passed；`RDTOOLS_RUN_CONTAINER_TESTS=1 uv run --frozen --extra dev pytest -q tests/test_acp_container_integration.py` 为 4 passed（21.58 秒）；Ruff、Pyright（0 errors / 0 warnings）、compileall、Compose 配置解析和 diff 检查通过。Compose env 映射解析确认 endpoint host 为 `gateway.example.invalid`、model 为 `cline-pass/deepseek-v4.1-flash`，Key 已注入但未打印其值。实际 upstream 模型调用复用此前 `.env` 限额冒烟证据：30 秒超时，故不把测试响应算作 LIVE 模型验收。Compose backend 尚未提供 Docker CLI/daemon 和 host workspace path mapping；AN-R13 负责生产 worker 与持久部署。

代码提交 `9982884`。R09 自动化与本地真实容器网络 acceptance verified，外部模型及生产容器部署未验收。

累计 14/56 项 verified、42 项 todo。R09 的自动网络隔离与模型代理已通过测试；外部模型 LIVE、容器化 worker 部署、取消和交付仍未验收。

## AN-R10：由真实任务关联取消 attempt（verified）

取消 API 现在按 `agent_run_id` / `coding_run_id` 查找 Job，不再把业务 run ID 当 job ID。项目可见权限与取消权限分开；本人可取消自己的运行，其他项目成员须有 edit 权限。两个运行详情响应都能查询 `cancel_requested`。pending / awaiting-approval 任务可立即取消；leased / running 任务只持久写入取消请求，并继续显示运行中，直到 worker 确认执行已经结束。

worker 独立轮询取消标记，不依赖模型或 ACP 正好返回下一步；收到请求后取消执行协程并等待 ACP/container 清理，再以租约令牌完成 run、job、attempt 终态和取消事件。正常完成 CAS 要求尚无取消请求，取消完成 CAS 才能消费已设置的标记，确保先成功的完成与先提交的取消请求不会互相覆盖。轮询与旧 lease 替换仍分别由心跳/令牌保护。父 Agent 的取消同时传播给活跃 coding 子任务；尚未领取的子任务直接取消，活跃子任务各自等其 worker 停止后终结。重试通过 run→job 映射定位任务，重试排队将 run 退回 pending，取消能覆盖重试入队到 worker 开始之间的窗口。

复用现有容器执行器取消回收路径，增加阻塞 ACP 的真实 Docker 测试：经 `CodeAgentService.cancel_run` 请求后，worker 停止容器，确认无带该 run 标签的残留容器，且 run、job、attempt 都为 cancelled；另有独立 HTTP API 测试覆盖响应状态和 `cancel_requested`。新增真实 PostgreSQL 阻塞模型调用测试，并覆盖取消请求先于完成 CAS 时不能写 succeeded。这里只验证本地隔离 Docker 和专用测试 PostgreSQL，不代表远程 worker 部署。

最终目标回归：取消 API、run/job 映射、父子传播、恢复、重试、worker dispatch 和 coding agent 消费方 82 passed（17.29 秒）；真实 PostgreSQL `test_worker_lifecycle.py` 7 passed（9.52 秒）；`RDTOOLS_RUN_CONTAINER_TESTS=1 uv run --frozen --extra dev pytest -q tests/test_acp_container_integration.py` 5 passed（30.04 秒）。Pyright 为 0 errors / 0 warnings；Ruff、compileall 和 `git diff --check` 通过。未重跑完整后端或整个 PostgreSQL 集合。

代码提交 `4a4c4c7 fix(execution): cancel linked attempts before reporting completion`；自动取消和真实容器验收 verified，生产部署及外部模型 LIVE 未验收。累计 15/56 项 verified、41 项 todo。

## AN-R11：从实际运行生产持久事件（verified）

Agent 与 CodeAgent 的实际运行生命周期现在写入统一的 `run_events`：排队/开始、Agent 步骤、ACP 事件、审批暂停与恢复、取消请求/确认、完成和失败。每个事件都携带 run-wide 单调 `seq` 与 `attempt`。广播发生在数据库提交后；回滚会清除待发布消息。审批恢复事件与恢复结果在同一终态事务提交，保留重复投递的行锁/幂等行为。旧 SSE 字段继续提供，并附带稳定游标。事件回放 API 支持 Agent 和 CodeAgent，沿用各自现有的运行可见权限。

测试覆盖 AgentService 真实运行到新 session 的 API 游标重放、CodeAgent mock ACP 实际执行、attempt 1→2 的连续 cursor、审批恢复的 `resumed → step → done`、回滚不广播、cursor 分页和跨项目权限拒绝。最终定向 SQLite/API/service 集合 73 passed（8.16 秒）；PostgreSQL `test_worker_lifecycle.py`、`test_code_agent_worker.py`、`test_approval_worker.py` 12 passed（34.30 秒）；`RDTOOLS_RUN_CONTAINER_TESTS=1 uv run pytest -q tests/test_acp_container_integration.py` 5 passed（38.00 秒）。Ruff 全部通过，Pyright 0 errors / 0 warnings，compileall 和 `git diff --check` 通过。PostgreSQL 并发审批恢复首次测试揭示 `resumed` 过早提交会让重复投递读取到中间态；事件提交已移到恢复终态事务，并复跑并发恢复测试通过。

代码提交 `dfb84630a7b63626e744f5580648675b07070c21 feat(execution): emit durable events from real run transitions`。R11 的自动化与本地真实 ACP 容器验收 verified；生产通知基础设施、生产部署和外部模型 LIVE 未验收。累计 16/56 项 verified、40 项 todo。

## AN-R12：运行界面准确呈现恢复、断连与取消（verified）

运行 ID 切换时同步清空旧 run、事件和 cursor，并用 generation 隔离迟到的详情/回放响应；事件按 seq 去重排序，cursor 单调推进。回放断连会明确显示 stale 并从最后 cursor 重试，终态停止后台轮询，手动刷新仍可读取服务端最新结果。取消接口返回 `cancel_requested` 时保留服务端运行状态并显示等待 worker 确认；请求失败显示错误，只有服务端终态才显示已停止。审批暂停提供 `approval_id` 深链接；reconciliation 和预算/尝试熔断错误显示人工处理指引，事件时间线展示 attempt。

可重复测试覆盖 A→B 切换与迟到响应、cursor 从 0 开始、重放失败后续读、attempt 1→2、终态停轮询、取消失败/等待确认/刷新确认终态、审批深链接以及 reconciliation/预算提示。前端全量 Vitest 132 passed（25 个测试文件）；`npm run typecheck`、`npm run lint`、`npm run build` 与 `git diff --check` 通过。测试用 mocked API 验证界面状态；没有把它表述为真实模型或生产 LIVE 验收。

代码提交 `5b183ff925b866089b92ab0876855b23a10b086e fix(agent-ui): isolate cursors and reflect confirmed run state`。R12 的前端自动化验证 verified，浏览器真实服务端旅程、生产部署和 LIVE 验收未执行。累计 17/56 项 verified、39 项 todo。

## AN-I02：提供受授权和版本约束的规约用例（verified）

HTTP 与 MCP 共用版本化规约用例：读取时返回事项 revision、规则集摘要和兼容展示的旧验收文本；写入要求 expected revision、规则集摘要及稳定 operation_id。替换规则与事项 revision、审计日志和幂等回执在同一事务中提交；人工确认只接受 human 身份和 manual 规则，自动规则不能通过外部自报 passed。MCP 简报包含规则版本、内容摘要、断言 payload、验证方法与不可自动验证原因。写入受事项可见性和 edit 授权保护；陈旧版本、重复键异参返回冲突。

固定测试覆盖公共 HTTP/MCP 契约、只读/跨项目权限、旧文本共存、重复调用回放、自动规则拒绝人工冒认及 stale revision 无部分写入。PostgreSQL 两连接并发测试证明竞争写入最多一个提交，同 operation_id 并发重试只留一份规则、审计与操作回执；事务提交边界通过 PG 检查。SQLite API/MCP/迁移目标集合 36 passed；PostgreSQL 规约并发与历史规约集合 3 passed，迁移集合 3 passed。Ruff、Pyright 0 errors/0 warnings、前端 typecheck/build、OpenAPI TS 类型生成及 Alembic 唯一 head 检查通过。专用临时测试 PostgreSQL 已关闭，不使用或触碰用户业务数据库。

代码提交 `859f6a4374d780545f52006bb5eece09cb8221ca feat(specs): expose governed versioned acceptance rules`。本项自动化与本地 PostgreSQL 验收 verified；没有执行本项的真实模型 LIVE 调用或生产部署验收。累计 18/56 项 verified、38 项 todo。

## AN-I03：将 PO 澄清作为可恢复的审阅草稿（verified）

Intake 草稿现在由 PO agent 一次生成完整候选简报，持久保存意图摘要、澄清问题/答案、范围、非目标、边缘情况、规则提案、输入来源和生成模式/模型/prompt 版本。模型断供时保留显式标记的 heuristic 降级结果；模型或启发式提案都只能是人工验证规则，PO 不会写入 passed。事项内编辑 API 用草稿 revision 做 compare-and-set，完整保存审阅快照并追加审计；采纳只接受已审阅的当前版本。来源事项 revision 改变时，采纳在同一数据库事务内失败回滚。

采纳会原子地创建或更新 WorkItem、替换受治理的规则集、保留来源事项未修改的规则及其既有验证事实、保存 IntakeSource，并写入决策回执。代码验证发现通用 `draft_adoptions` 的外键实际指向测试用例草稿，无法在 PostgreSQL 为 AIDraft 写入回执；迁移新增正确关联 `ai_draft_adoptions` 并回填旧 SQLite 数据中可识别的 AIDraft 回执。并发相同 operation_id 重试会读取胜出事务的回执，避免第二个调用误报冲突。

必答问题和回答现作为 WorkItem 结构化字段保存。草稿可以保存并审阅，尚未回答的必答问题会让 Agent 与 CodeAgent 的运行入口以 409 拒绝委托；拒绝响应不回显问题内容。用户回答后可通过事项更新保存新的问答版本，再发起执行。

验证：后端 Intake、PO、AI Draft adoption、规约、AI 生命周期及 CodeAgent/Agent API 定向集合 **155 passed**（21.72 秒）；真实 PostgreSQL `tests/postgres/test_ai_draft_adoption.py` 与 `tests/postgres/test_migrations.py` **7 passed**（10.05 秒），包括迁移检查及历史回执回填。Ruff 通过；Pyright 为 0 errors / 0 warnings；Alembic 唯一 head 为 `ad6d0209c56b`。前端 OpenAPI 类型重新生成，typecheck、lint、build 通过。`git diff --check` 通过。完整后端全量未运行。

代码提交 `05aa3ae77cd2ef8792821cf3721609fecf86cc43 feat(intake): persist reviewable clarification and spec drafts`。本项自动化与本地 PostgreSQL 验收 verified；本提交未重跑 `.env` 的真实模型评测，模型质量、生产部署和 LIVE 交付没有验收。累计 **19/56 项 verified、37 项 todo**。

## AN-R11 验证补充：可重复的持久事件边界套件

用户确认后，将已有事件行为用例统一标记为 `ai_native_event`，不复制测试实现。覆盖 AgentService 实际 run 的持久/广播顺序、CodeAgentService 经 ACP mock 子进程实际执行、跨 session 的事件回放 API 与权限/分页，以及数据库 rollback 后不广播。另包含 CodeAgent 重试后的 attempt 连续游标。可从 `backend/` 重复运行：

```bash
uv run --frozen pytest -m ai_native_event -q
```

连续两次运行均为 **9 passed, 2765 deselected**（2.92 秒、2.74 秒）。这组回归固定使用测试数据库、脚本化 Agent provider 和 mock ACP 子进程；不访问外部模型或 Docker，也不替代 PostgreSQL 并发门禁及真实模型质量评测。

测试套件提交 `50669f653a354f960d9ba5169832c0ac894f4644 test(execution): add repeatable AI Native event regression subset`。计划总量与完成计数不变：19/56 verified、37 todo。

## AN-I04：在事项内完成意图澄清和范围确认（verified）

事项列表中的 PO 整理入口现在创建持久草稿，并在同页显示可编辑的标题、类型、优先级、描述、意图/验收摘要、必答澄清问答、范围、非目标、边缘情况和 Given/When/Then 规则。PO/启发式建议保留来源 revision/hash、模型与 prompt 元信息及降级标记；规则采纳前始终保持人工验证。必须先保存完整审阅快照才能采纳；409 会保留本地编辑，用户可读取最新 revision 后再保存；刷新后可从待审阅列表恢复草稿。原有正式事项 brief 编辑器可以回答澄清问题，并显示尚未解决的问题阻塞。

验证：前端全量 Vitest **135 passed / 25 files**；`npm run lint`、`npm run typecheck`、`npm run build` 与 API 类型生成通过。后端 Intake、Commands、Draft adoption、PO agent、AI lifecycle、spec 与 Agent/CodeAgent API 定向集合 **139 passed**；Ruff、Pyright（0 errors / 0 warnings）和 `git diff --check` 通过。未运行完整后端全量，也未做浏览器真实服务端、真实模型或生产 LIVE 验收。

代码单项提交 `98f1b822aa8e2bacd4d0f0ad4eb404fa83ab05a8 feat(work-items): review intent and acceptance before delegation`。累计 **20/56 项 verified、36 项 todo**。

## 2026-09-28 R19 共享事件传输与 I05 边界复跑

旧实施计划 R19 已提交为 `850323d feat(events): notify workers through shared pubsub`。RunEvent 是唯一事实来源，Redis 只传 run_id/seq；订阅先确认 Redis 通道，再从数据库按 cursor 补读；Redis 不可用或断连时回到有界轮询。R19 事件与 SSE 定向测试 **37 passed, 2 skipped**，`ai_native_event` 回归连续两次均为 **18 passed, 2 skipped**。真实临时 Redis 的跨进程接收和独立订阅服务补读各一例，共 **2 passed**。Compose YAML、锁文件、Ruff、Pyright、compileall 和 diff 检查通过。未做生产 Redis 部署验收；两个跳过项需要显式提供 `RDTOOLS_TEST_REDIS_URL`。

按用户确认的 I05 边界，新增 `ai_native_i05` 可重复 pytest marker，固定 Agent/CodeAgent 创建与重试快照、worker 工具前重授权、审批期间撤销 key、多项目 scope 与检索范围求交。`uv run --frozen pytest -m ai_native_i05 -q` 连续两次均 **10 passed**；I05 六文件集（含目标迁移往返）为 **82 passed**。这只是边界回归证据，不把 AN-I05 标为完成；AN-I05 仍需按任务卡完成剩余验收，20/56 的任务计数不变。

本轮再次执行 `uv run --frozen pytest -m ai_native_i05 -q`，结果 **10 passed, 2824 deselected**。另用 `.env` 模型对 7 个合成评测各请求一次，7 次均为上游 500/503，全部保持未评估；未把 provider fallback 计作质量通过。报告与限制见 [真实模型评测记录](../../../verification/2026-09-27-ai-native-model-evaluation.md#2026-09-28-单轮复测)。该模型端点在前一日已有相同故障证据，本轮后停止重试。

## 2026-09-28 AN-D06 webhook inbox and consumer

代码提交 `a9f5700231666cca9d10dd4ad4fcb0d76a2c1931 feat(webhooks): persist verified deliveries before processing`。接收路径校验 URL token、已配置的 GitHub/GitLab 签名和仓库绑定，流式限制请求体 1 MiB；同一事务写入脱敏 payload、语义哈希和 `received` inbox 项后返回 `accepted`。Inbox 行同时作为持久消费 job，带 attempt、租约、重试时刻和状态，避免 inbox/job 双表的双写窗口。同 delivery ID 同内容幂等重放，异内容 409 并写脱敏冲突日志；worker 在事务中调用原有 Git/CI/IM handler，失败指数退避，第 5 次进入 dead-letter，过期租约可回收。处理完成 30 天后 worker 删除正文，继续保留哈希和状态。

默认 Compose 增加独立 worker 容器，等待 API 健康（API entrypoint 已先完成迁移）后启动；它与 backend 共用数据库、Redis、AI provider 环境及 uploads 卷，不发布端口。`RDTOOLS_EXECUTION__WEBHOOK_PROCESSING_ENABLED=false` 可独立暂停 inbox 消费并保留队列，agent/scheduled worker 与 API 仍可工作。

验证：`uv run --frozen pytest -m ai_native_webhook -q` **13 passed, 1 skipped**；跳过项是未设置测试 URL 时的 PostgreSQL 用例。实际临时 PostgreSQL 独立会话并发 POST/worker 认领 **1 passed**；同一临时 PostgreSQL 的空库 `upgrade head`、`alembic check` 与唯一 head 验证 **1 passed**。SQLite 旧 schema migration upgrade/downgrade/再升级 **1 passed**；Webhook/Git/CI/API 定向集合 **103 passed**；I05 marker **10 passed**；事件 marker **18 passed, 2 skipped**（两个显式 Redis 测试未配置地址）。OpenAPI 类型生成、frontend typecheck、Ruff、Pyright（0 errors/0 warnings）、临时 Compose config 校验及 `git diff --check` 通过。临时 PostgreSQL 容器已停止并删除。

**边界**：AN-D06 的 BE/API/M/PG 自动化门槛已 verified；没有部署该 Compose 栈到托管环境或真实接收 GitHub/GitLab delivery，AN-R13/AN-L01 的 OPS/LIVE 证明仍未完成。计数更新为 **21/56 项 verified、35 项 todo**。

## 2026-09-28 AN-I05 固化执行输入与来源授权

为 AN-I05 的可重复回归按用户确认的边界固定创建/重试、worker 动作前复权和检索范围求交。既有 Agent/CodeAgent 运行在创建时保存不可变 ContextBundle、input hash 与发起者 API key scope；重试引用同一 bundle。worker 在首次读取受管上下文和每个工具副作用前重新加载发起身份，将 key 当前 scope 与创建时上限求交；审批恢复也会再次验证，撤权后不执行已批准副作用。

本轮发现并修复上下文来源权限缺口：原查询已限制项目成员和 API key 项目范围，但没有尊重来源资源自己的显式拒绝。现在读取 Wiki、仓库 baseline、相关测试运行前，分别校验 `projects:view`、`repositories:view`、`testing:view`；拒绝访问时在对应 SQL 查询之前跳过该来源。之前补上的 3 个 SQLite 反例曾分别复现 Wiki、仓库、测试运行数据泄漏；实现后均断言无来源条目且相应表未被查询。另加真实 PostgreSQL 同等门禁。

验证：`uv run --frozen pytest -m ai_native_i05 -q` **14 passed, 1 skipped**（默认运行跳过显式 PG 测试）；使用隔离 PostgreSQL 16 URL 运行时 **14 passed**，其中来源权限用例以 PostgreSQL 执行。相关 API、worker、CodeAgent、MCP policy/transport 定向集合 **149 passed**。Ruff 全量检查通过；Pyright **0 errors / 0 warnings / 0 informations**；`git diff --check` 通过。临时 PostgreSQL 容器已停止并自动删除。

实现提交 `234666501296b301635051298ea2766173f57166 feat(execution): bind runs to authorized immutable task inputs`。本项代码与自动化门槛 verified；没有真实模型质量或生产 LIVE 验收。当前 MCP server 没有直接创建 AgentRun 的工具，因此没有宣称不存在入口的端到端 MCP run 验收；现有 MCP 权限 middleware / tool-policy 定向测试通过。计数更新为 **22/56 项 verified、34 项 todo**。

## 2026-09-28 AN-D01 固化可信交付快照

CodeAgent 在标记 completed 前重新校验运行发起人的当前权限，并把完整 `ChangeSnapshot`（包括删除、二进制、未跟踪、截断和 omitted 项）保存成内容寻址产物；产物关联项目、事项、run、attempt、仓库和冻结 `input_version`，记录 base/head、目标树摘要与 `trusted_runner` 来源。MCP 回传仍是 `self_reported` / `pending_review`，`test_summary` 只是调用者声明。`created_by + operation_id` 的数据库唯一约束和规范化请求指纹让同键重放返回原回执，异内容或异元数据返回 409。文件使用配置化存储根、唯一临时文件、原子 hard-link 发布与 fsync；读取重新计算 SHA-256 和大小后才返回内容。Compose 的 backend/worker 共用 uploads 卷，默认目录为 `uploads/delivery_artifacts`。

新增 `ai_native_delivery` marker，固定验证 runner 快照及 attempt 关联、MCP 同键重放/冲突和自报信任等级、跨项目/仓库/输入版本拒绝、并发内容发布、数据库回执并发和内容篡改。以隔离 PostgreSQL 16 URL 执行 `pytest -q -m ai_native_delivery` **11 passed**；并发 PostgreSQL 回执用独立 Python 进程重新连接数据库和同一存储根，读取完整内容及原 SHA。CodeAgent/change snapshot/MCP/产物/迁移 SQLite 定向集合 **43 passed**；PostgreSQL 空库 migration `upgrade head` + `alembic check` **1 passed**。Ruff 全量通过；Pyright **0 errors / 0 warnings / 0 informations**；Compose config 解析和 `git diff --check` 通过。

实现提交 `94a07f2d5cf70f2faef6e8085817cf51fa6c6f89 feat(delivery): persist trusted versioned artifact receipts`。D01 自动化门槛 verified；当前未实际部署应用容器或接入真实 provider 结果签发，也未做生产 LIVE 交付。计数更新为 **23/56 项 verified、33 项 todo**。

## 2026-09-28 AN-D02 让审查状态与快照覆盖可判定

`run_independent_review` 现在返回严格的 ReviewOutcome：内容寻址 `snapshot_id`、`completed/partial/incomplete` 状态、模型实际覆盖文件、遗漏原因、findings 和独立 blocking 标记。为控制模型预算，本次仍只发第一段，但同一文件被切段或后续文件未发送时不再冒称完整；删除、二进制、截断、捕获遗漏均显式列出。独立审查要求精确的 `{"findings": [...]}` 响应；显式空列表是完整无发现，空文本、缺字段、错误结构与 provider 异常为 incomplete。静态安全扫描直接读取快照对应的新增 diff，并以 `source=static` 发现硬编码凭据等阻塞风险。

`open_pr` 审批始终由人工决定。审查阻塞、部分或不完整时，批准 API 要求单独填写 `risk_override_reason`，并将标记后的理由写入审批决策说明；审批 UI 展示 review/coverage、快照、覆盖与遗漏详情并收集例外原因。真实端到端回归还发现普通 Agent 的 `drive_coding_agent` 会在 checkpoint savepoint 内提交自身执行事务，修复为在该 savepoint 外运行，避免真实 ACP 子任务成功后被父步骤误记失败。

验证：`ai_native_review` 连续两次各 **7 passed**；真实 `/api/v1/ai/agents/run → drive_coding_agent → open_pr → approvals API` 合成密钥路径确认 `source=static`、`blocking=true`、始终暂停等待人工，缺少例外理由返回 409，带理由的人工决策被持久化。审查/运行时/审批/API 定向回归 **130 passed**；CodeAgent、checkpoint 与审批集合 **66 passed**，修复后的审批模块复跑 **31 passed**。前端全量 Vitest **138 passed / 25 files**，审批页 **17 passed**，lint/typecheck、OpenAPI 类型生成、全量 Ruff、Pyright（0 errors/0 warnings）及 diff 检查通过。

按用户指定边界再次复跑 `ai_native_i05` 两次，每次 **14 passed、1 skipped**；唯一跳过是当前环境未设置 PostgreSQL 测试 URL。此前该 marker 的显式 PostgreSQL 运行 **14 passed**（见前文 I05 记录）；本次共享 checkpoint 修复也经过 worker/CodeAgent 定向回归。没有对 `.env` 模型做新 LIVE 请求；上游 500/503 的旧证据保持，模型质量未评估。

代码提交 `035cf220999fd91f2e4270f2b0f6467e46f7eadb fix(review): gate decisions on actual snapshot coverage`。AN-D02 自动化门槛 verified，未执行生产 LIVE 验收。当前累计 **24/56 项 verified、32 项 todo**。

## AN-D03 将批准绑定到精确动作与输入

受管 Agent 审批在创建时冻结版本化 manifest 和规范化 SHA-256，内容包含工具及参数、项目/仓库/目标分支、运行 `input_version`、ContextBundle 内容摘要、受信任 DeliveryArtifact lineage、review record/snapshot、Git 工作区 tree 和 `remote_publish=false`。决策入口会校验摘要与当前动作、输入、审查及文件树；普通审批 CRUD 不能把关联 AgentRun 改为 approved。恢复时旧记录若缺少 manifest、manifest 被篡改、文件或动作改变，都会在调用工具前失败；worker 获得副作用锁后再次核验当前批准和发起者权限，`open_pr` 在本地创建提交前再核验 tree。批准人和时间写入 manifest，但不会被误作工具执行结果。审批页展示绑定版本、目标仓库/分支、tree/artifact、审查及远端发布权限。

本项补上已发现的 2 个审批单元测试旧替身：它们把工作区设为不存在的 `/tmp` 路径并 mock Git 命令，因此现在也 mock tree 摘要；真实 Git tree 仍由集成用例测量。新增 `ai_native_approval` 可重复门禁覆盖 manifest/tree 固化、文件/动作/目标篡改、冻结上下文篡改、受管 CRUD 拒绝、同内容重试、Git 提交边界、重复决策入队，以及 PostgreSQL 并发决策和重复恢复。

验证：以隔离 PostgreSQL URL 连续两次执行 `uv run --frozen pytest -m ai_native_approval -q`，各为 **15 passed, 2857 deselected**。清单、迁移、审批 service、API、Agent E2E 与相关 Agent service 定向集合 **79 passed**；显式 PostgreSQL `tests/postgres/test_approval_worker.py tests/postgres/test_migrations.py` **8 passed**。前端审批页面 **18 passed**，`npm run typecheck`、`npm run lint`、全量 Ruff、Pyright（**0 errors / 0 warnings / 0 informations**）和 `git diff --check` 通过。

后端全量 `uv run --frozen pytest -q` 在两个旧 Agent service 测试替身修正前观察到 **2756 passed、102 skipped、13 failed**。这 2 个替身问题已修，之后其用例通过，且 79 项定向集合通过；没有在修正后重跑五分钟全量。余下 11 个失败均在旧迁移 `ad6d0209c56b_ai_draft_decision_receipts.py` 的 SQLite `ALTER TABLE ... ALTER COLUMN ... DROP DEFAULT` 语法，未到达本项迁移；本项新迁移的定向测试及 PostgreSQL 空库升级/Alembic check 通过。未执行 `.env` 真实模型 LIVE 调用、外部远端 PR 发布或生产验收；本提交的发布权限仍明确限定为隔离工作区本地提交。

代码单项提交 `21511c9a480f31377629fbb2858749c88d65d136 feat(approvals): bind authorization to exact delivery inputs`。AN-D03 自动化门槛 verified，不代表生产 LIVE 验收。累计 **25/56 项 verified、31 项 todo**。

## 2026-09-28 AN-D04 建立外部发布意图与结果账本

新增 `delivery_publication_intents` 增量表和 `/api/v1/delivery/publications/` 授权创建/只读查询 API。`created_by + operation_id` 唯一键与规范化请求摘要保证同意图重放返回相同 marker/分支，异内容冲突 409。创建时校验批准 manifest 摘要、精确 `open_pr` 动作及 coding run、项目/仓库/可信 artifact lineage、输入版本、目标分支、完成状态和批准人当前权限。查询同时受项目权限与 API-key project scope 限制。worker 用例以原子租约和 token fencing 领取 pending/unknown，区分 succeeded/unknown/failed 回执；成功链接限定仓库相同 HTTPS host。外部 marker 和发布分支由 intent UUID 稳定生成。

新增的反例测试发现仅核对 manifest 与审批 payload 一致还不够：一份内容自洽的已批准 `open_pr` 若指向另一个 coding run，最初会被错误接受；现在它必须与 artifact 的实际 run lineage 一致。另覆盖不同/畸形 Git 分支、跨 provider/含凭据/非标准端口/fragment 的 PR URL、过期结果写入、并发创建/认领、local-only 批准拒绝及 scope/permission 隔离。迁移测试从前一版升级和降级 publication ledger，确认既有本地 `agent_runs.answer` 不变；前端 OpenAPI 类型已同步生成。

隔离 PostgreSQL 16 上连续两次执行 `RDTOOLS_TEST_POSTGRES_URL=... uv run --frozen pytest -m ai_native_publication -q`，各 **18 passed、2871 deselected**，包括独立 session 同键创建/claim 竞态和空库 Alembic upgrade + check。审批、交付产物和 publication 合并门禁 **44 passed、2845 deselected**。全量 Ruff、相关文件格式检查、Pyright（**0 errors / 0 warnings / 0 informations**）、OpenAPI 类型生成、前端 typecheck、SQLite migration 升降级与 `git diff --check` 通过。实现代码提交 `cf0c5a7f719e734a0ddc1e21f45c54e8952aa05e feat(delivery): model idempotent publication intents and receipts`。

边界仍是账本自动化 verified：没有 `.env` 模型调用、真实 Provider 写入或生产 LIVE 验收。当前 AN-D03 创建的 manifest 明确 `remote_publish=false`，故此账本会拒绝它们；新的远端批准入口和实际 PR 发布留给 AN-D05，不扩大旧批准权限。累计 **26/56 项 verified、30 项 todo**。

## 2026-09-28 AN-D07 按精确版本聚合必需 CI 检查

提交 `06c9102 feat(ci): verify required checks for exact delivery revisions` 新增 provider check attempt 表，按 integration、repository、PR、head SHA、check name、provider run 和 attempt 去重并保留状态及时间。GitHub `workflow_run`/`check_run` 接入持久 webhook inbox；`required_checks` 在集成写入时验证。聚合只接受批准 head 上每项必需检查的权威最新 attempt 全部 success。单条 success 不再改变 WorkItem 状态；未配置策略保持 unknown，缺失、运行中、失败和过期 head 分别呈现。GitHub reconcile 先读取 PR 的当前 head，发现它已经偏离批准 SHA 时直接返回 stale，不读取或复用新版本检查结果；否则查询 provider latest check runs 补缺失 webhook。CI 失败会以稳定 source key 关联当前 WorkItem，成功恢复时解决同一 Issue；未绑定交付的 Jenkins/GitHub 失败不再创建孤立 Issue。

验证：隔离 PostgreSQL URL 上连续两次 `uv run --frozen pytest -m ai_native_ci -q`，各 **18 passed、2888 deselected**。覆盖 webhook inbox→worker→check API、所有必需检查聚合与重跑、错仓库/新 head、provider current-head/check 查询、SQLite migration 升降级，以及独立 PostgreSQL session 重复收据和并发失败 Issue 去重。CI/artifact binding、CI webhook、AI 生命周期与未绑定失败回归 **14 passed**。改动文件 Ruff 和格式检查、Pyright（0 errors / 0 warnings / 0 informations）、PostgreSQL `alembic check`、OpenAPI 类型生成、frontend typecheck 和 `git diff --check` 通过。

边界：GitHub HTTP 行为由固定响应适配器测试，未请求真实 GitHub、未使用 `.env` 模型，也未做生产部署/LIVE 验收。计数更新为 **27/56 项 verified、29 项 todo**。

## 2026-09-28 AN-C01 非流式模型调用可归因计量

提交 `ce63e5fc546fc3473b9cb60120dff49e586daeea feat(ai-usage): record attributable non-streaming model calls` 接入 Provider usage observation 与 ContextVar 归因上下文，保留现有文本 API。OpenAI chat 和 embedding 响应、错误及超时会记录 provider request ID、tokens、延迟、价格版本、结果状态和 work item/run/job/attempt/draft 归属；账本通过独立 session 提交，不随业务事务回滚。Intake draft 在请求模型前分配稳定 draft ID；Agent 首次执行、重试和审批恢复传入执行归属。未知模型价格、缓存计数不可信或缺失时不估成零成本；项目预算汇总和 retry 会对未知 token/费用 fail closed。旧调用无项目归属写为 `unallocated`。迁移允许未知归属/用量，但降级前会拒绝丢弃未知、失败或 provider 元数据。

验证：`pytest -m ai_native_usage` 使用 SQLite **9 passed、2 skipped**；隔离 PostgreSQL 连续两次运行均 **11 passed**，包含并发重复调用幂等和归属冲突。用量/Provider 定向测试 **23 passed**；审批恢复与事项入口 **93 passed**；任务熔断、预算和重试 **19 passed**。Ruff 检查通过；Pyright **0 errors / 0 warnings / 0 informations**；PostgreSQL `alembic check` 显示无新差异。迁移升级保留旧账目、unknown 与失败状态的降级保护均有可重复 SQLite 用例。

**边界**：账本、归因及自动化 BE/M/PG 门槛 verified；没有新的真实 `.env` 模型请求或生产 LIVE 验收。之前 `.env` 端点的 500/503 证据仍有效，因此本项使用固定 Provider 替身，不能据此评价模型质量。累计 **28/56 项 verified、28 项 todo**。

## 2026-09-28 AN-C02 流式模型最终与中断用量

提交 `fb7b18474af4e128991751c32c6a3452091f951c feat(ai-usage): account for streaming and interrupted responses` 为 OpenAI、Anthropic、Google 与本地 OpenAI-compatible 流式回执加入 `usage_status=reported/unavailable` provider 明细；Provider 仍只向调用者 yield 文本。账本 observer 在 stream finally 持久化一次聚合回执，区分 success、network error、client cancellation/incomplete，并保留中断前已收到的 token；缺少回执保留空 token 与 `unknown` 测量状态，绝不以文本长度估算为 measured。

验证：四种 Provider 的协议测试 **49 passed**；新增 provider→独立账本 session 测试覆盖正常最终用量、网络断开、客户端取消与未返回 usage，**4 passed**。SQLite 上的 AI Native 用量 marker 连续两次均 **13 passed、2 skipped**；跳过项是 PostgreSQL 专用并发与空库迁移测试，C01 中记录的 PostgreSQL 两轮结果没有覆盖这些流式用例。Ruff 检查通过；Pyright **0 errors / 0 warnings / 0 informations**；`git diff --check` 通过。

**边界**：自动化 BE 门槛 verified；没有新的真实 `.env` 模型请求、生产部署或 LIVE 验收。累计 **29/56 项 verified、27 项 todo**。
