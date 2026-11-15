# Go 后端重写：模块清单与切片排期草案

**本文是草案。** 经用户确认后才排期；未经确认的数字不构成承诺。依据 [ADR-0016](../../adr/0016-go-backend-rewrite-before-pilot.md) 的“先列模块清单再排切片”，以及[产品范围](../2026-09-28-jira-replacement/product-scope.md)。Go 现状见 [backend-go/README.md](../../../backend-go/README.md)。

## 取证方法与口径

- 路由：在 `backend` 下导入 `app.main`，遍历 `app.routes` 实测（2026-11-15 快照，共 525 条注册路由）。端点数按“HTTP 方法 × 路径”计数，只统计 `/api/v1` 下按端点所属模块归类的路由。
- 前端调用数：解析 `frontend/src/api/client.ts` 中每个 API 方法的 URL 首段，映射到模块，再统计 `frontend/src/{pages,features,components,layouts,hooks}` 中的调用点。
- 共用前缀无法逐方法区分：`projects` 与 `risks` 都挂在 `/projects`（4 条 risks 路由），`sprints` 与 `sprint_reports` 都挂在 `/sprints`。这两组的调用数为合计，不代表单模块用量。
- SSE：`frontend/src/hooks/useProjectStream.ts` 直接用 `EventSource` 连接，不计入“前端调用数”，因此 `events` 显示 0 但确有入口。
- 后台依赖：读取 `app/execution/worker.py`、`app/execution/scheduler.py`、`app/scheduler/*.py`、`app/notifications/email/worker.py`、`app/events/router.py` 的 `from app.<模块>` 导入。

## 表一：模块清单

结论取值：**移植**（进入 Go 切片）、**仅保留 Python**（冻结或无产品入口，Go 不提供路由）、**暂不移植**（当前范围外，后续可单独立项）、**待用户确认**（证据不足以判断，不猜）。

