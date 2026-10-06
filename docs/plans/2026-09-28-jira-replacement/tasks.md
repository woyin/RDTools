# RDTools 实施任务卡

修订日期：2026-10-01。本文件由 [tasks.json](tasks.json) 同源生成；状态以 JSON 为准。历史状态未因规划修订升级。顺序与门禁见[计划总览](README.md)，边界见[产品范围](product-scope.md)。

## 任务总览

| ID | 阶段 | 优先级 | 状态 | 标题 | 依赖 |
|---|---|---|---|---|---|
| [JR-P00](#jr-p00) | baseline | P0 | accepted | 恢复基线全绿：修复 master 上的既有回归 | — |
| [JR-A01](#jr-a01) | baseline | P0 | accepted | 统一模型配置加载：本地开发读取 .env 与 CPA_* 别名 | JR-P00 |
| [JR-A02](#jr-a02) | baseline | P0 | accepted | AI 可用性状态接口与显性失败 | JR-A01 |
| [JR-A03](#jr-a03) | baseline | P0 | accepted | Embedding 可配置、显式降级与熔断 | JR-A01 |
| [JR-A04](#jr-a04) | baseline | P0 | accepted | 真实模型冒烟基线 | JR-A02, JR-A03 |
| [JR-B01](#jr-b01) | baseline | P0 | accepted | 核心导航与模块开关 | JR-P00 |
| [JR-M01](#jr-m01) | baseline | P0 | accepted | 事项编号 PROJECTKEY-N 与编号解析 | JR-P00 |
| [JR-M02](#jr-m02) | baseline | P0 | accepted | 事项类型层级 epic / story / subtask | JR-P00 |
| [JR-M03](#jr-m03) | baseline | P0 | accepted | 故事点、解决结果与标签 | JR-P00 |
| [JR-M04](#jr-m04) | baseline | P0 | accepted | 排序字段 rank（分数索引） | JR-P00 |
| [JR-W01](#jr-w01) | baseline | P0 | accepted | 状态分类与看板列配置 | JR-P00 |
| [JR-M08](#jr-m08) | baseline | P0 | accepted | Requirement 并入 WorkItem（数据迁移、消费方切换、下线 /requirements） | JR-M01, JR-M02, JR-M03, JR-M04 |
| [JR-M05](#jr-m05) | baseline | P0 | accepted | Issue 数据并入 WorkItem（结构、数据迁移、别名） | JR-M08 |
| [JR-M06](#jr-m06) | baseline | P0 | accepted | 切换 Issue 消费方并下线 /issues | JR-M05 |
| [JR-M09](#jr-m09) | baseline | P0 | accepted | SprintItem 收窄为迭代成员关系 | JR-M03, JR-M04, JR-W01, JR-M06, JR-M08 |
| [JR-W02](#jr-w02) | management | P0 | accepted | 项目自定义状态 | JR-W01, JR-R00 |
| [JR-U01](#jr-u01) | baseline | P0 | accepted | 事项详情页与永久链接 | JR-M01, JR-M02, JR-M03, JR-W01 |
| [JR-U02](#jr-u02) | baseline | P0 | accepted | Markdown 编辑渲染、粘贴图片与 @提及 | JR-U01 |
| [JR-U03](#jr-u03) | baseline | P0 | accepted | 看板：拖拽流转、排序、泳道与快速过滤 | JR-M04, JR-W01, JR-U01, JR-M09 |
| [JR-U04](#jr-u04) | baseline | P0 | accepted | Backlog 与迭代规划 | JR-M04, JR-M09, JR-U01 |
| [JR-U05](#jr-u05) | baseline | P0 | accepted | 查询语言 RQL：解析、编译与权限 | JR-M01, JR-M03, JR-W01, JR-M09 |
| [JR-U06](#jr-u06) | baseline | P0 | accepted | 事项搜索页、保存过滤器与导出 | JR-U05, JR-U01 |
| [JR-U07](#jr-u07) | baseline | P0 | accepted | 批量编辑 | JR-U06 |
| [JR-U08](#jr-u08) | baseline | P0 | accepted | 关注者与通知事件 | JR-U02 |
| [JR-U09](#jr-u09) | baseline | P0 | accepted | 邮件通知 | JR-U08 |
| [JR-U10](#jr-u10) | management | P0 | accepted | 看板、Backlog、详情实时刷新 | JR-U03, JR-U04, JR-U08, JR-R00 |
| [JR-U11](#jr-u11) | management | P0 | accepted | 项目导航、快速创建与快捷键 | JR-U01, JR-U03, JR-U04, JR-U06, JR-B01 |
| [JR-U12](#jr-u12) | management | P0 | accepted | 迭代报表对齐统一模型 | JR-M09, JR-W01 |
| [JR-U13](#jr-u13) | expansion | P1 | accepted | Git 提交、分支、PR 按事项编号关联 | JR-M01, JR-U01 |
| [JR-AI00](#jr-ai00) | ai_core | P0 | accepted | AI 功能注册与项目级开关 | JR-A02 |
| [JR-AI01](#jr-ai01) | ai_core | P0 | accepted | 一句话或粘贴文本生成事项草稿 | JR-AI00, JR-U01, JR-U11, JR-AI10 |
| [JR-AI02](#jr-ai02) | expansion | P1 | accepted | 创建与详情中的疑似重复提示 | JR-A03, JR-AI01 |
| [JR-AI03](#jr-ai03) | expansion | P1 | accepted | 自然语言转查询 | JR-AI00, JR-U05, JR-U06 |
| [JR-AI04](#jr-ai04) | expansion | P1 | accepted | 事项摘要 | JR-AI00, JR-U01, JR-U02 |
| [JR-AI05](#jr-ai05) | expansion | P1 | accepted | 智能分诊建议 | JR-AI00, JR-U01 |
| [JR-AI06](#jr-ai06) | ai_core | P0 | accepted | 拆分子项与验收标准草稿 | JR-AI00, JR-U01, JR-M02, JR-AI12, JR-AI10 |
| [JR-AI07](#jr-ai07) | expansion | P1 | accepted | 迭代规划助手 | JR-AI00, JR-U04, JR-PM02, JR-PM03 |
| [JR-AI08](#jr-ai08) | expansion | P1 | accepted | 站会、周报与回顾草稿 | JR-AI00, JR-U12, JR-PM05 |
| [JR-AI09](#jr-ai09) | expansion | P1 | accepted | 项目 AI 助手侧栏 | JR-AI03, JR-U05 |
| [JR-AI10](#jr-ai10) | ai_core | P0 | accepted | AI 预算与采纳统计 | JR-AI00 |
| [JR-AI11](#jr-ai11) | ai_core | P0 | accepted | 核心需求 AI 评测与后续模型回归 | JR-AI01, JR-AI12, JR-AI06, JR-R01, JR-AI10 |
| [JR-Q01](#jr-q01) | acceptance | P0 | accepted | 权限矩阵回归 | JR-W02, JR-U10, JR-U07, JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-PM05, JR-AI01, JR-AI12, JR-AI06, JR-AI10 |
| [JR-Q02](#jr-q02) | acceptance | P0 | accepted | 核心管理性能与规模基线 | JR-U06, JR-U03, JR-U04, JR-PM05 |
| [JR-Q03](#jr-q03) | acceptance | P0 | accepted | 传统计划、敏捷迭代与缺陷的端到端旅程 | JR-U11, JR-U10, JR-W02, JR-U12, JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-PM05 |
| [JR-L01](#jr-l01) | acceptance | P0 | todo | 真实项目与迭代试运行验收 | JR-Q01, JR-Q02, JR-Q03, JR-Q04 |
| [JR-J01](#jr-j01) | out_of_scope | excluded | out_of_scope | JIRA Server/DC 连接、映射预检与试运行报告 | JR-W02 |
| [JR-J02](#jr-j02) | out_of_scope | excluded | out_of_scope | 导入事项、层级、链接、迭代、版本、组件、标签 | JR-J01 |
| [JR-J03](#jr-j03) | out_of_scope | excluded | out_of_scope | 导入评论、附件与变更历史 | JR-J02 |
| [JR-J04](#jr-j04) | out_of_scope | excluded | out_of_scope | 增量同步与切换手册 | JR-J03 |
| [JR-L02](#jr-l02) | acceptance | P0 | todo | 新项目正式采用验收 | JR-L01 |
| [JR-R00](#jr-r00) | baseline | P0 | accepted | 当前工作区基线与待验收实现核验 | — |
| [JR-R01](#jr-r01) | management | P0 | accepted | 核心页面真实数据与显性失败 | JR-R00, JR-A02 |
| [JR-PM01](#jr-pm01) | management | P0 | accepted | 工时权限与估算记录闭环 | JR-U01, JR-R00 |
| [JR-PM02](#jr-pm02) | management | P0 | accepted | 人员分配与日期区间容量规划 | JR-PM01, JR-M09, JR-U04 |
| [JR-PM03](#jr-pm03) | management | P0 | accepted | 事项依赖与阻塞治理 | JR-U01, JR-W02 |
| [JR-PM04](#jr-pm04) | management | P0 | accepted | 统一事项时间线与里程碑计划 | JR-PM02, JR-PM03, JR-U11 |
| [JR-PM05](#jr-pm05) | management | P0 | accepted | 工时人员依赖与缺陷管理报表 | JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-U12 |
| [JR-AI12](#jr-ai12) | ai_core | P0 | accepted | 需求完善草稿与字段差异采纳 | JR-AI00, JR-AI10, JR-U01, JR-R01 |
| [JR-AI13](#jr-ai13) | expansion | P1 | accepted | 事项验收项关联测试用例草稿 | JR-AI12, JR-AI06 |
| [JR-AU01](#jr-au01) | automation | P2 | accepted | 事件和定时 AI 草稿规则 | JR-AI00, JR-AI10, JR-AI12, JR-AI06, JR-AI08 |
| [JR-AU02](#jr-au02) | automation | P2 | accepted | AI 自动化运行记录与故障治理 | JR-AU01 |
| [JR-Q04](#jr-q04) | acceptance | P0 | accepted | 需求完善和拆分的端到端与质量验收 | JR-AI01, JR-AI12, JR-AI06, JR-AI10, JR-AI11 |

## M0 AI 接通与收敛

### JR-P00

**恢复基线全绿：修复 master 上的既有回归**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：无。

范围：backend/alembic/versions/ad6d0209c56b_ai_draft_decision_receipts.py；backend/tests/test_ai_phase2.py；backend/tests/test_approval_manifest.py；backend/tests/test_integrations_extra.py；backend/app/integrations/*（仅当根因在产品代码）；backend/app/execution/*、backend/app/ai/agents/*（仅当 PG 失败根因在产品代码）；backend/tests/postgres/test_job_dispatch.py；backend/tests/postgres/test_tool_effect_receipts.py；frontend/e2e/main-delivery-chain.spec.ts 或对应前端页面。

设计：规划时（基线 SHA 见 tasks.json）运行 verify-all.sh 的实测结果：BE 19 个失败、MIG 失败、PG 9 个失败、E2E 1 个失败，均为近期提交引入的回归，与本计划无关。已知根因与线索：(1) 迁移 ad6d0209c56b 用 op.alter_column(..., server_default=None) 删除默认值，SQLite 不支持 ALTER COLUMN ... DROP DEFAULT，空库从头升级失败，导致 MIG 门禁与 11 个迁移测试失败（test_actor_foundation_migration、test_ai_decision_metrics_migration、test_ai_schedule_migration、test_executable_specs_migration、test_job_lineage_migration、test_scheduled_job_lineage_migration、test_tool_receipts_migration）。修复方向：改用 batch_alter_table，或仅在非 SQLite 方言上执行删除默认值；必须保证 PostgreSQL 上的最终 schema 不变，并且 alembic check 无漂移。(2) test_approval_manifest 的 FakeAIService 不接受新增的 usage_context 参数（来自近期用量归因提交）。(3) test_ai_phase2 中 6 个用例的 mock 方式失效（'method' object has no attribute 'return_value'）。(4) test_integrations_extra::test_webhook_github_actions_failure_creates_issue 断言失败 0 == 1：需判断是产品回归（失败事件不再创建缺陷）还是测试过时，并给出证据。(5) PG：test_job_dispatch 的并发创建（2 个）与 test_tool_effect_receipts 的授权变化和重启复用回执（7 个）失败，其中有“DID NOT RAISE DBAPIError”。先用 git log/bisect 找到引入提交，再修复根因。(6) E2E main-delivery-chain 找不到占位符为 /粘贴需求/ 的输入框：判断是界面回归还是测试过时。原则：先复现，再定位引入提交，修复根因。禁止删除、跳过、标记 xfail 或放宽断言来“变绿”；只有在证明测试本身错误时才能修改测试，并在执行记录中写明证据。每一类问题单独提交。

验收标准：

- verify-all.sh 全部门禁通过（含 PG 实际执行、E2E）
- 每类失败都在执行记录中写明引入提交与根因
- 没有删除、跳过或 xfail 任何测试；修改测试的地方都有证据说明
- PostgreSQL 上迁移后的 schema 与修复前一致（alembic check 通过）

门禁：BE, TYPE, LINT, MIG, PG, FE, E2E。

测试或验证入口：bash docs/plans/2026-09-28-jira-replacement/verify-all.sh。

回退：每类修复独立提交，可以单独回退。

建议提交信息：`fix: restore green baseline before jira replacement work`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-A01

**统一模型配置加载：本地开发读取 .env 与 CPA_* 别名**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/core/config.py；backend/app/core/model_env.py（新）；backend/evals/config.py；backend/tests/conftest.py；backend/README.md；.env.example；docs/deployment.md。

设计：新增一个纯函数模块解析模型环境：来源优先级为 进程环境 > backend/.env > 仓库根 .env；同一来源内 RDTOOLS_AI__PROVIDERS__OPENAI__* 优先于 CPA_BASE_URL/CPA_API_KEY/CPA_MODELS。文件路径相对 config.py 定位，不依赖当前工作目录。Settings 与 evals/config.py 共用此模块，删除重复规则。CPA_MODELS 含多个模型时启动报错并提示用 RDTOOLS_AI__PROVIDERS__OPENAI__MODEL 指定，错误信息不含密钥。pytest 运行时禁止读取开发者 .env（conftest 设置开关，例如 RDTOOLS_DOTENV_DISABLED=1），避免测试结果依赖本机密钥或产生真实调用。

验收标准：

- 在 backend/ 下 `uv run python -c 'from app.core.config import Settings; s=Settings(); p=s.ai.providers.openai; print(bool(p.api_key), p.model)'` 输出 True 与 .env 中的 CPA_MODELS
- 进程环境变量覆盖 .env；原生变量覆盖 CPA 别名；均有单元测试
- 多模型 CPA_MODELS 给出可操作错误，任何异常、repr、日志中不出现 key
- pytest 全量运行不读取开发者 .env（有测试证明：临时放置含假 key 的 .env 后测试进程内 Settings 仍为空 key）
- compose.yaml 行为不变；evals 加载结果与改动前一致

门禁：BE, TYPE, LINT, DOC。

测试或验证入口：tests/test_model_env.py（新）覆盖优先级矩阵、多模型报错、路径定位、pytest 隔离；tests/test_live_evals.py 仍通过。

回退：回退该提交即恢复只读进程环境的旧行为；无数据变更。

建议提交信息：`fix(config): load model settings from dotenv with CPA aliases`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-A02

**AI 可用性状态接口与显性失败**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-A01。

范围：backend/app/ai/router.py；backend/app/ai/service.py；backend/app/ai/providers/*；frontend/src/hooks/useAIStatus.ts（新）；frontend/src/components/*AI*；frontend/src/layouts/*。

设计：新增 GET /api/v1/ai/status：返回 configured、provider、model、api_host、embedding{available,mode,model}、stub_responses，绝不返回 key。未配置时所有 /ai/* 返回 503 与稳定错误码 ai_not_configured；上游返回无 choices 或空内容时返回 502 ai_empty_response，而不是空草稿。前端全局读取状态：AI 按钮在不可用时禁用并提示原因；管理员可见顶部提示条。

验收标准：

- 未配置 key 时调用任一 AI 接口得到 503 ai_not_configured，不向上游发请求
- 上游空响应得到 502 ai_empty_response，不产生 AI Draft 记录
- 状态接口响应中无任何密钥字段（测试断言 JSON 不含 key 值）
- 前端在未配置时 AI 按钮禁用且有中文原因说明；配置后恢复

门禁：BE, TYPE, LINT, API, FE, DOC。

测试或验证入口：tests/test_ai_status.py（新）；前端 vitest 覆盖 useAIStatus 与禁用态。

回退：回退提交；接口为新增，删除即可。

建议提交信息：`feat(ai): expose provider status and fail visibly when unconfigured`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-A03

**Embedding 可配置、显式降级与熔断**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-A01。

范围：backend/app/core/config.py；backend/app/ai/providers/openai_provider.py；backend/app/search/embedding_service.py；backend/app/search/service.py；backend/app/search/schemas.py。

设计：新增配置 ai.embedding.model（默认空）与 ai.embedding.enabled。model 为空时不发起任何 embedding 网络请求，检索直接走关键词。配置了但调用失败时熔断 N 分钟（默认 10，可配），期间不再请求，只记一次告警日志。搜索与查重响应带 retrieval_mode: keyword|hybrid；/ai/status 报告 embedding 状态。移除硬编码的 text-embedding-3-small。

验收标准：

- 当前网关配置下（无 embedding 模型）搜索返回 retrieval_mode=keyword，且测试证明未发出 embedding 请求
- 配置一个会 404 的 embedding 模型时，连续 20 次搜索最多触发 1 次上游请求（熔断生效）
- 检索基线 `uv run --frozen python -m evals.retrieval.runner` 指标不低于 docs/verification/retrieval-baseline-2026-09-28.md

门禁：BE, TYPE, LINT, API。

测试或验证入口：tests/test_search_service.py 扩充熔断与模式字段；evals.retrieval.runner。

回退：回退提交恢复旧 embedding 调用路径。

建议提交信息：`fix(search): make embeddings configurable with explicit keyword fallback`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-A04

**真实模型冒烟基线**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-A02, JR-A03。

范围：backend/evals/smoke/（新）；docs/verification/2026-xx-xx-ai-smoke.md（新）。

设计：新增冒烟脚本：以进程内 ASGI 方式启动应用、使用临时 SQLite 与真实 .env 模型配置，创建测试用户与项目，调用 /ai/chat、/ai/stream、需求解析草稿、事项摘要（若尚未实现则用现有 summary 相关接口）四条路径；断言输出非空且结构合法、用量账本记录的模型名等于配置的模型。无凭据时 skip 而非 fail。输出报告：每条路径的延迟、token、是否结构合法。

验收标准：

- 脚本在有 .env 的机器上全部通过，报告已提交（不含密钥与原始提示词中的敏感数据）
- CI 中无凭据时该脚本被跳过且不影响其他作业
- 用量账本中 model 字段为配置模型，而非默认 gpt-5.4

门禁：BE, LIVE, DOC。

测试或验证入口：uv run python -m evals.smoke.ai_smoke。

回退：纯新增脚本与文档，删除即可。

建议提交信息：`test(ai): add live smoke baseline for configured model`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-B01

**核心导航与模块开关**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/core/config.py；backend/app/workspace 或新 features 接口；frontend/src/layouts/*；frontend/src/App.jsx。

设计：新增 GET /api/v1/features 返回各模块是否显示，默认只显示核心模块：项目、看板/Backlog（M2 后出现）、事项、迭代、报表、版本/发布、测试用例/执行、Wiki、审批与 AI 草稿、通知、设置。默认隐藏：five-whys、value-map、pm-assessment、lean-kanban、processes、ai-sdlc、ai-agent、insights、custom-dashboard、gantt、traceability、defect-analysis、metrics/ai-efficiency、repos（M2 的 Git 面板替代前保留可配置）。管理员可通过配置 RDTOOLS_FEATURES__* 打开。隐藏模块的前端路由显示“模块未启用”，后端路由不删除。

验收标准：

- 默认导航只出现核心模块；打开开关后对应导航与路由恢复
- 直接访问隐藏模块 URL 显示“模块未启用”而不是空白或报错
- 不删除任何后端模块代码

门禁：BE, API, FE, E2E。

测试或验证入口：前端 vitest 覆盖导航过滤；Playwright：默认导航快照。

回退：回退提交恢复全部导航。

建议提交信息：`feat(nav): focus navigation on core modules behind feature flags`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-R00

**当前工作区基线与待验收实现核验**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：无。

范围：backend/tests/*；frontend/src/__tests__/*；frontend/e2e/*；docs/verification/*；tasks.json；execution-log.md。

设计：固定当前 SHA 与工作区差异，保留既有用户改动；按能力核验 24 项待验收记录与 JR-U10 的未提交实现，重跑与其输入和环境相关的门禁。区分源码、自动化测试、历史 LIVE 和真实验收；发现实际失败按对应任务修复，不把历史标签当当前完成率。对本轮工时/链接权限线索先添加负向复现，交给 PM01/PM03 修复。

验收标准：

- 现有改动范围和当前门禁可复现，未运行项及失败明确记录
- 保留原任务历史状态，只有真实验收可标 accepted

门禁：BE, FE, MIG, PG, E2E, DOC。

测试或验证入口：当前任务相关测试；bash docs/plans/2026-09-28-jira-replacement/verify-all.sh。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 当前工作区基线与待验收实现核验`。

计划说明：2026-09-30 新增计划，尚未实施。

## M1 统一事项模型

### JR-M01

**事项编号 PROJECTKEY-N 与编号解析**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/models/work_item.py；backend/app/models/project.py；backend/alembic/versions/*；backend/app/work_items/*；backend/app/search/*；backend/tests/postgres/*；CONTEXT.md。

设计：work_items 增加 number（项目内唯一，unique(project_id, number)）；projects 增加 next_work_item_number。创建事项时在同一事务内用 `UPDATE projects SET next_work_item_number = next_work_item_number + 1 WHERE id=:id RETURNING` 分配编号，回滚不留空号。存量按 created_at, id 回填。新增 work_item_key_aliases(key 唯一, work_item_id)：事项跨项目移动时旧编号写入别名并在目标项目分配新号。项目已有事项后禁止修改项目 key（本阶段）。无项目事项 key 为空，保持现有可见性语义。所有 WorkItem 响应返回 key；新增 GET /work-items/by-key/{key}，解析别名并返回 canonical_key。搜索支持按精确 key 命中。

验收标准：

- PostgreSQL 并发测试：50 个并发创建得到 1..50，无重复无空号
- 迁移在含存量数据的库上回填正确，alembic check 无漂移
- 移动事项后旧 key 仍可通过 by-key 解析到同一事项
- 项目有事项时修改 key 返回 409 与明确原因
- CONTEXT.md 新增术语 Work Item Key

门禁：BE, TYPE, LINT, MIG, PG, API, DOC。

测试或验证入口：tests/test_work_item_keys.py（新）；tests/postgres/test_work_item_key_concurrency.py（新）。

回退：downgrade 删除新列与别名表；数据迁移前需备份，编号可由 created_at 重算。

建议提交信息：`feat(work-items): allocate project-scoped keys atomically`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M02

**事项类型层级 epic / story / subtask**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/models/work_item.py；backend/app/work_items/*；frontend 类型图标与选择器；CONTEXT.md。

设计：WorkItemType 增加 epic、story、subtask。写入时校验层级：epic 无父级；subtask 必须有父级且父级不是 subtask 或 epic；其余类型父级为空或为 epic；父子必须同项目；禁止环。修改类型或父级时同样校验。存量不合规数据只在迁移报告中列出，不阻断读取。

验收标准：

- 层级规则每条都有正反测试
- 存量不合规数据生成报告而非迁移失败
- 前端创建与编辑可选择新类型并有图标

门禁：BE, TYPE, LINT, MIG, API, FE, DOC。

测试或验证入口：tests/test_work_item_hierarchy.py（新）。

回退：downgrade 前需把新类型事项改回 task；迁移脚本提供该步骤。

建议提交信息：`feat(work-items): add epic/story/subtask hierarchy rules`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M03

**故事点、解决结果与标签**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/models/work_item.py；backend/app/models/label.py（新）；backend/alembic/versions/*；backend/app/work_items/*；frontend 事项表单。

设计：work_items 增加 story_points（Float，≥0，可空）与 resolution（done/wont_do/duplicate/cannot_reproduce/obsolete，可空）。进入 done 类状态且未指定时自动设为 done；离开 done 类状态时清空。新增 labels(project_id, name，项目内大小写不敏感唯一) 与 work_item_labels。现有 tags 文本按其真实存储格式（先读代码确认分隔方式）迁移为标签；API 输出 labels: list[str]，tags 字段标记废弃但保留一个版本。依赖 W01 的状态分类：若 W01 未完成，先以内置 done/closed 判断，并在 W01 中切换。

验收标准：

- story_points 负数被拒绝
- 状态进入/离开完成类时 resolution 行为正确
- tags 存量迁移为标签且无丢失（测试覆盖逗号、空格、重复、大小写）
- 按标签筛选可用

门禁：BE, TYPE, LINT, MIG, API, FE。

测试或验证入口：tests/test_work_item_planning_fields.py（新）；tests/test_labels.py（新）。

回退：downgrade 删除新列和表；tags 列未删除，可恢复。

建议提交信息：`feat(work-items): add story points, resolution and labels`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M04

**排序字段 rank（分数索引）**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/work_items/ranking.py（新）；backend/app/models/work_item.py；backend/alembic/versions/*；backend/tests/postgres/*。

设计：work_items 增加 rank 字符串列，仅使用 ASCII 字符，PostgreSQL 上使用 COLLATE "C" 保证排序确定，索引 (project_id, rank)。实现分数索引：在两个相邻 rank 之间生成新 rank，不需要改其他行。新增 POST /work-items/{id}/rank，参数 before_id 或 after_id，携带 revision 做乐观并发。rank 长度超过阈值（如 64）时由后台任务对项目重排。存量按 created_at 回填。新建事项默认排在 backlog 末尾。

验收标准：

- ranking 纯函数属性测试：任意插入序列后顺序与预期一致、长度受控
- PostgreSQL 并发重排测试无丢失、无相同 rank
- SQLite 与 PostgreSQL 排序结果一致

门禁：BE, TYPE, LINT, MIG, PG, API。

测试或验证入口：tests/test_ranking.py（新，含属性测试）；tests/postgres/test_rank_concurrency.py（新）。

回退：downgrade 删除 rank 列，无其他依赖。

建议提交信息：`feat(work-items): order backlog with fractional rank`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-W01

**状态分类与看板列配置**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-P00。

范围：backend/app/work_items/status*.py；backend/app/core/workflows.py；backend/app/models/lean_kanban.py 或新 board 模型；backend/app/work_items/*；CONTEXT.md。

设计：为内置状态定义分类：needs_triage、needs_review、ready_for_planning → todo；in_progress、needs_validation → in_progress；done、closed → done（实施前先读代码确认 needs_review 的实际语义，若不同在执行记录说明）。把现有按状态名判断生命周期的代码改为按分类判断（约 30 个文件引用，逐个核对，不改变现有行为）。看板配置：优先复用 lean_kanban 的 kanban_boards/kanban_columns，每列映射一个或多个状态，可设 WIP 上限；每个项目自动生成默认看板（待处理 / 进行中 / 待验证 / 完成）。新增 GET /work-items/{id}/transitions 返回当前用户可达的目标状态（复用工作流规则）。

验收标准：

- 状态分类函数有完整测试；受治理流程（批量流转、验收判定等）现有测试全部通过
- 每个项目有默认看板且列覆盖全部状态
- transitions 接口在有/无工作流规则、不同角色下结果正确
- CONTEXT.md 新增 Status Category、Board 术语

门禁：BE, TYPE, LINT, MIG, API, DOC。

测试或验证入口：tests/test_status_category.py（新）；tests/test_board_config.py（新）；README 中覆盖率门槛命令。

回退：分类函数为纯新增；看板表 downgrade 可删除；按分类判断的改动随提交回退。

建议提交信息：`feat(workflow): read lifecycle through status categories and board columns`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M08

**Requirement 并入 WorkItem（数据迁移、消费方切换、下线 /requirements）**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M01, JR-M02, JR-M03, JR-M04。

范围：backend/app/models/requirement.py；backend/app/models/work_item.py；backend/app/models/legacy_id_map.py（新）；backend/alembic/versions/*；backend/app/requirements/*；backend/app/pm_assessment/service.py；backend/app/ai_sdlc/service.py；backend/app/core/entity_scope.py；backend/app/projects/service.py；backend/app/traceability/router.py；backend/app/models/test_case_draft.py；backend/app/models/project.py；backend/app/models/test_case.py；backend/app/testing/*；backend/app/search/service.py；backend/app/ai/entity_text.py；backend/app/ai/context.py；backend/app/automations/service.py；backend/app/value_maps/*；backend/app/analytics/router.py；frontend/src/pages/Requirements/*；docs/plans/2026-09-28-jira-replacement/design/M08-requirement-merge.md（新，记录实际改法）。

设计：以下决策已由规划人确定，直接实施。(1) 新增通用映射表 legacy_id_map(entity_type, legacy_id, work_item_id，唯一 (entity_type, legacy_id))，本任务与 JR-M05 共用。(2) 类型：business、stakeholder → epic；functional、non_functional、solution_functional、solution_non_functional、transition、constraint → story。原始类型写入 WorkItem 新列 requirement_kind（String(50)，可空，建索引），functional/non_functional 旧别名按现有 legacy alias 规则归一后写入。(3) 状态：draft→needs_triage；under_review→needs_review；approved→ready_for_planning；in_progress→in_progress；implemented→needs_validation；verified→done（resolution=done）；rejected→closed（resolution=wont_do）。(4) 字段：title、description、priority、acceptance_criteria 直接映射；assignee→owner；reporter→reporter；business_value、value_outcome（保留索引）、value_metric、stakeholder 作为 WorkItem 新列；notes 追加到描述末尾的“## 备注”小节；sort_order 决定迁移事项的初始 rank（项目内按 sort_order、created_at 排在现有事项之后）。(5) 层级：父级映射为 epic 时保留父子关系；否则（例如 story 挂在 story 下）把父级改为最近的 epic 祖先（没有则为空），并对原父级补一条 relates_to 关联；每一处调整写入迁移报告。(6) 已有 work_item_id 的需求：不新建事项，并入已关联事项，只填充事项的空字段、不覆盖非空字段；描述不同时把需求描述追加到“## 原需求描述”小节；requirement_kind 与价值字段照常写入。(7) 关联：test_cases 与 test_case_drafts 已有 work_item_id 列，按映射回填后删除 requirement_id；sprint_items.requirement_id 按映射回填 work_item_id 后删除该列；issues.requirement_id 留给 JR-M05 通过 legacy_id_map 转成 relates_to。(8) 消费方：范围中列出的后端文件全部改为读 WorkItem（需求 = requirement_kind 非空，或按原语义判断），行为与迁移前一致。/requirements 接口返回 410 与迁移说明；前端 Requirements 页面改为跳转到事项搜索 `requirementKind IS NOT EMPTY`（RQL 字段由 JR-U05 提供；U05 完成前先跳转到带 type 过滤的事项列表）。(9) 分三个提交：结构 + 数据迁移；后端消费方切换；前端与接口下线。确认全部行在 legacy_id_map 中都有记录后，在最后一个迁移中删除 requirements 表（迁移中先断言，不满足则失败）。实际逐文件改法写入设计记录文档。

验收标准：

- 迁移测试：构造覆盖全部类型、状态、层级、已关联/未关联、测试用例与迭代引用的数据，迁移后逐字段断言
- 重复执行迁移不产生重复事项（幂等）
- 测试用例追溯关系迁移前后数量与对应关系一致
- grep 证明 backend/app 中除迁移脚本外没有 Requirement 模型引用
- value_maps、traceability、pm_assessment 在固定数据集上结果与迁移前一致

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, DOC。

测试或验证入口：tests/test_requirement_to_work_item_migration.py（新）；受影响模块现有测试；tests/test_requirement_consumers_parity.py（新）。

回退：删除表前的提交可以回退；删除表的迁移不可逆，执行前必须备份（写入执行记录）。

建议提交信息：`refactor(requirements): merge requirements into work items`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M05

**Issue 数据并入 WorkItem（结构、数据迁移、别名）**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M08。

范围：backend/app/models/work_item.py；backend/app/models/issue.py；backend/alembic/versions/*；docs/plans/2026-09-28-jira-replacement/design/M05-issue-mapping.md（新，记录映射表）。

设计：work_items 增加缺陷字段 severity、environment、reproduction_steps。数据迁移逐行把 issues 复制为 work_items，并写入 legacy_id_map(entity_type='issue')。类型：epic→epic、story→story、task→task、bug→bug、incident→bug 并加标签 incident、improvement→change。状态：open→needs_triage、triaged→ready_for_planning、in_progress→in_progress、in_review→needs_validation、resolved→done（resolution=done）、closed→closed、reopened→needs_triage。story_points、labels、due_date 直接映射，assignee→owner，reporter→reporter。issue_key 写入 work_item_key_aliases。关联：related_work_item_id → relates_to；requirement_id 通过 legacy_id_map 找到事项后建 relates_to；release_id → release_items；sprint_id → 迭代成员（此时 SprintItem 仍有 title 等列，照常填写，JR-M09 会移除）；test_case_id → 现有测试缺陷回链。ai_triage 保存为一条系统评论，并标注“迁移自原 AI 分诊”。issues 表本任务不删除。

验收标准：

- 映射文档与迁移代码逐项一致
- 迁移测试：构造覆盖全部类型、状态、关联的 issues 数据，迁移后逐字段断言
- 重复执行迁移不产生重复事项（幂等）
- 原 issue_key 可以通过 by-key 解析

门禁：BE, TYPE, LINT, MIG, PG, DOC。

测试或验证入口：tests/test_issue_to_work_item_migration.py（新）。

回退：downgrade 按 legacy_id_map 删除迁移产生的 work_items 与新列；issues 表保持完整。

建议提交信息：`feat(work-items): migrate issues into work items with key aliases`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M06

**切换 Issue 消费方并下线 /issues**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M05。

范围：backend/app/issues/*；backend/app/metrics/dora.py；backend/app/metrics/quality_trends.py；backend/app/pm_assessment/service.py；backend/app/core/entity_scope.py；backend/app/defect_analysis/service.py；backend/app/traceability/router.py；backend/app/ci_integration/service.py；backend/app/search/service.py；backend/app/delivery/verification.py；backend/app/automations/service.py；backend/app/analytics/router.py；frontend/src/pages/Issues.tsx。

设计：上述消费方全部改为读 WorkItem（缺陷 = type bug）。/issues 接口返回 410 与迁移说明。前端 Issues 页面跳转到事项列表并筛选 type = bug。确认全部 issues 行在 legacy_id_map 中都有记录后删除 issues 表（迁移中先断言，不满足则失败）。重新生成 OpenAPI 类型。

验收标准：

- grep 证明 backend/app 中除迁移脚本外没有 Issue 模型引用
- 各消费方原有测试改写后通过；DORA、缺陷趋势等指标在固定数据集上与迁移前一致
- 访问 /issues 前端路由会跳转到缺陷筛选

门禁：BE, TYPE, LINT, MIG, API, FE, E2E, DOC。

测试或验证入口：受影响模块现有测试；tests/test_issue_consumers_parity.py（新，迁移前后指标一致）。

回退：消费方改动可以回退；删除表的迁移不可逆，执行前必须备份（写入执行记录）。

建议提交信息：`refactor(issues): read defects from work items and retire issues API`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-M09

**SprintItem 收窄为迭代成员关系**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M03, JR-M04, JR-W01, JR-M06, JR-M08。

范围：backend/app/models/sprint.py；backend/app/sprints/*；backend/app/sprint_reports/*；backend/alembic/versions/*；frontend/src/pages/Sprints.tsx；CONTEXT.md。

设计：所有 sprint_items 必须关联 work_item_id：仍未关联的条目先迁移为 type=task 的事项（保留标题、描述、故事点、执行者；状态映射 todo→ready_for_planning、in_progress→in_progress、review/testing 类→needs_validation、done→done，以代码中 SprintItemStatus 的实际枚举为准并写入执行记录）。随后删除 sprint_items 的 title、description、story_points、status、item_type 列，这些信息改从事项读取。assignee（执行者）与 reviewer 语义不变。约束：unique(sprint_id, work_item_id)；一个事项同时只能属于一个 planning 或 active 迭代（迁移时若已有冲突，保留最新迭代，其余写入报告）。WorkItem 响应增加 sprint 字段。迭代看板接口改用事项状态。更新 CONTEXT.md 中 Sprint Item 的定义（不再有独立状态）。

验收标准：

- 迁移测试覆盖已关联与未关联两类条目以及冲突情况
- 一个事项加入第二个未完成迭代时返回 409
- 迭代报表在固定数据集上与迁移前一致（若因口径修正而不同，逐项说明）

门禁：BE, TYPE, LINT, MIG, PG, API, FE, DOC。

测试或验证入口：tests/test_sprint_membership.py（新）；tests/test_sprint_reports*.py。

回退：downgrade 恢复这些列并从事项回填；由未关联条目转成的事项保留。

建议提交信息：`refactor(sprints): make sprint items pure membership of work items`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-W02

**项目自定义状态**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-W01, JR-R00。

范围：backend/app/models/workflow.py；backend/alembic/versions/*；backend/app/work_items/*；backend/app/workflows/*；frontend 项目设置：状态与工作流；docs/architecture.md；CONTEXT.md。

设计：以下决策已由规划人确定，直接实施。(1) 新表 workflow_statuses(id, project_id, key, name, category[todo|in_progress|done], position, is_system, is_active)，唯一 (project_id, key)；key 为小写 slug。(2) 内置 7 个状态作为 is_system=true 的状态，为每个项目自动生成（新建项目时也生成）：不能删除、不能停用、不能修改 key 与分类，只能修改显示名和排序。(3) 自定义状态可以创建、改名、排序、停用；有事项正在使用时停用返回 409 并给出数量（用户需先批量流转）。不做物理删除。(4) WorkItem.status 仍保存 key；写入时校验必须是该项目的有效状态；无项目事项只允许系统状态。(5) 工作流转换规则继续按 key 引用，默认开放的语义不变。(6) 受治理流程只依赖分类；进入任意 done 类状态时触发与内置 done 相同的逻辑（包括 resolution）；只有明确需要区分 done 与 closed 的地方才按系统 key 判断，并在代码注释中说明原因。(7) 看板列可以映射自定义状态；新建状态不会自动映射，看板设置显示“未映射状态”提示，看板页面把未映射状态的事项放进提示区域而不是隐藏。(8) RQL 的 status 字段按 key 或显示名匹配，statusCategory 按分类匹配。(9) JIRA 导入按 JIRA statusCategory 创建或复用状态（JR-J01 使用）。 2026-09-30 修订：自定义工作流是首轮重点，不可延期为可选扩展。设置页展示真实项目状态与转换规则；规则创建/修改失败必须显式失败。内置状态保护、默认开放语义沿用现状；新增状态、规则与看板映射提供预览，规则的权限条件在批量、拖拽、API 和自动化入口一致执行。验证搜索、迭代结转、快照、工时/缺陷报表在自定义 done 类状态下的口径。

验收标准：

- 系统状态的保护规则各有测试
- 停用正在使用的状态返回 409 与数量
- 受治理流程在自定义 done 类状态下行为正确（测试覆盖批量流转与验收判定）
- 看板未映射状态的事项可见
- Playwright：创建自定义状态、映射到看板列、拖入该列
- 自定义状态贯穿 RQL、迭代完成和报表口径；规则在所有写入口一致
- 创建/更新工作流失败时不生成模拟规则或显示成功

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, DOC。

测试或验证入口：tests/test_custom_statuses.py（新）；frontend/e2e/custom-status.spec.ts（新）。

回退：downgrade 前先把使用自定义状态的事项按分类映射回系统状态（todo→needs_triage、in_progress→in_progress、done→done），迁移中提供这一步。

建议提交信息：`feat(workflow): support project custom statuses by category`。

## M2 基本项目管理与敏捷核心交互

### JR-U01

**事项详情页与永久链接**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M01, JR-M02, JR-M03, JR-W01。

范围：frontend/src/features/work-item-detail/（新）；frontend/src/App.jsx；backend/app/work_items/*；backend/app/activity/*。

设计：新增路由 /browse/:key（全页），列表与看板中通过 ?selected=KEY 打开侧栏，两者共用组件。别名 key 自动跳转到规范 key。内容：头部（key、类型、标题就地编辑、复制链接）；右侧字段栏（状态流转下拉仅列出 transitions 接口返回的目标、负责人、报告人、优先级、故事点、标签、组件、修复版本、迭代、父级、开始/截止日期、解决结果）；描述；子任务（可就地新建）；关联（blocks/duplicates/relates_to 增删）；附件；评论；历史（activity）；“开发”与“AI”面板占位。每次字段修改带 revision，409 时提示冲突并提供刷新合并。无权限显示 403 页，不存在显示 404 页。

验收标准：

- 全部字段可查看与修改，修改后刷新仍保持
- 并发修改出现 409 时界面给出冲突提示且不丢失用户输入
- 别名 key 跳转、403、404 页面正确
- Playwright 覆盖：打开链接、改状态、改负责人、加子任务、加关联

门禁：BE, TYPE, LINT, API, FE, E2E, UX。

测试或验证入口：frontend vitest 组件测试；frontend/e2e/work-item-detail.spec.ts（新）。

回退：回退提交；新增路由，不影响旧页面。

建议提交信息：`feat(ui): add work item detail page with permalinks`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U02

**Markdown 编辑渲染、粘贴图片与 @提及**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-U01。

范围：frontend/src/components/MarkdownEditor.tsx（新）；frontend/src/components/MarkdownView.tsx（新）；backend/app/comments/*；backend/app/work_items/*；backend/app/notifications/*。

设计：编辑器：文本框 + 工具栏 + 预览，支持标题、列表、任务列表、代码块、表格、链接。渲染使用一个轻量 Markdown 库并经 dompurify 净化。粘贴或拖入图片时调用现有附件上传并插入图片链接。@ 触发项目成员自动补全，存储格式为稳定的用户 id 引用（如 `@[显示名](user:uuid)`），渲染为用户名。后端在评论与描述保存时解析提及，新提及的用户产生 mentioned 通知（同一内容再次保存不重复通知）。

验收标准：

- XSS 用例（script、onerror、javascript: 链接）全部被净化，有测试
- 提及非项目成员被拒绝或不产生通知
- 编辑已有评论只对新增提及发通知
- 图片粘贴上传后在详情页可见

门禁：BE, TYPE, LINT, API, FE, E2E。

测试或验证入口：tests/test_mentions.py（新）；frontend 渲染净化测试。

回退：回退提交；旧纯文本内容按 Markdown 渲染兼容。

建议提交信息：`feat(ui): markdown editing with mentions and pasted images`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U03

**看板：拖拽流转、排序、泳道与快速过滤**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M04, JR-W01, JR-U01, JR-M09。

范围：frontend/src/features/board/（新）；frontend/package.json（@dnd-kit）；backend/app/work_items/*；backend/app/sprints/*。

设计：路由 /projects/:key/board。数据范围：有 active 迭代时显示该迭代事项，否则显示全部未完成事项（看板模式）。列来自看板配置。跨列拖拽调用状态流转；列映射多个状态时选第一个可达状态，多个可达时弹出选择；拖动时不可达列显示为禁用；失败回弹并提示原因。列内拖拽调用 rank 接口。卡片显示 key、类型、标题、优先级、故事点、负责人、标签。泳道：无 / 负责人 / 史诗。快速过滤：只看我的、最近更新、按标签。WIP 超限时列头标红（不阻止）。点击卡片打开详情侧栏。支持键盘拖拽。500 张卡片时拖拽流畅。

验收标准：

- 非法流转在拖动时即不可放置，后端拒绝时卡片回弹并显示原因
- 拖拽后刷新页面顺序与状态保持
- Playwright 覆盖跨列拖拽、列内排序、泳道切换、快速过滤
- 500 张卡片场景下首屏渲染与拖拽无明显卡顿（记录测量方法与数值）

门禁：BE, TYPE, LINT, API, FE, E2E, UX。

测试或验证入口：frontend/e2e/board.spec.ts（新）；board 组件 vitest。

回退：回退提交；lean-kanban 旧页面在 B01 中已隐藏，可通过开关恢复。

建议提交信息：`feat(ui): drag-and-drop board with ranking and swimlanes`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U04

**Backlog 与迭代规划**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M04, JR-M09, JR-U01。

范围：frontend/src/features/backlog/（新）；backend/app/sprints/*；backend/app/sprint_reports/*。

设计：路由 /projects/:key/backlog。顶部为 active 与 planning 迭代分区，下方为 backlog，均按 rank 排序。支持拖拽排序、在迭代与 backlog 间拖动、多选拖动、底部就地新建。迭代分区显示故事点合计与容量对比（复用 sprints capacity）。创建迭代；开始迭代（名称、目标、起止日期；每个项目同时最多一个 active）；完成迭代弹窗显示完成/未完成数量，未完成事项移到 backlog 或下一个迭代，并生成迭代快照（复用 sprint_snapshot）。左侧史诗面板可按史诗筛选。

验收标准：

- 开始第二个 active 迭代被拒绝并提示
- 完成迭代后未完成事项按选择移动，快照数据正确
- Playwright 覆盖：新建迭代、拖入事项、开始、完成并结转

门禁：BE, TYPE, LINT, API, FE, E2E, UX。

测试或验证入口：frontend/e2e/backlog.spec.ts（新）；tests/test_sprint_lifecycle.py（新或扩充）。

回退：回退提交；数据结构不变。

建议提交信息：`feat(ui): ranked backlog with sprint planning lifecycle`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U05

**查询语言 RQL：解析、编译与权限**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-M01, JR-M03, JR-W01, JR-M09。

范围：backend/app/search/rql/（新：lexer、parser、compiler）；backend/app/search/router.py；docs/rql.md（新）。

设计：手写递归下降解析器，不引入重型依赖。字段：project、key、type、status、statusCategory、priority、assignee、reporter、labels、component、fixVersion、sprint、parent、epic、resolution、storyPoints、requirementKind、created、updated、due、text。运算符：= != ~ !~ IN、NOT IN、> >= < <=、IS EMPTY、IS NOT EMPTY；AND、OR、NOT 与括号；ORDER BY 多字段 ASC/DESC。函数：currentUser()、openSprints()、closedSprints()、now()、startOfDay(±Nd)、startOfWeek()。编译为 SQLAlchemy 表达式（禁止字符串拼接 SQL），在构造查询时强制附加用户可见项目范围（复用 entity_scope 与权限）。错误返回 {message, position}。新增 POST /search/work-items {rql, page, page_size} 与 GET /search/rql/suggest（字段名、字段值补全）。文档写明完整语法与示例。

验收标准：

- 语法表驱动测试 ≥80 条，含错误位置断言
- 注入尝试（引号、分号、注释、SQL 关键字）均按字面值处理，有测试
- 权限泄漏测试：无权项目的事项在任何查询下都不返回，含 OR 与 NOT 组合
- SQLite 与 PostgreSQL 结果一致（text ~ 使用大小写不敏感匹配）

门禁：BE, TYPE, LINT, PG, API, DOC。

测试或验证入口：tests/search/test_rql_parser.py（新）；tests/search/test_rql_compiler.py（新）；tests/postgres/test_rql_parity.py（新）。

回退：新增模块，回退即删除。

建议提交信息：`feat(search): add RQL query language with enforced visibility`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U06

**事项搜索页、保存过滤器与导出**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-U05, JR-U01。

范围：frontend/src/pages/WorkItems.tsx（改为事项导航器）；backend/app/filters/*；backend/app/import_export/*。

设计：事项页改为搜索导航器：基础模式（下拉条件生成 RQL）与高级模式（RQL 文本框，带补全与错误位置高亮）可互相切换。结果表可配置列、点击列头排序（同步改写 ORDER BY）、分页；点击行打开详情侧栏。URL 中编码 RQL 以便分享。保存过滤器改为存储 RQL（现有条件 JSON 迁移为 RQL，不能迁移的在迁移报告中列出），支持私有或项目共享、收藏。导出当前查询为 CSV（遵守权限，上限 10000 行）。

验收标准：

- 基础模式与高级模式互转不丢条件（覆盖常用条件）
- 现有保存过滤器迁移后查询结果与迁移前一致
- 分享 URL 在另一用户处按其权限返回结果
- Playwright 覆盖：构造查询、保存、打开共享过滤器、导出

门禁：BE, TYPE, LINT, MIG, API, FE, E2E, UX。

测试或验证入口：frontend/e2e/search.spec.ts（新）；tests/test_filters_rql_migration.py（新）。

回退：回退提交；过滤器迁移保留原条件列一个版本。

建议提交信息：`feat(ui): issue navigator with RQL, saved filters and export`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U07

**批量编辑**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-U06。

范围：backend/app/work_items/operations*.py；frontend 搜索页。

设计：在搜索结果中多选后批量：流转（复用现有原子批量流转）、指派、优先级、标签增删、移入迭代、修复版本、组件。每个批量操作要么全部成功要么全部不变，逐项检查 revision 与权限，失败时返回每项原因。单次上限 500。

验收标准：

- 任一事项失败时全部回滚，返回逐项原因
- 无权限事项导致整批拒绝，不部分成功
- Playwright 覆盖一次批量指派与一次批量流转

门禁：BE, TYPE, LINT, PG, API, FE, E2E。

测试或验证入口：tests/test_bulk_edit.py（新）。

回退：回退提交。

建议提交信息：`feat(work-items): atomic bulk edit from search results`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U08

**关注者与通知事件**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-U02。

范围：backend/app/watches/*；backend/app/notifications/*；backend/app/notification_preferences/*；frontend/src/pages/Notifications.tsx。

设计：自动关注：报告人、负责人、评论者、被提及者。详情页可手动关注/取消。事件：被指派、被提及、关注事项有新评论、关注事项状态变化、迭代开始/完成（对迭代成员）。操作者本人不收到自己触发的通知；同一事务内多次变更合并为一条。每类事件可按渠道（站内、邮件）在个人偏好中开关（复用 notification_preferences）。站内通知列表显示未读数，点击跳转 /browse/KEY。

验收标准：

- 每种事件有测试，含“不通知自己”和合并规则
- 偏好关闭后不产生对应渠道通知
- Playwright：用户 A 提及用户 B，B 看到未读通知并能跳转

门禁：BE, TYPE, LINT, MIG, API, FE, E2E。

测试或验证入口：tests/test_work_item_notifications.py（新）。

回退：回退提交；新增表 downgrade 可删除。

建议提交信息：`feat(notifications): watchers and work item notification events`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U09

**邮件通知**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：baseline。

依赖：JR-U08。

范围：backend/app/notifications/email/（新）；backend/app/core/config.py；backend/app/execution/*；docs/deployment.md。

设计：SMTP 配置（host、port、TLS、用户名、密码、发件人）通过 RDTOOLS_ 环境变量提供。通知写入持久化发件箱，由现有 worker/作业机制异步发送，失败重试并记录，不在请求事务内发送。中文 HTML + 纯文本模板，含跳转链接与偏好设置链接。未配置 SMTP 时不入队邮件，并在管理状态中显示“邮件未配置”。

验收标准：

- 使用本地测试 SMTP 服务（如 aiosmtpd）的集成测试：发送、重试、失败记录
- 请求处理路径中无同步 SMTP 调用（测试断言）
- 未配置时无邮件任务产生

门禁：BE, TYPE, LINT, MIG, DOC。

测试或验证入口：tests/test_email_outbox.py（新）。

回退：回退提交；发件箱表 downgrade 可删除。

建议提交信息：`feat(notifications): deliver email through a durable outbox`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U10

**看板、Backlog、详情实时刷新**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-U03, JR-U04, JR-U08, JR-R00。

范围：backend/app/events/*；backend/app/work_items/*；frontend/src/hooks/useProjectStream.ts（新）。

设计：事项创建、更新、流转、排序、评论时向项目事件流发布事件（复用 events 与 Redis 通知，数据库为准）。项目流订阅时校验用户对项目的可见性。前端在看板、Backlog、详情页订阅，收到事件后局部更新或重新拉取；断线用 Last-Event-ID 续传。自己触发的变更不造成界面跳动。

验收标准：

- 无权限用户订阅项目流被拒绝
- Playwright 两个浏览器上下文：A 拖动卡片，B 的看板在 3 秒内更新
- 断线重连后不丢事件（测试模拟）

门禁：BE, TYPE, LINT, API, FE, E2E。

测试或验证入口：frontend/e2e/realtime.spec.ts（新）；tests/test_project_stream.py（新或扩充）。

回退：回退提交；前端退回手动刷新。

建议提交信息：`feat(realtime): live updates for board, backlog and detail`。

计划说明：历史实施状态保留；本轮未完成业务验收。

### JR-U11

**项目导航、快速创建与快捷键**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-U01, JR-U03, JR-U04, JR-U06, JR-B01。

范围：frontend/src/layouts/*；frontend/src/components/CommandPalette.tsx；frontend/src/components/ShortcutsHelp.tsx；frontend/src/features/create-work-item/（新）。

设计：项目切换器与项目内侧栏：看板、Backlog、事项、报表、版本/发布、测试、Wiki、设置。全局“创建”按钮与快捷键 c 打开创建对话框（项目、类型、标题、描述、负责人、优先级、父级、迭代、标签），创建后提示并可打开。快捷键：/ 聚焦搜索，g b 看板，g l Backlog，g i 事项，? 快捷键帮助。命令面板可输入 key 直接跳转，显示最近浏览事项。 修订：核心项目入口同时包含传统计划/里程碑、工时、人员与依赖，页面标明负责人和执行者职责；甘特时间线不再是默认隐藏的外围功能。依赖 JR-PM04 的时间线能力在其交付时补接，不要求先完成 PM04 才能实现快捷创建。

验收标准：

- 所有快捷键在输入框聚焦时不触发
- 创建对话框可连续创建（勾选“继续创建”）
- Playwright 覆盖快捷创建与按 key 跳转

门禁：TYPE, LINT, FE, E2E, UX。

测试或验证入口：frontend/e2e/navigation.spec.ts（新）。

回退：回退提交。

建议提交信息：`feat(ui): project navigation, quick create and shortcuts`。

### JR-U12

**迭代报表对齐统一模型**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-M09, JR-W01。

范围：backend/app/sprint_reports/*；frontend/src/pages/SprintReports.tsx 或项目报表页。

设计：燃尽、燃起、速度、累积流图基于事项故事点与状态分类计算；迭代中途加入/移出事项计入范围变化。项目内报表页展示这些图并可选择迭代。用一份手工计算的固定数据集验证每张图的每个数据点。 修订：完成状态按项目状态分类计算，明确范围变化、缺失快照和无故事点的展示；与计划工时/实际工时报表分开口径，不能以小时代替故事点。

验收标准：

- 固定数据集上每个数据点与手工计算一致
- 范围变化在燃尽图中单独体现

门禁：BE, TYPE, LINT, API, FE。

测试或验证入口：tests/test_sprint_reports_fixture.py（新）。

回退：回退提交。

建议提交信息：`fix(reports): compute sprint charts from unified work items`。

### JR-U13

**Git 提交、分支、PR 按事项编号关联**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-M01, JR-U01。

范围：backend/app/git_integration/*；backend/app/delivery/*（仅复用已验证的 webhook 收件箱）；backend/app/models/work_item_dev_link.py（新）；frontend 详情页开发面板。

设计：从已验证的 webhook 投递中解析分支名、提交信息、PR 标题里的事项编号（仅匹配存在的项目 key），写入事项开发关联（类型 commit/branch/pr、url、标题、状态、sha）。重复投递幂等。详情页“开发”面板展示。不做自动流转。

验收标准：

- 同一投递重放不产生重复关联
- 不存在的 key 或无关文本不产生关联
- 详情页展示关联并可跳转

门禁：BE, TYPE, LINT, MIG, API, FE。

测试或验证入口：tests/test_dev_links.py（新）。

回退：回退提交；新表 downgrade 可删除。

建议提交信息：`feat(git): link commits, branches and PRs to work items by key`。

### JR-R01

**核心页面真实数据与显性失败**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-R00, JR-A02。

范围：frontend/src/pages/AIAssistant.tsx；frontend/src/pages/ProjectDetail.tsx；frontend/src/pages/Sprints.tsx；frontend/src/pages/Workflows.tsx；frontend/src/__tests__/*；frontend/e2e/*。

设计：消除上述核心入口运行时 mock 与失败后生成的模拟成功，测试样例只存在测试环境。项目/事项为空显示空态；AI 使用真实项目事项上下文，失败显示原因并保留输入，可重试；保存失败不伪造规则/迭代。沿用现有 API，不扩成全面页面重写。

验收标准：

- 断网、503、403、空结果不展示示例项目/需求/规则或预设 AI 成功回答
- AI 错误保留输入；保存失败不新增假记录；前后端状态一致

门禁：FE, E2E。

测试或验证入口：核心页失败与空态组件测试（新增）；frontend/e2e/core-errors.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 核心页面真实数据与显性失败`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-PM01

**工时权限与估算记录闭环**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-U01, JR-R00。

范围：backend/app/time_logs/*；backend/app/work_items/*；frontend/src/features/work-item-detail/*；frontend/src/api/client.ts；backend/tests/test_time_logs_api.py。

设计：复用 TimeLog 与原始/剩余估算字段。读列表和汇总强制事项可见范围，写入、修改和删除同时检查项目权限与本人/管理员规则；权限撤销后不能继续写。hours 必须有限且大于零，估算有限且非负，日期合法。详情提供登记/修改/删除与实际汇总；录入实际工时不默认扣减剩余估算，由用户显式调整并审计。补分页、日期/人员/项目查询，避免全量无约束读取。

验收标准：

- 跨项目、只读、非成员和权限撤销负向请求不泄漏且不能写
- 负数、零、NaN/Infinity 与非法日期拒绝；编辑/删除后汇总精确
- 详情工时与原始/剩余估算可操作，实际记录不隐式改状态

门禁：BE, TYPE, LINT, API, FE, E2E, PM, DOC。

测试或验证入口：tests/test_time_log_permissions.py（新增）；tests/test_time_logs_api.py；frontend/e2e/time-tracking.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 工时权限与估算记录闭环`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-PM02

**人员分配与日期区间容量规划**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-PM01, JR-M09, JR-U04。

范围：backend/app/projects/*；backend/app/teams/*；backend/app/sprints/capacity*；backend/app/work_items/*；backend/app/models/executor_capacity.py；backend/alembic/versions/*；frontend/src/features/backlog/*；frontend 项目人员视图。

设计：统一人员选择规则，包含有效项目成员和负责人。保持事项负责人/执行者/评审人分离，提供显式分配与撤销。复用 ExecutorCapacity，增加基础工作日/不可用日期配置与按日期区间负荷；以剩余估算小时和可用小时比较，故事点另显示。多项目分配可登记容量份额，只聚合用户有权限的事项；不可见工作不泄漏细节且不能伪称空闲，显示容量覆盖范围和未知。缺失日期/估算列为未排期工作。 首版计算约定：按事项去重，规划中/进行中迭代有明确执行者时用该执行者，否则用事项负责人；仅计算未完成的人类执行工作，评审容量单列。以查询 as_of 日后的排期工作日均摊剩余小时，再与查询区间相交；工作日默认周一至周五且可配置，不可用日期扣除，可用小时未配置为未知。逾期、无日期或无估算单列，不从负荷列表消失。跨项目容量份额为显式配置，不能每个项目都默认享有同一人的全部容量。

验收标准：

- 新项目负责人可选择，停用或非成员不能分配
- 明确小时计算、工作日/不可用日、跨项目份额、未知估算与超负荷提示
- 成员/只读/非成员角色及并发修改容量的回归通过
- 负荷公式和 as_of 日期可重算；同事项不重复计、逾期/未排期不隐藏、工作日与容量份额有边界样例

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, PM, DOC。

测试或验证入口：tests/test_personnel_planning.py（新增）；tests/test_capacity.py；frontend/e2e/personnel-planning.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 人员分配与日期区间容量规划`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-PM03

**事项依赖与阻塞治理**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-U01, JR-W02。

范围：backend/app/work_items/*；backend/app/gantt_chart/*；backend/app/models/work_item.py；frontend/src/features/work-item-detail/*；backend/tests/test_work_item_links_api.py。

设计：以 WorkItemLink 的有向 blocks 关系为事项阻塞事实，blocked_by 按反向表达归一，duplicates/relates_to 不参与环检测。首版同项目依赖；写入/删除需编辑权，读取同时过滤两端可见性。检查不存在目标、自依赖、重复、环与并发建环；使用项目锁或等效事务约束。项目可配置阻塞未完成时是否禁止开始/完成，默认显示风险维持现有自由流转；批量、拖拽、自动化都走同一规则。甘特依赖投影复用该方向，复杂 SS/FF/SF 日期约束后续扩展，不静默吞掉历史类型。

验收标准：

- 只读不能写，两端权限正确，跨项目关系明确拒绝；看不到目标时不泄漏标题/编号
- 正反方向重复、自依赖、三节点环和并发环被拒绝
- 依赖规则在 API、看板、批量流转保持一致；未启用阻断时显示风险

门禁：BE, TYPE, LINT, PG, API, FE, E2E, PM, DOC。

测试或验证入口：tests/test_dependency_governance.py（新增）；tests/test_work_item_links_api.py；frontend/e2e/dependencies.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 事项依赖与阻塞治理`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-PM04

**统一事项时间线与里程碑计划**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-PM02, JR-PM03, JR-U11。

范围：backend/app/gantt_chart/*；backend/app/projects/*；backend/app/work_items/*；backend/app/models/gantt_chart.py；backend/app/models/milestone.py；backend/alembic/versions/*；frontend/src/pages/GanttChartPage/*；frontend/src/lib/navigation.js；backend/app/core/config.py。

设计：传统计划读取 WorkItem 的标题、日期、负责人、层级和状态分类，里程碑复用项目 Milestone 并提供关联字段。时间线编辑走事项 revision/权限/审计，不创建第二套交付状态。首版提供开始/截止日期、里程碑与 FS 阻塞可视化，计划日期不自动决定事项完成。现有 GanttTask/GanttDependency 逐条映射到事项或里程碑，保留原 id 与引用、输出无法映射报告并提供兼容读取；无数据时仍写明迁移策略。日期使用结构化日期并校验开始不晚于结束；未知日期独立展示。默认核心导航提供时间线，不要求手动开启旧 gantt flag。 关联字段采用 WorkItem.milestone_id 可空外键，首版一个事项至多关联一个同项目里程碑；时间线日期复用 start_date/due_date。历史独立 Gantt 记录的事项/里程碑类型和状态映射先记录在 design 下，未满足事项层级的 summary/parent 关系列入报告并保持兼容可读，不为了导入旧甘特而改变事项层级规则。

验收标准：

- 同一事项在详情、看板和时间线中字段一致；并发修改旧版本 409
- 里程碑和依赖方向可见，越权编辑拒绝，未排期事项不隐藏
- 存量 Gantt 迁移测试与未映射报告可复现，空库和 PG 迁移通过

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, PM, DOC。

测试或验证入口：tests/test_project_timeline.py（新增）；tests/test_gantt_migration.py（新增）；frontend/e2e/project-timeline.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 统一事项时间线与里程碑计划`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-PM05

**工时人员依赖与缺陷管理报表**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：management。

依赖：JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-U12。

范围：backend/app/sprint_reports/*；backend/app/analytics/*；backend/app/reports/*；backend/app/defect_analysis/*；backend/app/scheduler/snapshot.py；frontend/src/pages/SprintReports.tsx；frontend 项目管理报表。

设计：项目报表聚合计划/剩余/实际工时、人员区间负荷、超期与阻塞事项、里程碑和缺陷类型/严重度/解决结果，均有日期和权限范围。用事项状态分类判完成；小时和故事点分图。时间历史用快照或事件，不把当前累计工时伪造为历史曲线；空数据/缺少快照显示原因。固定数据集逐字段与原始记录对账，编辑/删除工时和结转后结果正确。提供基础表格/CSV；不追加复杂 BI 或绩效评分。

验收标准：

- 工时、人员、缺陷和阻塞统计与种子原始数据一致，自定义 done 状态正确
- 跨项目用户只能见允许范围；导出和页面口径一致
- 无数据或快照不显示 mock 曲线/虚假零值；结转和工时修正正确

门禁：BE, TYPE, LINT, API, FE, E2E, PM, DOC。

测试或验证入口：tests/test_management_reports.py（新增）；frontend/e2e/management-reports.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 工时人员依赖与缺陷管理报表`。

计划说明：2026-09-30 新增计划，尚未实施。

## M3 AI 嵌入工作流

### JR-AI00

**AI 功能注册与项目级开关**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-A02。

范围：backend/app/ai/features.py（新）；backend/app/projects/*；frontend 项目设置。

设计：建立 AI 功能注册表（id、名称、对应接口、默认开关）。项目设置中可逐项开关，后端强制执行（关闭时 403 ai_feature_disabled），前端隐藏入口。每次 AI 调用把 feature id 写入用量账本，供 JR-AI10 统计。之后所有 AI 任务必须注册功能。

验收标准：

- 关闭功能后接口拒绝且前端入口消失
- 用量账本记录包含 feature id

门禁：BE, TYPE, LINT, MIG, API, FE。

测试或验证入口：tests/test_ai_features.py（新）。

回退：回退提交；默认全部开启，行为与之前一致。

建议提交信息：`feat(ai): register AI features with per-project switches`。

### JR-AI01

**一句话或粘贴文本生成事项草稿**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-AI00, JR-U01, JR-U11, JR-AI10。

范围：backend/app/work_items/intake*.py；backend/app/ai/*；frontend 创建对话框。

设计：创建对话框增加“AI 填写”：输入一句话或粘贴会议记录，返回一个或多个事项草稿（标题、类型、Markdown 描述、验收标准、优先级、标签、组件、建议父级史诗）与每项建议理由。用户逐项编辑、勾选后确认，按现有原子 Intake 创建并保留来源。复用现有 intake 解析，不新写一套。 修订：现有列表 Intake 已有持久审阅采纳，本任务只补快速创建与多事项预览，不能新建平行草稿协议；生成时记录来源与输入版本。

验收标准：

- 未经确认不创建任何事项
- 多条草稿确认时要么全部创建要么全部不创建
- 评测集 ≥20 条，报告字段级正确率（类型、优先级、拆分数量）

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_requirement_feature_evals.py；backend/tests/test_ai_requirement_drafts.py；frontend/e2e/requirement-ai.spec.ts。

回退：回退提交；功能可通过 JR-AI00 开关关闭。

建议提交信息：`feat(ai): draft work items from free text in quick create`。

### JR-AI02

**创建与详情中的疑似重复提示**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-A03, JR-AI01。

范围：frontend/src/components/DuplicateWarning.tsx；backend/app/ai/*；backend/app/search/*。

设计：输入标题（≥8 字符，防抖 400ms）时显示同项目最多 5 条疑似重复，标明检索模式；一键建立 duplicates 关联。详情页显示“可能重复”。当前为关键词模式，embedding 可用后自动使用混合模式。

验收标准：

- 评测集 ≥30 对，报告 top-5 召回率与误报数
- 一键关联后详情页可见关联

门禁：BE, TYPE, LINT, FE, E2E。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_management_feature_evals.py；backend/tests/test_ai_draft_adoption.py。

回退：回退提交。

建议提交信息：`feat(ai): surface likely duplicates while creating work items`。

### JR-AI03

**自然语言转查询**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI00, JR-U05, JR-U06。

范围：backend/app/ai/nl_query.py（新）；frontend 搜索页。

设计：搜索页“用自然语言提问”：把 RQL 语法、字段目录与项目上下文（成员名、迭代名、标签、组件）提供给模型，生成 RQL；用解析器校验，失败时带错误信息修复一次，仍失败则明确告知。生成的 RQL 始终显示且可编辑；查询只读，可直接执行。 修订：删除旧默认实体目录中的独立 requirement/issue 描述，按当前事项类型、项目状态和 RQL 可用字段生成；禁止直接执行模型 SQL 或任意筛选表达式。

验收标准：

- 评测集 ≥40 条，基于固定数据库比较结果集：可执行率 ≥95%，结果完全一致率 ≥80%（使用配置模型，报告实际数值）
- 非法 RQL 永不执行
- 上下文只包含用户可见项目的数据

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_management_feature_evals.py；backend/tests/test_ai_draft_adoption.py；backend/tests/test_nl_query_service.py；backend/tests/test_search_api.py；frontend/e2e/search.spec.ts。

回退：回退提交。

建议提交信息：`feat(ai): translate natural language questions into RQL`。

### JR-AI04

**事项摘要**

规模：S；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI00, JR-U01, JR-U02。

范围：backend/app/ai/*；frontend/src/components/SummaryButton.tsx；详情页 AI 面板。

设计：详情页 AI 面板生成摘要：描述、评论、历史、关联的要点，当前阻塞与下一步。显示“基于第 N 版、M 条评论”，内容变化后标记为过期。按（revision、最后评论 id）缓存。可一键作为评论草稿插入，确认后发布。

验收标准：

- 缓存命中不重复调用模型（测试断言）
- 事项变化后摘要标记过期
- 插入评论必须经确认

门禁：BE, TYPE, LINT, API, FE, E2E。

测试或验证入口：tests/test_ai_summary.py（新）。

回退：回退提交。

建议提交信息：`feat(ai): summarize work item discussions with freshness marks`。

### JR-AI05

**智能分诊建议**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI00, JR-U01。

范围：backend/app/ai/*；backend/app/work_items/*；frontend 详情页与分诊列表。

设计：对 todo 类事项给出分诊建议：类型、优先级、组件、标签、负责人（附理由：组件负责人、相似事项负责人、当前负载）、父级史诗。逐字段采纳并记录采纳情况（复用 ai_draft_adoption）。提供分诊列表视图：未分诊事项与建议并列，逐条处理。不自动应用。

验收标准：

- 未采纳时事项字段不变
- 采纳记录可在 JR-AI10 统计
- 评测集 ≥30 条，报告每字段采纳前准确率

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_management_feature_evals.py；backend/tests/test_ai_draft_adoption.py。

回退：回退提交。

建议提交信息：`feat(ai): suggest triage fields with per-field adoption`。

### JR-AI06

**拆分子项与验收标准草稿**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-AI00, JR-U01, JR-M02, JR-AI12, JR-AI10。

范围：backend/app/ai/*；frontend 详情页 AI 面板。

设计：史诗或故事上“拆分”：生成子项草稿（标题、类型、估算故事点、验收标准），编辑勾选后原子批量创建为子项（类型满足 JR-M02 层级规则）。“生成验收标准”：生成清单草稿，采纳后写入 acceptance_items。复用现有 split 与 acceptance-checklist 接口。 修订：拆分基于完善后的已确认输入，也允许未完善的有效事项；自动建议仅为草稿。依赖引用必须存在且属于允许项目，估算注明单位和依据；未知估算留空。保存父级输入版本，重复采纳幂等，父级变更时拒绝旧草稿。

验收标准：

- 批量创建原子性与层级规则有测试
- 未确认不写入任何记录
- 重复采纳不重复创建，父级 revision 变化时 409，非法依赖/类型不部分落库
- 至少 20 条真实模型样本覆盖模糊需求、缺陷、依赖和非法层级；生成事实与待确认问题分开

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_requirement_feature_evals.py；backend/tests/test_ai_requirement_drafts.py；frontend/e2e/requirement-ai.spec.ts。

回退：回退提交。

建议提交信息：`feat(ai): draft child items and acceptance criteria`。

### JR-AI07

**迭代规划助手**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI00, JR-U04, JR-PM02, JR-PM03。

范围：backend/app/ai/schedule_drafts.py；frontend Backlog 页。

设计：Backlog 页“AI 规划本迭代”：输入容量、近 3 个迭代速度、rank、阻塞关系、优先级，生成迭代范围建议（复用 AI Schedule Suggestion），附理由与风险。在 Backlog 中以差异视图预览（将移入/移出的事项），确认后通过成员关系接口原子应用。 修订：依据成员可用日期、剩余估算小时和阻塞关系校验候选排期，故事点另行展示，不能隐式换算小时；未知容量明确标记，违反依赖或超负荷的建议展示风险，不自动改负责人。

验收标准：

- 建议总故事点不超过容量（超出时明确警告）
- 被阻塞事项不排在其阻塞者之前（测试）
- 确认前无任何移动

门禁：BE, TYPE, LINT, API, FE, E2E。

测试或验证入口：tests/test_ai_sprint_plan.py（新）。

回退：回退提交。

建议提交信息：`feat(ai): propose sprint scope as a reviewable plan`。

### JR-AI08

**站会、周报与回顾草稿**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI00, JR-U12, JR-PM05。

范围：backend/app/ai/*；backend/app/sprint_reports/*；frontend 报表页。

设计：基于真实数据生成：站会摘要（每人昨日变化、阻塞项）、周报、迭代回顾草稿（完成、结转、范围变化、周期时间）。所有数字由代码计算后传入模型，模型只负责组织文字；输出中的数字与计算值做一致性校验，不一致则标注。编辑后可发布为 Wiki 页或评论（需确认）。 修订：报告引用真实事项编号、工时和快照；显示统计范围与时间，汇总数字与管理报表可对账，不能编造缺失进展。

验收标准：

- 数字一致性校验有测试（构造模型改写数字的 stub）
- 发布必须经确认

门禁：BE, TYPE, LINT, API, FE, E2E。

测试或验证入口：tests/test_ai_reports.py（新）。

回退：回退提交。

建议提交信息：`feat(ai): draft standups, weekly reports and retrospectives from data`。

### JR-AI09

**项目 AI 助手侧栏**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI03, JR-U05。

范围：backend/app/ai/assistant/（新）；frontend/src/features/ai-assistant/（新）。

设计：项目内侧栏对话。模型可调用只读工具：RQL 搜索、读取事项、迭代统计。回答中引用的事项以 key 链接呈现。可提出操作建议（创建、修改、流转）并渲染为草稿卡片，用户确认后才执行，执行时按用户权限校验。对话不持久化（本阶段）。

验收标准：

- 工具调用结果受用户权限约束（权限泄漏测试）
- 未确认的操作不执行
- 引用的 key 都真实存在（测试）

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE。

测试或验证入口：tests/test_ai_assistant_tools.py（新）。

回退：回退提交。

建议提交信息：`feat(ai): project assistant with read tools and draft actions`。

### JR-AI10

**AI 预算与采纳统计**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-AI00。

范围：backend/app/ai/usage.py；backend/app/ai/pricing.py；frontend 项目设置/AI 面板。

设计：项目级月度预算（token 或金额）：80% 警告，100% 拒绝并给出明确错误。按功能统计：调用次数、费用（无价格数据时显示“未知”，不显示 0）、延迟 P50/P95、采纳率（采纳数 / 生成数）。 修订：首轮核心 AI 发布前交付。预算判断和并发用量预留在调用前执行，失败、取消和重试结算/释放有测试；费用未知时使用 token 上限，不把未知金额当作零费用。

验收标准：

- 超预算时拒绝并有测试
- 无价格时显示未知
- 统计数字与账本原始记录可对账（测试）

门禁：BE, TYPE, LINT, MIG, API, FE。

测试或验证入口：tests/test_ai_budget.py（新）。

回退：回退提交。

建议提交信息：`feat(ai): per-project budgets and adoption metrics`。

### JR-AI11

**核心需求 AI 评测与后续模型回归**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-AI01, JR-AI12, JR-AI06, JR-R01, JR-AI10。

范围：backend/evals/*；docs/verification/2026-xx-xx-ai-feature-evals.md（新）。

设计：首轮运行创建、需求完善、拆分的 stub 与 live 评测；使用配置模型和脱敏固定样本，至少每项 20 条。指标包括结构合法率、来源事实忠实度、待澄清问题、验收标准可验证性、层级与依赖合法性、人工修改、延迟及用量/费用。程序权限、原子性和幂等硬断言必须全通过；模型语义质量由样本人工标注，逐例列出失败，不伪造统一质量阈值。报告作为团队试点输入；后续查重、搜索、分诊等功能交付时扩展同一 runner，不把它们设为首轮评测依赖。

验收标准：

- stub 模式进入 CI；核心功能均有至少 20 条样本与逐例结果
- live 报告包含模型、提示版本、样本、各指标、延迟和费用未知说明；不含密钥
- 严重编造、非法层级和程序硬边界失败必须修复；语义指标由验收人审阅后进入团队试点

门禁：BE, EVAL, LIVE, DOC。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_requirement_feature_evals.py；backend/tests/test_ai_requirement_drafts.py；frontend/e2e/requirement-ai.spec.ts。

回退：纯新增。

建议提交信息：`test(ai): consolidate feature evals for model regression`。

### JR-AI12

**需求完善草稿与字段差异采纳**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：ai_core。

依赖：JR-AI00, JR-AI10, JR-U01, JR-R01。

范围：backend/app/ai/services/requirement_service.py；backend/app/ai/drafts/*；backend/app/work_items/*；backend/app/models/ai_draft.py；frontend/src/features/work-item-detail/*；backend/evals/datasets/*。

设计：在事项详情复用 clarify/analyze 服务与 AI Draft 协议，生成目标/背景/范围/约束/风险/待澄清问题/验收标准的结构化候选；保存来源、事项 revision/hash、模型与提示版本。预览原字段与建议差异，支持编辑和字段选择，不覆盖未选字段。区分事实、假设和问题；采纳同事务、重试幂等、失效输入 409，拒绝不变更事项。新增 draft kind 如需迁移必须显式处理，不能绕过协议直接写。

验收标准：

- 未确认无正式写入；拒绝、部分字段选择、重复采纳和权限撤销有测试
- 采纳时事项改动返回 409，原输入/草稿保留；失败不返回示例
- 至少 20 条用户授权合成样本的真实模型调用逐例审阅信息忠实度、问题和验收标准，费用与模型可查

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, LIVE, DOC。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_requirement_feature_evals.py；backend/tests/test_ai_requirement_drafts.py；frontend/e2e/requirement-ai.spec.ts。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(ai): 需求完善草稿与字段差异采纳`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-AI13

**事项验收项关联测试用例草稿**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P1；阶段：expansion。

依赖：JR-AI12, JR-AI06。

范围：backend/app/test_cases/*；backend/app/ai/services/testing_service.py；frontend/src/features/test-drafts/*；frontend/src/features/work-item-detail/*。

设计：复用已存在测试草稿生成和采纳，从事项及验收项进入，记录来源版本和覆盖关系；用户编辑选择后正式建用例，测试失败可按现有机制关联缺陷。避免第二套草稿状态；明确未覆盖项。

验收标准：

- 复用草稿协议，不确认不建用例；采纳幂等且校验来源版本
- 验收项覆盖和正式用例/事项关联可查，越权请求拒绝

门禁：BE, TYPE, LINT, API, FE, E2E, LIVE, DOC。

测试或验证入口：事项测试草稿关联回归（新增）；frontend/e2e/ai-test-drafts.spec.ts（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(ai): 事项验收项关联测试用例草稿`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-AU01

**事件和定时 AI 草稿规则**

规模：L；执行者：开发 Agent；状态：accepted；优先级：P2；阶段：automation。

依赖：JR-AI00, JR-AI10, JR-AI12, JR-AI06, JR-AI08。

范围：backend/app/automations/*；backend/app/scheduler/*；backend/app/execution/*；backend/app/ai/*；frontend/src/pages/Automations.tsx。

设计：复用规则、scheduler 与执行队列，支持授权项目内的事项创建/更新事件和周报定时生成草稿。管理员预览触发条件、输入范围、审阅人、预算和频率后启用；首版不自动修改正式记录。按 rule+event+source revision 或 schedule window 幂等，草稿事件不递归触发；支持启停、取消与有界重试。定时读取按当前授权，配置失效显性失败。

验收标准：

- 未经启用不调用模型；未经采纳不改事项/排期
- 重复事件、定时重叠、草稿递归和重试不会重复生成有效草稿
- 规则停用或权限撤销后不继续新调用；超预算拒绝

门禁：BE, TYPE, LINT, MIG, PG, API, FE, E2E, DOC。

测试或验证入口：tests/test_ai_automation_rules.py（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(ai): 事件和定时 AI 草稿规则`。

计划说明：2026-09-30 新增计划，尚未实施。

### JR-AU02

**AI 自动化运行记录与故障治理**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P2；阶段：automation。

依赖：JR-AU01。

范围：backend/app/automations/*；backend/app/execution/*；backend/app/ai/usage.py；frontend/src/pages/Automations.tsx。

设计：每次运行持久记录触发来源、输入版本、规则版本、授权主体、状态、草稿、模型、用量与错误；运行记录只见允许项目。支持超时、重试上限、取消、规则暂停和采纳追溯。错误信息脱敏，原始提示不默认公开；展示失败而非假成功。重复运行和重试对账费用，未知金额明确显示未知。

验收标准：

- 运行、草稿、用量和采纳记录可对账；失败/取消不冒充完成
- 重试和进程重启不重复正式写入；权限和密钥脱敏回归
- 管理员能定位失败并暂停规则，成员只见授权范围

门禁：BE, TYPE, LINT, PG, API, FE, E2E, DOC。

测试或验证入口：tests/test_ai_automation_runs.py（新增）。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(ai): AI 自动化运行记录与故障治理`。

计划说明：2026-09-30 新增计划，尚未实施。

## M4 质量门槛与新迭代试运行

### JR-Q01

**权限矩阵回归**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：acceptance。

依赖：JR-W02, JR-U10, JR-U07, JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-PM05, JR-AI01, JR-AI12, JR-AI06, JR-AI10。

范围：backend/tests/test_permission_matrix.py（新）。

设计：首轮对非成员、只读、成员、管理员覆盖核心详情、编号、看板、rank、迭代、RQL、导出、批量、事件流、附件、提及、工时、人员容量、依赖两端、甘特计划、报表及创建/完善/拆分草稿。区分读权限和写权限，权限撤销后重试或采纳不能沿用旧授权；跨项目关联与聚合不泄漏目标信息。后续 Git 与 AI 助手等 P1/P2 功能各自交付时扩展矩阵，不阻塞首轮。

验收标准：

- 矩阵中每个接口 × 角色都有断言
- 发现的问题逐项修复并各自提交

门禁：BE, PG。

测试或验证入口：tests/test_permission_matrix.py。

回退：测试新增；修复按各自提交回退。

建议提交信息：`test(security): permission matrix for jira-core endpoints`。

### JR-Q02

**核心管理性能与规模基线**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：acceptance。

依赖：JR-U06, JR-U03, JR-U04, JR-PM05。

范围：backend/scripts/seed_perf.py；backend/scripts/benchmark_core.py；docs/verification/2026-10-01-core-performance.md。

设计：在 PostgreSQL 上运行可配置规模基准，首个工程档为 5 项目/5000 事项/20 迭代，明确这是测试档而非已知团队规模。测 RQL、500 卡片看板、Backlog、详情、rank、工时/负荷报表；原参考 P95 目标为搜索<500ms、看板/Backlog<800ms、详情<300ms、rank<150ms，管理聚合<800ms。记录机器、并发、暖/冷缓存、P50/P95和查询数；未达标优化复测。试点前补测预期一年数据量；5 万事项/200 用户作为压力档，不再无条件阻断首次试点。

验收标准：

- 报告包含机器配置、数据规模、每项 P50/P95
- 未达标项有优化提交与复测数据
- 基准和团队实际规模分别标注；试点前补测目标规模，不能用小规模结果宣称 5 万事项已达标

门禁：PG, DOC。

测试或验证入口：RDTOOLS_DATABASE__URL=postgresql+asyncpg://… uv run python scripts/benchmark_core.py --projects 5 --items 5000 --sprints 20 --iterations 20。

回退：脚本新增；索引变更单独提交可回退。

建议提交信息：`perf(core): benchmark and tune core views at 50k items`。

### JR-Q03

**传统计划、敏捷迭代与缺陷的端到端旅程**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：acceptance。

依赖：JR-U11, JR-U10, JR-W02, JR-U12, JR-PM01, JR-PM02, JR-PM03, JR-PM04, JR-PM05。

范围：frontend/e2e/project-management-journey.spec.ts；frontend/e2e/project-timeline.spec.ts；frontend/e2e/personnel-planning.spec.ts；frontend/e2e/time-tracking.spec.ts；frontend/e2e/dependencies.spec.ts；frontend/e2e/management-reports.spec.ts；frontend/e2e/workflow-statuses.spec.ts；frontend/e2e/search.spec.ts；frontend/e2e/navigation.spec.ts。

设计：Playwright 使用隔离项目/用户，覆盖三条旅程：传统项目创建成员与里程碑→安排事项日期/负责人→设置依赖→记录工时→查看人员负荷/进度；敏捷创建史诗与故事→Backlog 排序→迭代规划→自定义状态流转→评论提及→查询/批量→完成并结转→报表对账；缺陷登记严重度/环境/复现→关联需求→分配→修复→验证关闭→缺陷报表。另测空数据和 API 失败不展示样例。需求 AI 的完整旅程由 JR-Q04 覆盖；不要求 P1 事项摘要先完成。

验收标准：

- 在 CI 中稳定通过（连续 3 次）

门禁：FE, E2E。

测试或验证入口：frontend/e2e/project-management-journey.spec.ts；frontend/e2e/project-timeline.spec.ts；frontend/e2e/personnel-planning.spec.ts；frontend/e2e/time-tracking.spec.ts；frontend/e2e/dependencies.spec.ts；frontend/e2e/management-reports.spec.ts；frontend/e2e/workflow-statuses.spec.ts；frontend/e2e/search.spec.ts；frontend/e2e/navigation.spec.ts。

回退：测试新增。

建议提交信息：`test(e2e): cover a full jira-style working day`。

### JR-L01

**真实项目与迭代试运行验收**

规模：S；执行者：团队与验收人；状态：todo；优先级：P0；阶段：acceptance。

依赖：JR-Q01, JR-Q02, JR-Q03, JR-Q04。

范围：docs/verification/2026-xx-xx-dogfood-sprint.md（新）。

设计：团队在 RDTools 从新项目开始，覆盖一个传统计划样例和一个完整敏捷迭代，实际使用工时、人员容量、依赖、自定义工作流、缺陷、报表以及需求完善/拆分。记录必须回到 JIRA 的操作与原因、AI 采纳/修改/失败/费用和管理时间基线。团队执行并签署；开发 Agent 只能准备操作路径和修复问题，不代造团队使用记录。

验收标准：

- 核心管理和需求 AI 路径都完成真实使用并由负责人/验收人签署
- 必须回到 JIRA 的操作清单关闭；未关闭不得宣称试点达标
- 团队反馈与 AI 采纳/人工修改/费用记录可追溯

门禁：LIVE, DOC, UX。

测试或验证入口：真实使用。

回退：不适用。

建议提交信息：`docs(verification): record dogfood sprint on rdtools`。

### JR-Q04

**需求完善和拆分的端到端与质量验收**

规模：M；执行者：开发 Agent；状态：accepted；优先级：P0；阶段：acceptance。

依赖：JR-AI01, JR-AI12, JR-AI06, JR-AI10, JR-AI11。

范围：frontend/e2e/ai-requirement-flow.spec.ts；backend/evals/*；docs/verification/*。

设计：stub E2E：创建草稿→编辑采纳→需求完善差异→编辑/拒绝/采纳→拆分勾选→合法层级与依赖落库；覆盖权限拒绝、模型失败、旧 revision、预算耗尽、重复采纳。真实模型只在固定脱敏评测集运行，报告由验收人评阅；团队实际效果在 L01 测量。

验收标准：

- 完整成功与失败旅程通过，未确认不写入、重复不重复建项
- 真实模型报告有逐例审阅和失败清单，严重问题关闭
- 工程验证、模型评测和团队使用证据分别记录

门禁：BE, FE, E2E, LIVE, DOC。

测试或验证入口：backend/tests/test_ai_structured_response.py；backend/tests/test_requirement_feature_evals.py；backend/tests/test_ai_requirement_drafts.py；frontend/e2e/requirement-ai.spec.ts。

回退：回退该任务的行为变更；有数据库变更时按已验证迁移回退或前向修复，保留原始记录。

建议提交信息：`feat(project-management): 需求完善和拆分的端到端与质量验收`。

计划说明：2026-09-30 新增计划，尚未实施。

## M5 新项目采用与退出 JIRA 日常使用

### JR-J01

**JIRA Server/DC 连接、映射预检与试运行报告**

规模：M；执行者：开发 Agent；状态：out_of_scope；优先级：excluded；阶段：out_of_scope。

依赖：JR-W02。

范围：backend/app/jira_import/（新）；backend/app/cli.py；backend/tests/jira_import/fixtures/（新，录制的响应样本）；docs/jira-import.md（新）。

设计：目标为 JIRA Server / Data Center：REST API v2（/rest/api/2）与 Agile API（/rest/agile/1.0），认证使用个人访问令牌（Authorization: Bearer <PAT>）。配置 RDTOOLS_JIRA__BASE_URL、RDTOOLS_JIRA__PAT 只从环境变量读取，不入库、不写日志；HTTPS 必须校验证书（可配置 CA 文件）。提供命令行入口（例如 `uv run python -m app.cli jira-import preflight --projects KEY1,KEY2`）。预检读取项目、事项类型、状态及其 statusCategory、优先级、链接类型、自定义字段（按名称发现 Story Points、Sprint、Epic Link、Epic Name、Rank 的字段 id，并允许在映射文件中覆盖）、用户，生成可人工审阅的映射文件（YAML）：类型→类型（Epic→epic、Story→story、Task→task、Bug→bug、Sub-task→subtask，其余→task 并加标签）、状态→按 statusCategory 复用或新建自定义状态（JR-W02）、用户按邮箱匹配（未匹配的列出）、优先级→优先级。试运行只读，输出各项数量与无法映射的清单。所有测试基于录制的响应样本，不访问真实 JIRA。

验收标准：

- 无法映射的项全部列出，不静默丢弃
- 凭据不出现在任何日志、异常与报告中（测试断言）
- 基于样本的预检输出与预期映射文件一致
- docs/jira-import.md 写明准备 PAT、运行预检、审阅映射文件的步骤

门禁：BE, TYPE, LINT, DOC。

测试或验证入口：tests/jira_import/test_preflight.py（新）。

回退：新增模块，回退即删除。

建议提交信息：`feat(jira-import): preflight jira server mapping and dry-run report`。

计划说明：2026-09-30 用户明确不需要迁移 JIRA 数据。历史设计只供参考，不执行、不阻塞任何当前任务。

### JR-J02

**导入事项、层级、链接、迭代、版本、组件、标签**

规模：L；执行者：开发 Agent；状态：out_of_scope；优先级：excluded；阶段：out_of_scope。

依赖：JR-J01。

范围：backend/app/jira_import/*。

设计：使用 /rest/api/2/search 分页（JQL 按项目与 updated 排序）与 Agile API 读取迭代和 rank。按 JIRA 事项 id 幂等写入（外部引用表，也登记到 legacy_id_map）。保留 JIRA 编号：项目 key 相同，事项编号等于 JIRA 编号，导入后计数器设为最大值 + 1。导入层级（父级/史诗链接）、链接类型映射、迭代（状态与日期）、版本与修复版本、组件、标签、rank 顺序、故事点、解决结果、创建/更新时间、报告人与负责人。分批执行，失败后可从断点继续，输出报告。

验收标准：

- 重复导入结果不变（幂等）
- 中途失败后续跑结果与一次跑完一致
- 导入后按编号可直接访问原 JIRA 编号

门禁：BE, TYPE, LINT, MIG, PG。

测试或验证入口：tests/jira_import/test_import_issues.py（新）。

回退：按导入批次记录，可按批次删除导入数据。

建议提交信息：`feat(jira-import): import issues, hierarchy and planning data idempotently`。

计划说明：2026-09-30 用户明确不需要迁移 JIRA 数据。历史设计只供参考，不执行、不阻塞任何当前任务。

### JR-J03

**导入评论、附件与变更历史**

规模：M；执行者：开发 Agent；状态：out_of_scope；优先级：excluded；阶段：out_of_scope。

依赖：JR-J02。

范围：backend/app/jira_import/*。

设计：评论从 JIRA wiki 标记转换为 Markdown（标题、列表、表格、{code}、{noformat}、{quote}、链接、[~username] 提及、!image! 附件引用），提及映射到用户。附件流式下载，限制大小并校验摘要。变更历史写入活动记录（可选开关）。

验收标准：

- wiki 标记转换有表驱动样本测试（至少覆盖上述每种语法）
- 附件校验失败时记录且不中断整体导入

门禁：BE, TYPE, LINT。

测试或验证入口：tests/jira_import/test_comments_attachments.py（新）。

回退：按批次删除。

建议提交信息：`feat(jira-import): import comments, attachments and history`。

计划说明：2026-09-30 用户明确不需要迁移 JIRA 数据。历史设计只供参考，不执行、不阻塞任何当前任务。

### JR-J04

**增量同步与切换手册**

规模：M；执行者：开发 Agent；状态：out_of_scope；优先级：excluded；阶段：out_of_scope。

依赖：JR-J03。

范围：backend/app/jira_import/*；docs/jira-cutover-runbook.md（新）。

设计：按 updated 时间增量同步，直到切换。切换手册：冻结 JIRA 写入、最终增量、核对、切换通知、回退方案。自动核对：按项目/类型/状态的数量一致；随机抽取 50 个事项逐字段比对并出报告。

验收标准：

- 核对脚本输出差异报告，差异为 0 或逐条解释
- 手册经验收人审阅

门禁：BE, DOC。

测试或验证入口：tests/jira_import/test_incremental.py（新）。

回退：切换前 JIRA 保持可写即可回退。

建议提交信息：`feat(jira-import): incremental sync and cutover runbook`。

计划说明：2026-09-30 用户明确不需要迁移 JIRA 数据。历史设计只供参考，不执行、不阻塞任何当前任务。

### JR-L02

**新项目正式采用验收**

规模：S；执行者：团队与验收人；状态：todo；优先级：P0；阶段：acceptance。

依赖：JR-L01。

范围：docs/verification/2026-xx-xx-jira-cutover.md（新）。

设计：用户明确不迁移 JIRA 数据。试点问题关闭后，以新项目正式采用 RDTools、明确旧 JIRA 仅作既有记录查询的方式退出日常 JIRA 写入。团队记录观察窗口内的回退原因和处理结果；默认观察两周，可在试点时明确窗口。不运行导入、增量同步或历史数据核对。

验收标准：

- 团队确认新项目使用 RDTools，首轮管理和 AI 能力验收通过
- 约定观察窗口内无必须回到 JIRA 写入的操作；遗留问题有处理记录

门禁：LIVE, DOC, UX。

测试或验证入口：真实使用。

回退：遇到业务阻断时保留 RDTools 原始记录，按团队约定临时继续原流程；不涉及历史导入回滚。

建议提交信息：`docs(verification): record adoption for new projects`。
