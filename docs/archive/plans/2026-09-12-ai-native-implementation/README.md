# RDTools AI 原生研发平台：任务级实施计划

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

日期：2026-09-12。基线：`ff3dec3`。状态：**待实施的计划**，没有业务代码变更，也没有执行 Git 提交。

本计划落实 [已讨论的设计方案](../2026-09-12-ai-native-rdtools-design.md)。共 **128 个任务、6 个工作组**，以“一项明确行为、一组相关验证、一次可独立审阅的提交”为拆分目标。每项都有依赖、文件范围、实施内容、验收、兼容边界和提交信息。

## 1. 如何使用

开发者或 Agent 每次领取一个任务 ID，先阅读本文件，再阅读对应任务卡和直接依赖的最终产物。**编号是索引，依赖才是开发顺序。** 不需要一次加载六份清单。

| 任务组 | 数量 | 范围 |
|---|---:|---|
| [A：基础规则、MCP 与工作台](01-foundation.md) | 31 | 共享用例、权限/scope、事务、版本、真实数据状态 |
| [D：AI 草稿与采纳](02-ai-drafts.md) | 20 | 测试、Intake、排期、SDLC、总结和缺陷草稿 |
| [R：可靠执行](03-execution.md) | 25 | 任务说明、上下文、持久任务、恢复、取消、隔离与部署 |
| [P：真实交付](04-delivery.md) | 18 | 证据快照、批准内容、PR 幂等发布、CI 与验收 |
| [T：人机协作与反馈](05-team-feedback.md) | 27 | 身份接入、评审容量、预算、成本质量、复盘与评测 |
| [O：验证与交付准备](06-verification.md) | 7 | 浏览器主链、真实试用、升级回退和效果验证 |

[机器可读任务清单](tasks.json) 与 Markdown 任务卡内容对应，提供 `id`、`depends_on`、`scope`、`acceptance`、`verification` 和 `suggested_commit`，便于按任务派发。全部状态初始化为 `todo`，不因依赖已存在或旧文档标完成而提前勾选。

现有代码已经有人机身份、测试草稿、台账函数、Agent Run 和状态流转；任务只扩展缺口，不从零重建这些能力。T01 补的是身份的受管接入流程，D03 补的是台账业务接线，R11 补的是任务持久执行。

## 2. 原子提交规则

1. **实现与验证一起提交。** 不单独提交故意失败的测试；不留空实现等待下个提交补齐；测试应验证行为与事务，不能只断言调用了某个内部方法。
2. **模型与迁移一起提交。** 新表/字段、模型注册、显式 Alembic 迁移和迁移验证属于同一任务。不得先提交模型、在下一个提交才使数据库可启动。
3. **接口契约一起提交。** HTTP schema 变化必须同提交更新生成的 `frontend/src/api/generated/schema.d.ts`。若变化会破坏现有前端，兼容 Adapter 或现有消费方也须在同提交修复；新增兼容接口的 UI 可以在后续任务独立接线。
4. **先兼容扩展，再切换，再退役。** 存量路由、MCP 工具和运行记录有明确兼容窗口；删除旧路径必须等调用方迁移任务完成。旧审批只授权原动作，不能被解释为新动作。
5. **一次提交只解决本任务。** 相关业务测试、文档、依赖锁文件、生成类型是本任务的一部分；无关格式化、清理、模型升级和 UI 改版不混入。
6. **中间版本可启动、可测试。** 未接线的新能力默认不接管生产流量；新模式通过显式配置启用，并保留兼容路径。新增纯 schema 任务是可独立迁移的提交，暂未被消费不等于可省迁移测试。
7. **数据回退与代码回退分开。** 可回退 UI 或关闭新入口；已有新业务数据时优先前向修复，不默认执行生产数据库 downgrade。回退要保留 run、草稿、审批和发布回执。
8. **完成必须有事实。** 记录最终 SHA、实际运行的命令和结果、未验证项；无代码差异时记录“基线已满足”及证据，不为凑任务创建空提交。
9. **任务变大时继续按行为切分。** 若实际改动超出任务卡的一项行为，使用原编号加后缀建立子任务并更新依赖；每个子任务仍必须可运行。不能简单按“先后端文件、再测试文件”拆出坏的中间版本。

建议提交正文包括任务 ID、行为变化、兼容处理、测试证据。任务卡已给出 Conventional Commit 风格标题。**本次只编写计划，提交标题是后续开发建议，不表示已提交或需要现在提交。**