| 模块 | 路由前缀 | 端点 | 前端调用 | product-scope 能力 | 结论 | 理由 |
|---|---|---:|---:|---|---|---|
| `app.auth` | `auth` | 13 | 4 | 认证与账号 | 移植 | S1 已完成；P0-1 需补自助改密 |
| `app.admin_users` | `admin` | 6 | 0 | 成员开通（P0-1②） | 移植 | 管理员建号与强制改密在此模块 |
| `app.teams` | `teams` | 14 | 11 | 成员与角色 | 移植 | 候选用户（P0-1③）、成员增删 |
| `app.projects` | `projects` | 22 | 43（与 risks 合计） | 项目、成员、目标、里程碑、AI 设置 | 移植 | 核心；含项目级 AI 预算设置 |
| `app.work_items` | `work-items` | 41 | 42 | 唯一事项、读写、状态流转、层级 | 移植 | 核心；S2 读切片已完成 |
| `app.sprints` | `sprints` | 16 | 23（与 sprint_reports 合计） | 迭代规划、开始、完成、结转 | 移植 | 核心 |
| `app.sprint_reports` | `sprints` | 4 | 23（合计） | 燃尽、燃起、累计流量 | 移植 | 核心报表，依赖每日快照 |
| `app.lean_kanban` | `kanban` | 10 | 5 | 看板、列、WIP | 移植 | 核心 |
| `app.workflows` | `workflows` | 9 | 10 | 自定义状态与流转规则 | 移植 | 核心 |
| `app.search` | `search` | 8 | 3 | RQL、自然语言查询 | 移植 | 核心 |
| `app.filters` | `filters` | 5 | 3 | 保存过滤器 | 移植 | 协作与查询 |
| `app.comments` | `comments` | 4 | 2 | 评论与提及 | 移植 | 协作 |
| `app.activity` | `activities` | 1 | 2 | 事项活动记录 | 移植 | 详情页活动与审计可追溯的前置 |
| `app.watches` | `watches`、`votes` | 10 | 4 | 关注 | 移植 | 通知订阅来源 |
| `app.notifications` | `notifications` | 9 | 8 | 站内通知（P0-1⑤） | 移植 | 试点基础渠道 |
| `app.notification_preferences` | `notification-preferences` | 5 | 0 | 通知偏好 | 移植 | 端点已有，前端待补 |
| `app.time_logs` | `time-logs` | 5 | 5 | 工时登记与汇总 | 移植 | 核心 |
| `app.metrics` | `metrics` | 21 | 7 | 报表、容量、交付预测 | 移植 | 核心报表数据源 |
| `app.reports` | `reports` | 4 | 2 | 管理报表（含工时 CSV） | 移植 | 报表闭环 |
| `app.defect_analysis` | `defect-analysis` | 5 | 3 | 缺陷分布与趋势 | 移植 | 缺陷能力 |
| `app.insights` | `insights` | 1 | 1 | 交付统计卡 | 移植 | 单端点，代价低 |
| `app.versions` | `versions` | 10 | 11 | 版本 | 移植 | 产品范围保留 |
| `app.releases` | `releases` | 10 | 2 | 发布 | 移植 | 产品范围保留 |
| `app.test_runs` | `test-runs` | 11 | 4 | 测试执行 | 移植 | 产品范围保留 |
| `app.testing` | `test-cases` | 13 | 12 | 测试用例与 AI 草稿（P1） | 移植 | 产品范围保留 |
| `app.git` | `repos` | 8 | 8 | Git 编号关联 | 移植 | 产品范围保留 |
| `app.git_integration` | `git-integration` | 1 | 1 | 事项与提交关联查询 | 移植 | 同上 |
| `app.events` | `events` | 3 | 0（EventSource 直连） | 实时刷新 | 移植 | 协作能力；需保留 SSE 游标语义 |
| `app.ai` | `ai` | 49 | 23 | 需求整理/拆分、AI 治理 | 移植（核心子集） | 只移植有前端入口且有治理的路径；12 个已知 410 端点（`clarify`、`split`、`brainstorm`、`generate-test-cases`、`assess-release-readiness`、`analyze-test-failure`、`review-code`、`plan-sprint`、`suggest-automations`、`link-code-to-requirements`、`semantic-search`、`stream`）按 ADR 不移植 |
| `app.permissions` | `permissions` | 3 | 3 | 权限矩阵 | 移植 | 核心 |
| `app.features` | `features` | 1 | 1 | 功能开关 | 移植 | 前端据开关渲染 |
| `app.import_export` | `import-export` | 4 | 1 | CSV 导入（试点初始化） | 移植 | 无导入则试点靠手工录入 |
| `app.gantt_chart` | `gantt` | 11 | 1 | 时间线（核心） | 移植（仅视图） | 时间线属核心；历史 `GanttTask` 映射方式待确认 |
| `app.execution` | — | 0 | — | 作业队列与 worker | 移植 | P0-2 与 AI 任务执行的承载 |
| `app.scheduler` | — | 0 | — | 每日快照、AI 健康扫描、过期回收 | 移植 | P0-2 |
| `app.core`、`app.models` | — | — | — | 配置、鉴权、数据模型 | 移植 | 随各切片逐步落地 |
| `app.web` | — | — | — | SPA 静态托管与安全头 | 移植 | 单二进制部署需要静态托管 |
| `app.attachments` | `attachments` | 4 | 2 | 未在范围明列 | 待用户确认 | 历史附件迁移已排除，但上传是否进试点未定 |
| `app.workspace` | `workspace` | 1 | 1 | 未在范围明列 | 待用户确认 | 工作台汇总是否属“协作”未定 |
| `app.dashboards` | `dashboards` | 10 | 5 | 未在范围明列（自定义仪表盘） | 待用户确认 | 基本报表已由 reports/metrics 覆盖 |
| `app.pm_assessment` | `pm-assessment` | 18 | 9 | 未在范围明列 | 待用户确认 | 成熟度评估不在产品范围表内 |
| `app.processes` | `processes` | 9 | 3 | 自定义工作流的可能载体 | 待用户确认 | 与 `workflows` 职责重叠，需先定归属 |
| `app.risks` | `projects` | 4 | 43（合计） | 风险提示（范围仅提到依赖风险） | 待用户确认 | 独立风险登记是否进试点未定 |
| `app.traceability` | `traceability` | 2 | 2 | 未在范围明列 | 待用户确认 | 需求-测试追溯与 P1 测试草稿相关 |
| `app.outbound_webhooks` | `outbound-webhooks` | 6 | 4 | 通知渠道（可选 Webhook） | 待用户确认 | 试点是否只做站内通知未定 |
| `app.components` | `components` | 8 | 10 | 未在范围明列 | 待用户确认 | AI 创建会返回组件建议，取舍取决于是否保留该字段 |
| `app.delivery` | `delivery/publications` | 5 | 0 | 版本与发布（可能载体） | 待用户确认 | 与 `releases` 职责重叠，前端零调用 |
| `app.audit_logs` | `audit-logs` | 2 | 0 | 未在范围明列（P1-11 提出） | 待用户确认 | 审计可见性属试点增强，非首轮 |
| `app.integrations` | `integrations` | 9 | 4 | 第三方集成（JIRA 同步已排除） | 待用户确认 | 剩余集成项未逐一确认 |
| `app.automations` | `automations` | 8 | 7 | P2 事件/定时 AI 自动化 | 待用户确认 | 产品范围把 P2 放在试点后决定 |
| `app.approvals` | `approvals` | 7 | 6 | 未在范围明列 | 待用户确认 | 审批流是否属试点闭环未定 |
| `app.portfolios` | `portfolios` | 4 | 0 | 未在范围明列 | 暂不移植 | 前端零调用，范围表未列项目组合 |
| `app.project_templates` | `project-templates` | 5 | 0 | 未在范围明列 | 暂不移植 | 前端零调用 |
| `app.analytics` | `analytics` | 2 | 0 | 未在范围明列 | 暂不移植 | 前端零调用，指标由 metrics 承担 |
| `app.value_maps` | `value-map` | 1 | 1 | 无 | 仅保留 Python | ADR-0016 点名不移植 |
| `app.knowledge` | — | 0 | — | 无 | 仅保留 Python | ADR-0016 点名；仅有服务层，无路由 |
| `app.code_agent` | `code-agent` | 5 | 0 | 无（自治交付冻结） | 仅保留 Python | ADR-0016 点名；前端零调用 |
| `app.im_integration` | `im-integration` | 1 | 0 | 无 | 仅保留 Python | ADR-0016 点名 |
| `app.issues` | `issues` | 7 | 0 | 无（已由 WorkItem 统一） | 仅保留 Python | ADR-0014 退休模块，前端零调用 |
| `app.requirements` | `requirements` | 9 | 0 | 无（已并入事项） | 仅保留 Python | 同上 |
| `app.five_whys` | `five-whys` | 15 | 0 | 无 | 仅保留 Python | 前端零调用 |
| `app.wiki` | `wiki` | 17 | 11 | 无（Confluence 全量替代已排除） | 仅保留 Python | 范围明确排除；模块保留不删除 |
| `app.security_levels` | `security-levels` | 6 | 0 | 无（字段级屏幕方案排除） | 仅保留 Python | 复杂字段方案不在范围 |
| `app.custom_fields` | `custom-fields` | 6 | 0 | 无（同上） | 仅保留 Python | 前端零调用 |
| `app.ai_sdlc` | `ai-sdlc` | 7 | 4 | 无（自治交付冻结） | 仅保留 Python | ADR-0014/0016 冻结自治交付线 |
| `app.ci_integration` | — | 0 | — | 未在范围明列 | 暂不移植 | 路由已注册但无端点 |

