# 基础规则、MCP 与真实工作台

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 31 项，全部为待实施；执行前阅读总览中的提交规则与验证标记。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

<a id="A01"></a>

### A01 固定实施基线和兼容规则

- [x] **状态：已提交。** 见 [baseline.md](baseline.md)。
- **直接依赖：** 无。
- **修改范围：** docs/plans/2026-09-12-ai-native-implementation/；docs/architecture.md。
- **实施内容：** 记录当前 SHA、工作区差异、路由/工具清单和现有数据库 head；明确无项目事项的既有可见性、空 scope=不额外限制、旧混合批量接口的部分成功语义。
- **验收条件：** 完整记录当前全量检查结果及失败项；旧的 58 项测试标为继承证据；所有后续任务有唯一编号。
- **原子提交与兼容边界：** 文档提交，不改运行行为。
- **验证：** `DOC` + `FULL`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `docs(plan): record atomic AI-native implementation baseline`。

<a id="A02"></a>

### A02 将临时部署统一为单 Web worker

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** compose.yaml；backend/docker-entrypoint.sh；backend/app/core/config.py；README.md；tests/test_config_production.py。
- **实施内容：** 默认 WEB_CONCURRENCY 改为 1；在进程内事件模式下对多 worker 配置明确报错；说明该模式不能恢复进程中断任务。
- **验收条件：** 默认 Compose 和入口脚本一致；显式不支持的并发配置启动失败并解释原因；普通 API 健康检查可用。
- **原子提交与兼容边界：** R24 完成前保持此约束；不修改用户 .env。
- **验证：** `BE` + `OPS`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(deploy): require one worker for in-process execution`。

<a id="A03"></a>

### A03 修正 MCP 事务的提交条件

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** backend/mcp_server/session.py；backend/tests/mcp_server_tests/test_session.py。
- **实施内容：** 请求正常结束时提交已开启事务，不以 session.new/dirty 判断 flush 后是否有写入；异常统一回滚，保留调用方事务职责。
- **验收条件：** 用两个独立 session 验证 flush 后创建/更新/删除确实持久化；异常后第二个 session 看不到变更；纯读取不产生业务写入。
- **原子提交与兼容边界：** 保持 get_db_session 的调用形式；不顺带迁移工具。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(mcp): commit flushed writes at request completion`。

<a id="A04"></a>

### A04 保留并传递执行身份与 API Key scope

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** backend/app/core/execution_context.py（新）；backend/mcp_server/auth.py、session.py、transports.py；相关认证测试。
- **实施内容：** 增加不可变执行上下文，携带 user_id、actor_type、入口、项目/实体 scopes、correlation_id；HTTP、MCP 均从认证结果构建；请求结束恢复 ContextVar token。
- **验收条件：** 并发请求身份不串线；缺少身份的受保护调用拒绝；空 scope 沿用未额外限制语义，畸形 scope 拒绝；撤销/过期 key 无法继续新操作。
- **原子提交与兼容边界：** 现有 User 依赖保留，由 Adapter 构造上下文；不赋予 agent 系统权限。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(auth): propagate scoped execution context`。

<a id="A05"></a>

### A05 集中事项读取与责任人资格规则

- [x] **状态：已提交。**
- **直接依赖：** [A04](01-foundation.md#A04)。
- **修改范围：** backend/app/work_items/access.py（新）、queries.py、router.py；backend/tests/test_work_item_access.py（新）。
- **实施内容：** 提供按身份读取单项/集合及校验关联对象、owner 的用例；统一项目成员权限与 scope 交集；项目负责人沿用当前成员授权规则；无项目事项保持现行规则。
- **验收条件：** 非成员及 scope 外对象不可读；列表过滤在分页前执行；owner 必须存在、有效且为适用项目的人类成员；跨项目 parent/team/portfolio 组合被拒绝。
- **原子提交与兼容边界：** 先替换 Web 读取和 owner 校验调用点；不新增事项生命周期状态。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `refactor(work-items): centralize access and owner validation`。

<a id="A06"></a>

### A06 集中单个事项创建

- [x] **状态：已提交。**
- **直接依赖：** [A05](01-foundation.md#A05)。
- **修改范围：** backend/app/work_items/commands.py（新）、router.py；backend/tests/test_work_item_commands.py（新）。
- **实施内容：** 实现 create_work_item 用例：校验关联对象和权限、设置 reporter、写事项及审计；Web POST 迁入；事务由调用方提交。
- **验收条件：** 原合法请求响应不变；agent owner、越权项目和无效关联均拒绝；审计失败不留下正式事项。
- **原子提交与兼容边界：** 保持已有 HTTP 路径与响应；模型/迁移无变化。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `refactor(work-items): route creation through a governed use case`。

<a id="A07"></a>

### A07 对全部事项修改应用版本约束

- [x] **状态：已提交。**
- **直接依赖：** [A06](01-foundation.md#A06)。
- **修改范围：** backend/app/work_items/commands.py、status.py、router.py、schemas.py；相关事项测试。
- **实施内容：** 将普通字段更新迁入用例；带 expected_revision 的任意修改都执行比较更新；一次同时改状态与字段只增加一次 revision；项目迁移校验源/目标权限及关联对象。
- **验收条件：** 描述或 owner 修改也增加 revision；过期版本返回 409 且所有字段不变；显式 null 的清空语义保留；无实质变更不制造额外版本。
- **原子提交与兼容边界：** 旧调用允许不带版本但仍递增；受控客户端随后补齐 expected_revision。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(work-items): enforce revisions for all mutations`。