## 3. 已明确的实现选择

| 问题 | 本计划采用的默认选择 |
|---|---|
| 业务事实 | WorkItem 负责交付事项；Requirement、SprintItem、TestCase、Approval、Run 保持各自含义。按用例聚合，避免大规模合表 |
| 权限 | 认证身份、API Key scope 与项目/对象权限共同限制；scope 空列表沿用“无额外限制”，不等于获得所有项目权限 |
| 普通修改与状态 | 任意事项修改都参与 revision；同一次字段+状态修改只加一次；专用批量流转保持全有或全无；旧混合 CRUD 保留既定逐项结果 |
| AI 草稿 | 版本化预览/编辑/采纳；正式记录、决定、回执同事务；一次选择采纳关闭整份草稿，保留未选条目的记录 |
| 幂等 | 新调用使用稳定操作 ID+请求内容哈希；相同键不同内容拒绝；旧未带键调用按既有协议兼容，不把超时盲重试当安全 |
| 执行 | PostgreSQL 保存任务、租约、检查点和事件；Redis 仅作共享通知；独立 worker 执行；不同时增加第二套任务队列 |
| 本地开发 | 临时单 Web worker；SQLite 仅承诺单执行 worker；多进程与并发语义由真实 PostgreSQL 验证 |
| 编码隔离 | 首先实现一款工具的容器执行；受执行代码拿不到宿主目录、数据库/JWT 或发布凭据；trusted_local 只作显式开发模式 |
| 首个托管平台 | 默认 GitHub；真实团队使用 GitLab 时替换 P08–P10 的 Adapter 任务，其余证据与批准协议不变；实施时核实实际平台接口 |
| PR 与批准 | 批准绑定仓库、目标、任务版本和产物哈希；本地提交、远端 PR、CI、发布、验收分别记录；修复的新产物需新的适用批准 |
| 指标 | 采纳与修改分开，pending/unknown 单列；记录任务类型、样本数、窗口与价格版本；不推断个人生产力或预设提效百分比 |

涉及长期架构取舍的变化应更新对应 ADR，受影响领域术语更新 CONTEXT。这里的默认选择是可执行设计，不要求先开会重新决定每个常规实现细节。

## 4. 阶段与最小交付范围

```mermaid
flowchart LR
    A[身份、权限与事项用例] --> D[版本化草稿与采纳]
    A --> R[运行关联与可靠执行]
    D --> W[真实主链与工作台]
    R --> P[证据、审批、PR 与 CI]
    W --> G1[真实团队迭代验收]
    P --> G2[真实 Agent 交付验收]
    P --> T[评审容量、质量与费用]
    D --> T
    T --> G3[连续迭代效果验证]
```

| 阶段 | 代码交付与测试出口 | 实际使用出口 | 是否等待外部条件 |
|---|---|---|---|
| M0：开始实施 | A01 固定基线；A02/A03 等小修正可先交付 | 无 | 不需要 |
| M1：可信日常主链 | O02 及其依赖闭包，共 42 项；包括基础规则、测试草稿审阅、工作台与浏览器主链 | O03：真实团队一个迭代 | O03 需要团队和观察窗口；不阻塞独立代码开发 |
| M2：真实 Agent 交付 | R25、P18 及其依赖：检查点、恢复、隔离、证据、PR、CI | O04：一款实际 Agent + 测试仓库 + 实际模型 | 真实凭据/工具/允许预算只影响 O04，开发可用测试替身 |
| M3：扩展草稿与团队反馈 | 剩余 D 任务、T 任务、D19、O05、O06 | O07：连续迭代效果记录 | 真实效果必须有足够观察数据 |

M1 **不依赖**全量 SDLC 模板迁移、容器自治、真实远端 PR、模型费用报表或复盘界面。它仍沿用“让真实团队先用完一个迭代”的既定目标。R02/R03 与 T01 因工作台的运行权限需求，提前进入 M1，**不意味着提前完成整条 R/T 工作组**。

新功能可以在其直接依赖完成后开发，但阶段的真实验收不能用固定响应测试替代。M1/M2 的 `LIVE` 任务如果缺外部条件，状态记为 `waiting_external` 并写清缺项，完成其余独立工作。

<details>
<summary>M1 的完整任务依赖集合（42 项）</summary>