## 后台进程依赖

| 进程 / 能力 | 入口 | 直接依赖的模块 |
|---|---|---|
| worker（作业执行） | `app/execution/worker.py` | ai、approvals、automations、code_agent、core、delivery、events、execution、models、reports、scheduler |
| scheduler（定时任务） | `app/execution/scheduler.py` | automations、core、models |
| scheduler 任务体 | `app/scheduler/*.py`（快照、AI 健康、workspace 回收） | ai、core、models、work_items、workflows |
| 邮件 outbox | `app/notifications/email/worker.py` | core、models、notifications |
| SSE / 实时事件 | `app/events/router.py` | ai、code_agent、core、events、execution、models |

结论：worker 与 SSE 的依赖面包含 `code_agent`、`delivery`、`ai_sdlc` 等不移植模块，Go 端不能照抄作业类型。Go worker 只实现保留切片需要的作业动作（定时任务、报表草稿、AI 重生成），不含 `agent_run`/`coding_run`。

## 表二：切片排期草案

人日为估算，含自测与差分语料扩充，不含验收人时间。P0 项来自评审稿 `ai-pm-product-review.md`，用户已决定不在 Python 上实现，改由对应 Go 切片承担。

| 编号 | 范围（模块/端点） | 依赖 | 差分语料要点 | 预估人日 | 并入的 P0 项 |
|---|---|---|---|---:|---|
| S1（已完成） | `auth`、健康与版本端点 | — | 登录、当前用户、健康探针 9 例 | 3 | — |
| S2（已完成） | `GET /work-items` 列表与过滤 | S1 | 项目/状态/类型/负责人/标签、limit、可见性 6 例 | 2 | — |
| S3 事项读写与状态流转 | `work-items` 创建、详情、更新、revision、编号计数器、审计行、状态流转与状态分类 | S1、S2 | 创建成功、非法枚举、revision 冲突 409、并发编号唯一、状态非法流转、审计副作用 | 7 | — |
| S4 搜索与 RQL | `search` 词法/语法/编译/查询、`filters` 保存过滤器 | S3 | 运算符与优先级、分页排序、跨项目过滤、过滤器 CRUD 与权限 | 5 | — |
| S5 权限矩阵 | `permissions`、六类身份读写守卫 | S3 | 六身份 × 读/写矩阵逐格比对；`prediction` 类端点同样走项目 view 校验（覆盖 P0-3②） | 3 | — |
| S6 看板 | `lean_kanban` 看板、列、WIP、移动排序 | S3、S5 | 移动后 rank、WIP 超限拒绝、列权限 | 3 | — |
| S7 迭代 | `sprints` 规划/开始/完成/结转，`sprint_reports` 快照消费 | S3、S5 | 唯一进行中迭代、结转未完成项、快照缺失时的“尚无每日快照” | 4 | — |
| S8 账号、成员与通知入口 | `admin_users`、`teams` 候选用户、`auth` 自助改密、`notifications` 列表与未读、`projects` 成员 | S1、S3 | 建号不强制改密、候选用户分页搜索、重复成员 409 而非假成功、通知可见性、未读计数 | 5 | P0-1 |
| S9 协作副作用 | `comments`、`watches`、`activity`、提及、`events` SSE、`notification_preferences` | S3、S8 | SSE 游标重放与断线重连、事件幂等、偏好生效范围 | 4 | — |
| S10 后台进程 | `execution` worker/scheduler、邮件 outbox、每日快照与 AI 健康任务 | S7、S9 | 作业认领与租约、失败重试、定时任务去重、outbox 投递与重试 | 4 | P0-2 |
| S11 AI 治理与需求 AI | `ai` 核心（创建/完善/拆分/对话）、价目配置、预算与熔断、功能开关 | S3、S5、S10 | 契约回归语料（stub 与 live 分开）、预算拦截、无价目拒绝 USD 预算、410 端点不上线 | 6 | P0-3③④ |
| S12 报表与指标 | `metrics`、`reports`、`defect_analysis`、`insights` | S7、S10 | 燃尽/燃起数字对账、工时与负荷同量纲、缺陷分布、P95 延迟 | 5 | — |
| S13 工时与容量 | `time_logs`、容量与负荷子集 | S7 | 工时增删改对账、未知容量显示未知、跨项目权限 | 4 | — |
| S14 版本、测试与 Git | `versions`、`releases`、`test_runs`、`testing`、`git`、`git_integration` | S3 | 版本与事项关联、测试草稿采纳、提交-事项编号关联 | 4 | — |
| S15 迁移与切换 | schema 所有权、双实现退出、部署切换 | 全部 | 全量语料 + 单二进制冒烟 | 4 | — |