<a id="A08"></a>

### A08 让旧批量 CRUD 复用单项规则

- [x] **状态：已提交。**
- **直接依赖：** [A07](01-foundation.md#A07)。
- **修改范围：** backend/app/work_items/router.py、operations.py、commands.py；tests/test_work_items_api.py、test_work_items_extra.py。
- **实施内容：** 批量创建/更新/删除复用身份、owner、关联和版本规则；保留旧 /bulk 的逐项错误协议；单项状态与其他字段失败时不残留部分修改。
- **验收条件：** 非法 owner 不从批量路径进入；单项失败不会改其余字段；历史混合批量成功/失败语义有契约测试；不改变专用原子流转接口。
- **原子提交与兼容边界：** 明确区分混合 CRUD 与一次批量状态流转；不把两者强行改成同一协议。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(work-items): apply governed rules to legacy bulk CRUD`。

<a id="A09"></a>

### A09 统一事项变更审计与 actor 归因

- [x] **状态：已提交。**
- **直接依赖：** [A07](01-foundation.md#A07)、[A08](01-foundation.md#A08)、[A26](01-foundation.md#A26)。
- **修改范围：** backend/app/work_items/commands.py、status.py；backend/app/audit_logs/service.py；test_actor_annotation.py、test_work_item_status_use_case.py。
- **实施内容：** 为创建、字段修改、单个/批量状态流转写结构化审计：actor、入口、from/to、before/after revision、correlation_id；随业务事务提交。
- **验收条件：** 一次逻辑修改只有一份审计；失败事务无成功审计；agent/human/system 正确；批量流转任一失败全部不变。
- **原子提交与兼容边界：** 复用 AuditLog，不另建一套活动事实表；原性能基准继续适用。
- **验证：** `BE` + `PG` + `PERF`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(audit): record governed work item mutations`。

<a id="A10"></a>

### A10 让 MCP 事项查询复用可见性规则

- [x] **状态：已提交。**
- **直接依赖：** [A03](01-foundation.md#A03)、[A05](01-foundation.md#A05)。
- **修改范围：** backend/mcp_server/tools/work_items.py；tests/mcp_server_tests/test_work_items_tools.py。
- **实施内容：** 迁移 list/get 到共享查询用例；分页、计数、scope 和项目权限同口径；明确当前不支持的 sprint 过滤参数，不再静默忽略。
- **验收条件：** scope 外事项在结果和 total 中均不出现；按 ID 不绕过权限；分页上限有效；不支持参数返回可识别错误。
- **原子提交与兼容边界：** 保留工具名和 JSON 返回外形；不一次改变全部 MCP 返回协议。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(mcp): scope work item reads through shared queries`。

<a id="A11"></a>

### A11 让 MCP 单项写入复用事项用例

- [x] **状态：已提交。**
- **直接依赖：** [A06](01-foundation.md#A06)、[A07](01-foundation.md#A07)、[A09](01-foundation.md#A09)、[A10](01-foundation.md#A10)。
- **修改范围：** backend/mcp_server/tools/work_items.py；test_work_items_tools.py、test_owner_human_only.py。
- **实施内容：** 迁移 create/update/assign/delete/transition；工具参数增补可选 expected_revision；统一错误码、owner 语义和变更审计。
- **验收条件：** Web 与 MCP 对同身份/同输入产生同业务结果；非法状态、越权、agent owner、过期版本均拒绝；成功写入在新事务可见。
- **原子提交与兼容边界：** 工具名不变；旧未传版本请求暂兼容，帮助说明鼓励带版本。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(mcp): use governed work item commands`。

<a id="A12"></a>

### A12 实现 MCP 批量状态流转的全有或全无

- [x] **状态：已提交。**
- **直接依赖：** [A08](01-foundation.md#A08)、[A11](01-foundation.md#A11)。
- **修改范围：** backend/mcp_server/tools/work_items.py；backend/app/work_items/status.py；test_work_items_tools.py。
- **实施内容：** 新增明确的原子批量流转工具；旧 bulk_update 涉及共同目标状态时复用同一用例；混合字段请求事先校验或拒绝不支持的组合，禁止先写再报错。
- **验收条件：** 任何目标无权限/不存在/版本冲突/非法流转时无状态被修改；无权限错误不泄露 ID；纯字段旧批量行为按 A01 契约保留。
- **原子提交与兼容边界：** 旧工具文档注明状态操作原子性；新增工具参数包含 expected_revisions。
- **验证：** `BE` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(mcp): make bulk status transitions atomic`。

<a id="A13"></a>

### A13 让内置 Agent 事项写入复用规则

- [x] **状态：已提交。**
- **直接依赖：** [A09](01-foundation.md#A09)。
- **修改范围：** backend/app/ai/services/mutating_service.py；backend/app/ai/agents/tools.py；test_ai_enhancements.py。
- **实施内容：** 移除直接更新 WorkItem 的路径；从 AIService 身份构造执行上下文；调用共享创建/指派/状态用例；显式接收预期版本。
- **验收条件：** 与 Web/MCP 相同的拒绝条件成立；审批不是越权豁免；方法执行结果与实际数据库状态一致。
- **原子提交与兼容边界：** 此步保持旧工具注册；旧内容生成工具在 D18 才切为草稿。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(agent): govern work item mutations through shared use cases`。

<a id="A14"></a>

### A14 让 Git 回调使用受治理状态流转

- [x] **状态：已提交。**
- **直接依赖：** [A09](01-foundation.md#A09)。
- **修改范围：** backend/app/git_integration/service.py；tests/test_git_integration.py、test_git_integration_extra.py。
- **实施内容：** 清点提交/PR 回调的状态修改；用集成关联项目构造受限 system 上下文，经共享用例流转；无效关联记录未处理原因。
- **验收条件：** 伪造其他项目事项引用不会更新；工作流不允许时状态不动；重复回调不重复推进相同状态或生成成功审计。
- **原子提交与兼容边界：** 保留 Git 引用语法；不在该任务新增 PR 发布器。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(integrations): govern Git-driven work item transitions`。

<a id="A15"></a>

### A15 让自动化使用受治理事项操作

- [x] **状态：已提交。**
- **直接依赖：** [A09](01-foundation.md#A09)。
- **修改范围：** backend/app/automations/service.py；tests/test_automations*.py（按现有文件定位）。
- **实施内容：** 清点自动化中的创建、owner 和状态变更；固定项目权限范围；调用共享用例并保留触发关联 ID，阻止同事件递归重复执行。
- **验收条件：** 自动化不跨项目、不设置 agent owner、不绕过工作流；业务拒绝有可查看结果；失败不伪装成功。
- **原子提交与兼容边界：** 保留规则输入格式和未受影响动作；不重写通用自动化引擎。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(automations): apply shared work item policies`。

<a id="A16"></a>

### A16 定义 MCP 工具授权声明与解析规则

- [x] **状态：已提交。**
- **直接依赖：** [A04](01-foundation.md#A04)。
- **修改范围：** backend/mcp_server/tool_policy.py（新）；backend/mcp_server/tools/_helpers.py；tests/mcp_server_tests/test_tool_policy.py（新）。
- **实施内容：** 为工具声明资源、动作、对象/项目参数和集合查询方式；增加身份+scope+业务权限检查入口；返回可用于查询过滤的授权范围，不能只检查传入 project_id。
- **验收条件：** 给定对象 ID 可解析真实项目；参数项目与对象项目不符拒绝；集合查询在查询前过滤；未知策略拒绝而非放行。
- **原子提交与兼容边界：** 先提供内部能力，不启用全局注册守卫；已有工具行为暂不受影响。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): define tool authorization policies`。

<a id="A17"></a>

### A17 登记事项与计划类 MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{projects,work_items,requirements,sprints}.py；策略测试。
- **实施内容：** 逐个登记项目、事项、需求和迭代工具的资源、动作、真实项目解析及集合过滤；每个批量目标校验；现有事项用例继续负责业务约束。
- **验收条件：** 每个已登记工具均有允许/拒绝样例；scope、角色、对象真实项目三者同时生效；不改动工具业务返回。
- **原子提交与兼容边界：** 只处理这四个域的授权声明和查询适配；其余直接项目归属域拆到 A28/A29。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize project-owned tool operations`。

<a id="A18"></a>

### A18 登记多态对象 MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{comments,attachments,time_logs}.py；策略测试。
- **实施内容：** 评论、附件和工时工具从父对象解析真实项目与权限；多态类型建立显式允许表；集合查询只返回可见父对象范围，不能只过滤返回后的前一页。
- **验收条件：** 跨项目父对象不可引用/读取；悬空或未知多态记录拒绝；个人作者权限与项目权限按现有规则取交集。
- **原子提交与兼容边界：** 只处理该组三类间接对象；个人与全局工具分别在 A30/A31 登记。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize indirect and global tool resources`。

<a id="A19"></a>

### A19 启用 MCP 授权守卫并验证注册完整性

- [x] **状态：已提交。**
- **直接依赖：** [A10](01-foundation.md#A10)、[A11](01-foundation.md#A11)、[A12](01-foundation.md#A12)、[A17](01-foundation.md#A17)、[A18](01-foundation.md#A18)、[A28](01-foundation.md#A28)、[A29](01-foundation.md#A29)、[A30](01-foundation.md#A30)、[A31](01-foundation.md#A31)。
- **修改范围：** backend/mcp_server/server.py、transports.py、tools/_helpers.py；test_tool_registration.py、test_integration.py。
- **实施内容：** 在工具调度层启用策略检查并把过滤条件送入共享查询助手；无法注入过滤的专用列表适配到授权查询；新增工具未声明策略即注册测试失败。
- **验收条件：** 全部注册工具有策略；实际 HTTP 调用验证 scope 生效；同连接多请求身份隔离；拒绝发生在业务副作用之前。
- **原子提交与兼容边界：** 启用前运行整套 MCP 测试；缺策略不靠全局禁用所有工具兜底。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(mcp): enforce authorization for every registered tool`。

<a id="A20"></a>

### A20 增加跨入口规则一致性回归

- [x] **状态：已提交。**
- **直接依赖：** [A12](01-foundation.md#A12)、[A13](01-foundation.md#A13)、[A14](01-foundation.md#A14)、[A15](01-foundation.md#A15)、[A19](01-foundation.md#A19)。
- **修改范围：** backend/tests/test_work_item_entrypoint_contract.py（新）。
- **实施内容：** 用同一测试场景通过 Web、MCP、内置 Agent 实际 Adapter 调用；覆盖读取、owner、版本、工作流、审计和原子批量；至少一次新 session 验证持久化。
- **验收条件：** 三入口允许/拒绝与最终事实一致；用例不通过 mock 掉被验证的权限/事务/用例 Module；测试在 CI 自动运行。
- **原子提交与兼容边界：** 补跨入口集成证据；前面各任务仍必须已有自己的测试，不能把测试延期到此。
- **验证：** `BE` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(work-items): verify policy parity across entry points`。

<a id="A21"></a>

### A21 修正工作台加载与失败状态

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** frontend/src/pages/Workspace.tsx；frontend/src/__tests__/pages/Workspace.test.tsx（新）。
- **实施内容：** 移除默认 demoItems 和失败回退；明确 loading/empty/error/retry；刷新时间只在成功取数时更新；列表卡片链接真实事项。
- **验收条件：** 失败不展示虚构事项；重试可恢复；空列表为零；刷新失败时旧数据显式标记过期。
- **原子提交与兼容边界：** 先保留现有列表接口；全量统计由 A24/A25 替换。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(workspace): show real loading and failure states`。

<a id="A22"></a>

### A22 修正仪表盘模拟数据回退

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** frontend/src/pages/Dashboard.tsx；frontend/src/__tests__/pages/Dashboard.test.tsx（新）。
- **实施内容：** 移除失败时保留 mock 项目/需求/活动；各数据区域独立显示错误与重试；部分成功不抹掉成功区域。
- **验收条件：** 项目成功而活动失败时状态分别准确；空项目不出现示例统计；更新失败不变成成功。
- **原子提交与兼容边界：** 只修改该页面远程状态，不重设计图表。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(dashboard): distinguish missing data from request failures`。

<a id="A23"></a>

### A23 修正仓库页虚构成功与代码回退

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** frontend/src/pages/Repositories/{index.jsx,CreateRepoModal.jsx,RepoDetail.jsx,mock.ts}；对应页面测试（新）。
- **实施内容：** 移除仓库创建失败时追加本地假记录、读取失败时展示示例代码；区分空仓库/空目录/请求失败；保留表单便于重试。
- **验收条件：** 失败创建不进列表；失败读文件不展示假源码；真实空目录正确显示；成功创建使用后端 ID。
- **原子提交与兼容边界：** mock 可保留为测试 fixture，生产页面不引用；不新增代码编辑器。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(repositories): report failed operations without mock data`。

<a id="A24"></a>

### A24 提供按权限聚合的我的工作接口

- [x] **状态：已提交。**
- **直接依赖：** [A05](01-foundation.md#A05)、[D01](02-ai-drafts.md#D01)、[D03](02-ai-drafts.md#D03)、[R03](03-execution.md#R03)。
- **修改范围：** backend/app/workspace/{router,queries,schemas}.py（新）；backend/app/main.py；tests/test_workspace_api.py（新）。
- **实施内容：** 聚合待整理、本人负责、待采纳、待审批、失败运行和待验证；定义 each category 的负责人/可见性口径；返回全量 count、分页列表和 as_of。
- **验收条件：** 超过 50 条时 count 正确；隐藏项目不出现在统计；尚未具备的类别明确为空；同一对象不在同一类别重复。
- **原子提交与兼容边界：** 新增接口不替换原事项列表；新路径响应类型同提交生成。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(workspace): aggregate scoped work queues`。

<a id="A25"></a>

### A25 工作台接入可操作队列

- [x] **状态：已提交。**
- **直接依赖：** [A21](01-foundation.md#A21)、[A24](01-foundation.md#A24)。
- **修改范围：** frontend/src/pages/Workspace.tsx；frontend/src/api/client.ts；Workspace 页面测试。
- **实施内容：** 用 A24 真实聚合统计；为每类队列提供进入对象的动作；显示刷新状态、分页与筛选；URL 保留项目上下文。
- **验收条件：** 统计不由前 50 条估算；点击直达事项/草稿/审批/运行；权限不足和删除对象可恢复导航。
- **原子提交与兼容边界：** 不删除旧独立页面和深链接；AI 专页继续用于运行管理。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(workspace): surface actionable delivery queues`。

<a id="A26"></a>

### A26 建立 PostgreSQL 关键行为测试入口

- [x] **状态：已提交。**
- **直接依赖：** [A01](01-foundation.md#A01)。
- **修改范围：** .github/workflows/ci.yml；backend/tests/conftest.py；backend/tests/postgres/（新）；README.md。
- **实施内容：** 添加与生产主版本一致的临时 PostgreSQL CI 作业；提供独立事务/连接 fixtures；为 revision CAS、原子批量和干净迁移建立真实数据库检查；只接收显式测试数据库。
- **验收条件：** 并发测试使用两个独立连接；运行前拒绝明显非测试数据库；SQLite 原有测试仍通过；清理和迁移检查自动执行。
- **原子提交与兼容边界：** 只新增 CI 测试依赖/配置；不修改生产数据库。
- **验证：** `BE` + `PG` + `M` + `OPS`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(db): add PostgreSQL concurrency and migration gates`。

<a id="A27"></a>

### A27 完善主链缺陷回链与发布导航

- [x] **状态：已提交。**
- **直接依赖：** [A07](01-foundation.md#A07)、[D07](02-ai-drafts.md#D07)。
- **修改范围：** backend/app/test_runs/service.py；frontend/src/pages/{TestRuns,TestCases,Releases,WorkItems}.tsx；相关主链测试。
- **实施内容：** 按已有行为补齐测试失败→缺陷事项→原测试结果的双向可追踪链接，以及事项到计划/测试/发布的导航；只修复实际缺口，不复制领域记录。
- **验收条件：** 从失败测试能找到对应缺陷并回到来源；重复操作不生成不可识别的重复缺陷；完成主链所需关联可从界面访问。
- **原子提交与兼容边界：** 原测试结果/缺陷模型作为事实来源；缺陷创建复用 A06；不改变发布自动化策略。
- **验证：** `BE` + `FE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery): complete test defect and release navigation`。

<a id="A28"></a>

### A28 登记测试与发布类 MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{test_cases,test_runs,releases}.py；对应策略测试。
- **实施内容：** 声明对象真实项目、资源动作和列表过滤；采纳/测试执行等动作继续走对应受治理用例，不以通用 CRUD 替代。
- **验收条件：** 读取、创建、执行和发布相关权限均有允许/拒绝样例；间接关联的 test_case/work_item 不跨项目；现有返回形状保持。
- **原子提交与兼容边界：** 只迁移这三个域；不扩展测试和发布功能。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize testing and release tools`。

<a id="A29"></a>

### A29 登记项目配置与风险类 MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{risks,custom_fields,integrations,webhooks,dashboards}.py；策略测试。
- **实施内容：** 按真实项目登记配置读取/修改/管理操作；webhook/integration secrets 在原授权响应规则下处理，不因通用格式化意外扩散。
- **验收条件：** viewer 不能管理配置；scope 外配置不可读取；全局管理员仍受显式 key scope 限制；集合计数不泄露隐藏项目。
- **原子提交与兼容边界：** 仅授权适配；不重写这些域的业务实现。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize project configuration tools`。

<a id="A30"></a>

### A30 登记个人数据与知识类 MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{wiki,filters,notifications}.py；策略测试。
- **实施内容：** Wiki 页经 space 解析项目；筛选器/通知经所有者及既有共享规则过滤；未传项目时也进行完整可见性限制。
- **验收条件：** 不能读他人私有通知/筛选器；隐藏 Wiki 空间页不可见；合法共享内容保持可用；查询过滤先于 limit。
- **原子提交与兼容边界：** 不改变通知发送行为；只实施访问规则。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize knowledge and personal resources`。

<a id="A31"></a>

### A31 登记组织、审计、报表与 AI MCP 工具

- [x] **状态：已提交。**
- **直接依赖：** [A16](01-foundation.md#A16)。
- **修改范围：** backend/mcp_server/tool_policy.py；tools/{portfolios,teams,audit_logs,reports,ai}.py；策略测试。
- **实施内容：** 为全局管理、项目汇总和 AI 分析声明真实访问规则；报表限定源数据集合；AI 调用继承同身份，不凭参数访问其他项目。
- **验收条件：** 普通用户无法调用系统管理；报表不汇总隐藏项目；无权限数据不送模型；全部剩余工具在注册清单中闭合。
- **原子提交与兼容边界：** 如实际工具目录还有未列文件，本提交先补清单并按相同对象类别加入对应任务，不默认放行。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(mcp): authorize organization reporting and AI tools`。