[A01](01-foundation.md#A01)、[A03](01-foundation.md#A03)、[A04](01-foundation.md#A04)、[A05](01-foundation.md#A05)、[A06](01-foundation.md#A06)、[A07](01-foundation.md#A07)、[A08](01-foundation.md#A08)、[A09](01-foundation.md#A09)、[A10](01-foundation.md#A10)、[A11](01-foundation.md#A11)、[A12](01-foundation.md#A12)、[A13](01-foundation.md#A13)、[A14](01-foundation.md#A14)、[A15](01-foundation.md#A15)、[A16](01-foundation.md#A16)、[A17](01-foundation.md#A17)、[A18](01-foundation.md#A18)、[A19](01-foundation.md#A19)、[A20](01-foundation.md#A20)、[A21](01-foundation.md#A21)、[A22](01-foundation.md#A22)、[A23](01-foundation.md#A23)、[A24](01-foundation.md#A24)、[A25](01-foundation.md#A25)、[A26](01-foundation.md#A26)、[A27](01-foundation.md#A27)、[A28](01-foundation.md#A28)、[A29](01-foundation.md#A29)、[A30](01-foundation.md#A30)、[A31](01-foundation.md#A31)、[D01](02-ai-drafts.md#D01)、[D02](02-ai-drafts.md#D02)、[D03](02-ai-drafts.md#D03)、[D04](02-ai-drafts.md#D04)、[D05](02-ai-drafts.md#D05)、[D06](02-ai-drafts.md#D06)、[D07](02-ai-drafts.md#D07)、[O01](06-verification.md#O01)、[O02](06-verification.md#O02)、[R02](03-execution.md#R02)、[R03](03-execution.md#R03)、[T01](05-team-feedback.md#T01)。

</details>

## 5. 第一轮建议开发顺序

以下顺序已经满足相应直接依赖。它先处理部署、事务、规则与状态恢复，再进入草稿和体验。

| 顺序 | 任务 | 建议提交 |
|---|---|---|
| 1 | [A01](01-foundation.md#A01) 固定实施基线和兼容规则 | `docs(plan): record atomic AI-native implementation baseline` |
| 2 | [A02](01-foundation.md#A02) 将临时部署统一为单 Web worker | `fix(deploy): require one worker for in-process execution` |
| 3 | [A03](01-foundation.md#A03) 修正 MCP 事务的提交条件 | `fix(mcp): commit flushed writes at request completion` |
| 4 | [A04](01-foundation.md#A04) 保留并传递执行身份与 API Key scope | `feat(auth): propagate scoped execution context` |
| 5 | [A05](01-foundation.md#A05) 集中事项读取与责任人资格规则 | `refactor(work-items): centralize access and owner validation` |
| 6 | [A06](01-foundation.md#A06) 集中单个事项创建 | `refactor(work-items): route creation through a governed use case` |
| 7 | [A07](01-foundation.md#A07) 对全部事项修改应用版本约束 | `fix(work-items): enforce revisions for all mutations` |
| 8 | [A08](01-foundation.md#A08) 让旧批量 CRUD 复用单项规则 | `fix(work-items): apply governed rules to legacy bulk CRUD` |
| 9 | [A26](01-foundation.md#A26) 建立 PostgreSQL 关键行为测试入口 | `test(db): add PostgreSQL concurrency and migration gates` |
| 10 | [A09](01-foundation.md#A09) 统一事项变更审计与 actor 归因 | `feat(audit): record governed work item mutations` |
| 11 | [A10](01-foundation.md#A10) 让 MCP 事项查询复用可见性规则 | `fix(mcp): scope work item reads through shared queries` |
| 12 | [A11](01-foundation.md#A11) 让 MCP 单项写入复用事项用例 | `fix(mcp): use governed work item commands` |
| 13 | [A12](01-foundation.md#A12) 实现 MCP 批量状态流转的全有或全无 | `fix(mcp): make bulk status transitions atomic` |
| 14 | [A13](01-foundation.md#A13) 让内置 Agent 事项写入复用规则 | `fix(agent): govern work item mutations through shared use cases` |
| 15 | [R01](03-execution.md#R01) 修正审批恢复动作与工具结果判断 | `fix(approvals): resume the approved tool and classify outcomes` |

接着推进 [D01](02-ai-drafts.md#D01)–[D07](02-ai-drafts.md#D07) 的测试草稿链、[A16](01-foundation.md#A16)–[A19](01-foundation.md#A19) 与 [A28](01-foundation.md#A28)–[A31](01-foundation.md#A31) 的 MCP 授权适配、[A21](01-foundation.md#A21)–[A23](01-foundation.md#A23) 的页面真实状态；依赖满足后再交付 A20/A24/A25/A27/O02。

T01→R02/R03 与 O01 可以在第一轮穿插。所有任务仍按单任务提交，不把“同时可做”理解为授权自动启动多个 Agent；本计划没有执行任何代理委派。

共享文件（`core/permissions.py`、`work_items/router.py`、`api/client.ts`、模型注册、迁移链、`compose.yaml`）以合入顺序串行协调。不同页面或不同 Provider Adapter 可独立开发；合入时重新生成契约，禁止覆盖他人改动。

## 6. 验证标记与命令

每张任务卡的验证标记是最小要求，不能替代其具体验收条件。若实际修改扩大范围，增加适用标记；不重复运行与变化无关的昂贵检查。当前 `pytest` 可执行脚本曾有启动路径问题，统一用 `python -m pytest`。

| 标记 | 要做什么 |
|---|---|
| `DOC` | 本地链接、编号、依赖无环、命令/路径和状态准确；不为纯文档添加业务测试 |
| `BE` | 运行受影响领域的 pytest；后端编译、类型和 lint；不能 mock 掉本任务要验证的用例/权限/事务 |
| `FE` | 对有行为变化的页面/状态 Module 跑 Vitest；lint、typecheck、build；低影响纯展示调整用定向检查 |
| `API` | 生成 OpenAPI 类型并同提交；检查生成结果与消费方类型；MCP 参数按实际工具协议额外验证 |
| `M` | 显式迁移、唯一 head、空库升级、`alembic check`；有历史数据时用旧 schema 副本升级并验证 |
| `PG` | A26 的临时 PostgreSQL；两个独立事务/连接验证 CAS、租约、幂等与原子性；不用 SQLite 通过替代 |
| `PERF` | 重跑 README 中已有事项流转性能基准；保持 p95 ≤ 300ms、SQL ≤ 12 的既定门槛；仅在相关变化时运行 |
| `OPS` | 用独立非秘密测试配置验证 Compose、健康检查、进程模式与重启；配置解析不输出真实环境变量 |
| `EXEC` | 独立测试容器/Git 工作区验证文件、环境、资源、网络、取消和回收；不对用户仓库做试验性写入 |
| `E2E` | O01 的真实前后端浏览器测试；固定模型仅验证程序行为；保留失败 trace |
| `LIVE` | 实际团队/模型/工具/托管平台验收；记录版本、ID、窗口与结果；缺条件保持待验收 |
| `FULL` | README 与当前 CI 的完整门禁；A01 建立基线、阶段候选交付与最终合入时执行 |

后端每个有实际代码变化的提交，至少运行相关测试与静态检查：

```bash
cd backend
uv run --frozen --extra dev python -m pytest -q tests/<本任务相关测试文件>
uv run --frozen python -m compileall -q app
uv run --frozen pyright app scripts
uv run --frozen ruff check app scripts
```

其中尖括号是待替换的测试路径，不可原样执行。任务卡中标“新”的文件由该任务创建；新增测试进入已有 pytest 搜索路径，不能只在本地手工运行。

前端行为变化执行：

```bash
cd frontend
npm run lint
npm test -- src/<本任务相关测试文件>
npm run typecheck
npm run build
```

HTTP 契约变化时从 frontend 执行 `npm run generate:api-types`；生成类型与对应 schema 一起提交。不要手工编辑生成文件，也不要为下一项未实现的能力预写不真实的接口类型。

迁移验证只在临时数据库中执行：

```bash
cd backend
migration_check_dir="$(mktemp -d)"
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$migration_check_dir/rdtools.db" uv run --frozen alembic upgrade head
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$migration_check_dir/rdtools.db" uv run --frozen alembic check
uv run --frozen alembic heads
```

临时目录核对后清理；不要把任务变量指向已有业务数据库。PostgreSQL 版本由 A26 加入对应门禁。每个新迁移的 revision/down_revision 在实施时根据当时唯一 head 确定，本计划不提前占用迁移编号。

阶段候选交付运行 `uv run --frozen --extra dev python -m pytest`、README 中的事项分支覆盖率门槛及全部前端检查，并执行新增适用的 PG/E2E/EXEC 作业。**每个原子提交自身也必须通过现有 CI；上述定向命令是本地验证起点，不能用来豁免 CI。** 本地完整结果只在代码/依赖/环境仍适用时复用。

## 7. 数据和接口演进的提交配套

| 变化 | 同一提交必须包括 | 可以后续独立提交 |
|---|---|---|
| 加表/字段 | 模型、注册、迁移、迁移测试；默认值与旧数据读取 | 新 UI；纯新增能力的后续调用方 |
| 修改 HTTP schema | 后端行为与校验、生成类型；所有会因此编译/运行失败的既有调用方 | 与旧接口共存的新功能 UI |
| 修改 MCP 参数/语义 | 注册 schema、Adapter、授权与事务测试、工具说明/示例 | 与该工具无关的客户端功能 |
| 增加草稿类型 | 类型验证、来源授权、正式写入/台账/回执原子性 | 草稿的独立展示与采纳交互 |
| 切换运行模式 | 配置、worker 路径、健康检查、恢复和停机兼容说明 | 额外的运行仪表盘 |
| 退役旧入口 | 消费清单已迁移的证据、旧调用明确错误、存量记录兼容 | 后续清理无消费者代码 |
| 外部写入 | 稳定操作标识、批准对象核对、回执、超时核对、失败状态 | 下一家托管平台的 Adapter |

不得把“接口已经声明”“模型已经存在”“测试通过”“真实验收完成”合成一个状态。任务状态建议采用 `todo → in_progress → implemented → verified → committed`；涉及 `LIVE` 的任务增加 `waiting_external`，只在取得实际记录后完成。

## 8. 任务领取与提交记录模板

```text
任务：<ID> <标题>
基线：<branch / SHA>
直接依赖：<每项提交 SHA，或基线已满足的证据>
本次行为：<一句话>
修改范围：<实际文件>
兼容/迁移：<旧数据、旧调用、开关和部署影响>
验证：<命令、结果、测试环境>
未验证：<具体缺口；没有则写无>
提交：<SHA> <建议标题或与最终实现一致的标题>
实际验收：<若适用，记录 run / approval / PR / check / 迭代标识>
```

建议给实施 Agent 的指令：

> 实施任务 <ID>，以上一项已合入提交和本计划为基线。先核对直接依赖及相关 AGENTS.md，完成本任务代码、必要迁移/类型/文档和验证；保留其他人修改，不实施其他任务。若已获得本轮提交授权，完成后只提交本任务关联文件；否则提供可审阅 diff 与验证结果。不要把缺少真实凭据当作独立开发工作的阻塞。

## 9. 范围覆盖与后续条件项

| 原设计要求 | 主要落点 |
|---|---|
| 统一规则、MCP scope 与审计 | A03–A20、A28–A31 |
| 草稿编辑、选择采纳、台账与旧入口收敛 | D01–D20 |
| 真实工作台、仪表盘、仓库与主链导航 | A21–A27、O01–O03 |
| 任务说明、运行归属与上下文 | R02–R07、R20、T01 |
| 持久任务、断线恢复、重试、隔离、多 worker | A02、R08–R25 |
| 完整变更、审查、批准对象、真实 PR/CI | P01–P18、O04 |
| 人机容量、reviewer、队列与路由 | T01–T09 |
| 费用、预算、采纳/质量指标 | T10–T18 |
| CI 修复与同 PR 迭代 | T19–T20 |
| 复盘、知识与后续事项 | T21–T22 |
| 模型/提示词和检索评测 | T23–T25 |
| 接入体验、文档、升级回退、效果验证 | T26–T27、O05–O07 |

第二种代码托管/编码 Adapter、持久向量索引、全量代码图谱、更大组织能力不预排“从零建设”任务。分别在 O04 的真实兼容差异、T25 的召回基准或 O07 的使用瓶颈达到明确条件后，形成有范围和验收的新任务。MCP 标准远程 OAuth 互通同样在出现具体客户端要求时新增任务，不与本轮内部 API Key scope 修正混为一谈。

本计划没有指定日历工期或提效承诺。128 项是完整范围的提交级分解，**不要求全部完成才可使用或试用**；第一批小修正和 M1 主链可先交付。

## 10. 本次计划编写的验证

本次重新核对了工作区与关键实现路径，保留上一轮设计文件；仅新增本目录的计划材料。上一轮“58 项定向测试通过”属于继承证据，本轮没有把它计作新增功能验证，也没有重跑业务测试。

本轮检查任务 ID 唯一、直接依赖存在、依赖图无环、阶段闭包、Markdown/JSON 同步和本地链接。实际实现、Git 提交、数据库迁移、外部服务调用与真实团队验收均尚未发生。