核心切片（S1 认证、S2 事项读、S3 事项读写与状态流转、S4 搜索/RQL、S5 权限矩阵、S6 看板、S7 迭代）累计 **27 人日**，在 ADR-0016 的 30 人日建议值以内，余量 3 人日。全部切片合计约 63 人日，不含验收与团队试点。

P0 项的 Go 行为：

- **P0-1（S8）**：管理员建号可选不强制改密；自助改密端点真正可达（前端补最小设置页）；新增“全量可选用户”分页搜索接口；成员重复提交返回明确错误；通知中心对所有成员可见并带未读徽标；部署侧只需环境变量与转发头信任（`FORWARDED_ALLOW_IPS`），runbook 由交付文档补。
- **P0-2（S10）**：Go 二进制提供 `scheduler` 与 `worker` 子命令，同一镜像不同入口；每日快照、周报规则、AI 健康扫描与过期回收按项目/日去重；试点前一天验证 `sprint_snapshots` 逐日增长。
- **P0-3③④（S11）**：价目表可配置并支持网关别名；成本未知不再立即把任务置为 `cancelled`，改为 token 上限 + 告警 + 允许一次重试；当前模型无价目时拒绝保存 USD 预算并返回可操作错误（P0-3① 的 12 个遗留端点由“不移植”直接消解，② 由 S5 权限矩阵覆盖）。

试点门槛建议：核心切片（S1–S7）加 S8、S10、S11 完成后进入 L01/L02，其余切片可在试点并行。此顺序待用户确认。

## 待用户确认

1. 表一中 14 个“待用户确认”模块的取舍：attachments、workspace、dashboards、pm_assessment、processes、risks、traceability、outbound_webhooks、components、delivery、audit_logs、integrations、automations、approvals（逐项保留还是排除）。
2. 时间线实现方式：`gantt_chart` 只做视图（项目里程碑 + 事项日期），还是同时移植历史 `GanttTask` 映射；后者要单列人日。
3. `processes` 与 `workflows` 的职责归属，`delivery` 与 `releases` 的职责重叠由谁承接。
4. 试点门槛是否采用“S1–S8、S10、S11 完成即试点”，还是等更多切片。
5. 63 人日的总体预算是否接受；若压缩，可先砍 S12–S14 的报表细化与测试/Git 关联。
6. `wiki`、`issues`、`requirements`、`custom_fields`、`security_levels`、`five_whys` 长期只保留 Python 是否可接受（Go 端 404 还是代理到 Python）。
7. S15 的切换方式：Go 只读 Alembic schema 持续多久，何时由谁拥有迁移工具与回滚责任。
