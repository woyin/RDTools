# RDTools Go backend (port in progress)

目标：用 Go 1:1 重写当前 Python 后端，最终不再依赖 Python 运行。

顺序与停止条件见 [ADR-0016](../docs/adr/0016-go-backend-rewrite-before-pilot.md)：Go 优先，团队试点等核心切片完成后再开始。
模块清单与切片排期草案见 [module-inventory](../docs/plans/2026-11-15-go-rewrite/module-inventory.md)。

## 当前状态

| 切片 | 内容 | 状态 |
|---|---|---|
| S1 认证 | `POST /api/v1/auth/login`、`GET /api/v1/auth/me`、`/healthz`、`/health/readiness`、`/health/version` | 与 Python 参考实现 9/9 一致 |
| S2 事项（读） | `GET /api/v1/work-items/`：项目/状态/类型/负责人/标签过滤、limit、管理员与成员可见性 | 6/6 一致（累计 15/15） |
| S3 事项读写与状态流转 | `POST /work-items/`、`GET /work-items/{id}`、`PUT /work-items/{id}`、`PATCH /work-items/{id}/status`、`GET /work-items/{id}/transitions`：校验（负责人资格、关联一致性、类型层级）、revision 乐观锁、项目编号计数与跨项目迁移改键、labels 替换写、审计行、状态分类与流转规则；以及 `/components` 7 个端点与事项-组件关联 | 写路径 76/76、组件 38/38 一致（累计 129/129） |
| S4 搜索与 RQL | `POST /search/work-items`（RQL）、`POST /search/work-items/export`、`GET /search/rql/suggest`、`GET /search/`（全局）与 `GET /search/quick`；`filters` 保存过滤器的 CRUD、条件搜索与旧条件转 RQL | RQL 与搜索 78/78、过滤器 36/36 一致（累计 244/244） |
| S6 看板 | `/kanban` 全部 10 个端点（看板与列 CRUD、泳道、移动、精益指标）；`POST /work-items/{id}/rank` 分数排序（midpoint/head/tail/回填 + 重平衡 + CAS） | 看板与排序 43/43 一致（累计 343/343） |
| S7 迭代 | `/sprints` CRUD、开始/完成（唯一进行中、结转未完成项、当日快照）、成员增删改（执行者/评审人资格、重复参加 409）、迭代看板；`/sprints/{id}/burndown|burnup|cumulative-flow`、`/sprints/projects/{id}/velocity` 只消费已落库快照；`GET /work-items/board`（进行中迭代或待办池）；事项响应与 RQL 结果附加 `sprint` 摘要 | 迭代与快照 76/76 一致（累计 419/419） |
| S5 权限矩阵 | `internal/authz` 收敛全部角色判断（S2–S4 调用点已改用它，行为不变）；`GET /permissions/matrix`（项目矩阵要 `settings.administer`，全局矩阵要全局管理员，读请求不落库）、`POST /permissions/`、`PUT /permissions/{id}`；六类身份 × 读/写守卫逐格比对；422 明细统一由 `internal/api/validation.go` 生成 | 权限 56/56 一致（累计 300/300） |
| S8 账号、成员与通知 | `PUT /auth/password`（查询参数、策略与历史校验、epoch 失效旧 token）；`/admin/users/` 列表/建号/改字段/重置密码（建号可选不强制改密）；`/teams/users`、`/teams/users/available`（分页搜索、`projects.administer` 边界）、项目成员增删改（重复成员 409）；`/notifications` 列表、未读计数、已读、全部已读、渠道 CRUD、站内投递 | 账号、成员与通知 87/87 一致（累计 507/507） |

核心切片 S1–S7 已全部完成，S8 也已在两侧实现（方案 A，见 ADR-0016 决策 6），九组语料 507 例零差异。按各任务总结的耗时估计：S1 3、S2 2、S3 约 6–6.5、S4 约 4、S5 约 2.5、S6 约 3、S7 约 5，加两次写路径修复约 1 人日，核心切片合计约 **26–27 人日**，低于 module-inventory 的 28 人日预算（S7 单项约 5 人日，比该切片的 4 人日预估多 1 人日）。

## 等效性怎么验

`backend/scripts/parity/run_local.sh` 会：

1. 起一次性 PostgreSQL，用现有 Alembic 迁移建库（Go 暂时复用 Python 迁移产生的 schema）；
2. `seed.py` 写入固定身份（全局管理员、项目所有者、项目管理员、项目成员、只读成员、非成员）、项目与事项（固定 UUID 与时间戳）；
3. 分别启动 Python 参考实现（18081）与 Go 候选（18082），端口占用时直接报错退出；
4. `run_parity.py` 回放九组语料，比较状态码、content-type 与 JSON 结构；需要确定性的语料另用 `reset_sql` 在每一侧运行前重置状态，并用 `db_readback` 读回数据库核对审计行、编号计数器、key 别名、标签关联、resolution 与权限行。

```bash
bash backend/scripts/parity/run_local.sh   # 期望：auth 15 + 写路径 77 + 组件 38 + 搜索 78 + 过滤器 36 + 权限 56 + 看板 43 + 迭代 77 + 账号 87，九组都 diffs: 0（累计 507 例）；末尾再跑 `go test ./internal/store -run 'TestMoveCardRollsBack|TestSprintFixtures'`
```

## 约定

- `access_token` 每次不同，比较时归一化为占位符。
- 时间输出按 Python `datetime.isoformat()`：微秒非零才带 6 位小数。
- 标签过滤沿用 Python 语义：去空格、大小写不敏感、命中任一即返回。
- 可见性：管理员看全部；其他人看自己报告、所属项目或自己拥有的项目。
- Python 只作为 CI 参照实现；Go 端不 import、不调用任何 Python 代码。
- 差异先改 Go；若确认 Python 行为是缺陷，另行立项，不在移植里顺手改。
- 写路径用例逐侧重置：`reset_sql` 在请求前重置行、计数器与审计，`db_readback` 用 `{json.id}` 等占位符按本侧响应读回；`created_at`/`updated_at`/`id` 每侧不同，按 `ignore` 排除。
- 编号并发唯一由数据库保证：`UPDATE projects … RETURNING` 串行化 + `(project_id, number)` 唯一约束；语料只覆盖顺序分配，不覆盖真实并发。
- labels 用替换写语义：请求带该键就整组替换（`[]` 清空），不带或为 `null` 不动；名称去空格、大小写不敏感去重，保留首次出现的写法。
- 跨项目迁移在写 `project_id` 的同一事务内改编号，并把旧 key 记入 `work_item_key_aliases`；审计的 `changed_fields` 只列 `project_id`，不列 `number`。
- RQL 值一律是绑定参数，SQL 只拼固定片段；用户可见范围在用户表达式之后强制附加，`OR`/`NOT` 无法逃逸。语法错误返回 400，detail 为 `{message, position}`（0 起始字符偏移）。
- 裸词里不能出现 `-`（`key = PAR-1` 是词法错误），比较 key 类字段要写成 `key = "PAR-1"`；关键词作值也要加引号。
- 搜索只覆盖已移植实体（事项、需求、缺陷），`wiki_page` 与 `comment` 不在 Go 结果集中，这是与 Python 有意的差异。
- 保存过滤器的 `conditions` 是旧格式：保存时可以只给 `rql`、只给条件，或两者都给；只给条件时按 Python 的映射规则转成 RQL（无法映射的条件进报告，不写入 `rql`）。
- 权限判断只有一处：`internal/authz`。账号级管理员与项目所有者都折算成 `owner`，其余按 `project_members.role` 取 `admin`/`member`/`viewer`；非成员返回"不是项目成员"，成员但该格被拒返回"角色没有该权限"，两条 403 文案分开。
- 矩阵单元格：`role_permissions` 有该 `(project, role, resource, action)` 行就用它的 `allowed`，否则用内置默认表（owner 全允许；admin 除 `settings.administer` 外全允许；member 只能 view/create/edit 且不含 settings、approvals；viewer 只能 view 且不含 settings）。
- 行级可见性也来自 `authz.VisibilityClause`（自己报告 / 自己拥有的项目 / 自己加入的项目），列表与 RQL 共用同一段 SQL，避免两处漂移。
- 看板移动复用 S3 的流转规则：目标列（id / status_key / statuses 任一命中）把 `allowed_transitions` 收敛到唯一状态才写；0 个目标 422「当前状态不能流转到目标看板列」，多个 422「目标看板列包含多个可选状态，请直接传入状态 key」。审计的 `entrypoint` 记为 `kanban`。状态变更与 `kanban_card_moves` 记录在同一个事务里提交，card 记录写失败时整体回滚（`TestMoveCardRollsBackTheStatusWhenTheCardRecordFails` 用 `actor_type` 超长触发插入失败来验证）。
- WIP 只观测不拒绝：`current_wip` 按列的 `statuses`（缺省用 `status_key`）计数，超过 `wip_limit` 置 `wip_exceeded`，但移动不会因超限失败——与参考实现一致。
- 排序是 base62 字节序字符串：`midpoint` 走位取中点，头插/尾插退化到 `decrement`/`increment`；长度超过 64 或没有空档时整项目两趟重排（临时 `~` 前缀避免唯一约束冲突）后重算一次。`expected_revision` 是 CAS 守卫，冲突返回 409。
- 列的 `statuses` 以 Python `json.dumps` 的写法落库（逗号后带空格），两端读回逐字一致。
- 列与泳道按 `sort_order` 排序；`sort_order` 并列时参考实现没有次级键（`lazy="selectin"` 关系没有 `order_by`），Go 也不加次级键，两端都退回到物理顺序。
- 看板指标分 `days` 参数只做范围校验（1..365），参考实现并不按窗口过滤，Go 保持一致。
- 迭代生命周期：只有 `planning` 能开始（否则 409「只有规划中的迭代可以开始」），同项目已有 `active` 时 409「该项目已有进行中的迭代」；只有 `active` 能完成。完成时把不属 `done` 分类的成员行清掉（`backlog`）或改挂到下一个迭代（`next_sprint`，目标必须是同项目的 planning/active，已存在同一事项则丢弃旧行），再写当日快照，全部在一个事务里（`sprintsCompleteHook` 供回滚测试注入失败）。
- 一个事项最多同时属于一个 planning/active 迭代：同迭代重复加入 422「该事项已在迭代中」，跨 planning/active 迭代加入 409「该事项已在进行中的迭代中」；完成历史里的旧成员行不参与该判定。
- 快照由 scheduler 生成（S10），本切片只消费：`sprint_snapshots.snapshot_items` 为 NULL 表示旧版汇总快照，报表据此给出"部分历史快照没有事项明细"而不是补造数据；没有快照时返回"尚无每日快照，无法生成历史趋势。"。快照里的 `story_points` 按 Python `json.dumps` 写（`6.0` 而非 `6`），两端读回逐字一致。
- 报表权限用 `projects.view`（参考实现的 `sprint_reports` 路由如此），不是 `sprints.view`。
- `GET /work-items/board`：`view=auto` 取最新的进行中迭代，否则用待办池；待办池排除 `done`/`closed` 以及已排入 planning/active 迭代的事项；列优先用项目启用的看板列，没有配置时回落到 todo/in_progress/in_review/done 四桶，未映射的启用状态单列在 `unmapped_statuses`。
- `GET /permissions/matrix` 的守卫：项目作用域要该项目 `settings.administer`，全局作用域（不带 `project_id`）要全局管理员。读请求不写库：没有 `role_permissions` 行的单元格在内存中按默认表合成，id 是 `uuid5(NAMESPACE_URL, "rdtools-permission:<scope>:<role>:<resource>:<action>")`（两端逐字节一致），时间戳固定为 1970-01-01，客户端据此可以走 upsert 落库。
- 校验失败的 422 由 `internal/api/validation.go` 统一输出 FastAPI 的 `{"detail":[{"type","loc","msg","input"}]}`；用例用 `ignore: ["msg","input","ctx"]` 只比较 `type` 与 `loc`。
- 密码策略只有一份：`internal/security/policy.go` 的 `ValidatePassword`。大写/小写按 ASCII `[A-Z]`/`[a-z]`（非 ASCII 字母不放行），数字按 Unicode Nd，与参考实现的 `[A-Z]`、`[a-z]`、`\d` 一致；违规按参考顺序返回，422 的 `detail` 是这些消息用「；」连接的字符串。
- 强制改密：`must_change_password` 的用户只放行 `/api/v1/auth/me` 与 `/api/v1/auth/password`，其余 403「必须先修改临时密码」。改密成功把 `must_change_password` 置 false 并 `auth_epoch+1`，因此旧 token 立刻失效，响应返回新 token。
- 建号的 `must_change_password` 缺省 true；显式 false 的账号登录后立即可用。建号与重置密码各写一条 `audit_logs`（`create_user`/`update_user`/`reset_user_password`，`entity_type='user'`），`changes` 与 `json.dumps` 的键序、分隔符逐字一致。
- 候选用户：`q` 同时匹配 username/email/full_name，按 `username` 升序分页（username 唯一，分页稳定）；排除现有成员与项目所有者；要 `projects.administer`，非成员与「角色没有该权限」两条 403 分开。
- 重复成员 409「该用户已是项目成员」，读回不产生第二行；`DELETE` 不存在的成员 404「成员不存在」。
- 通知可见性：列表返回 `recipient_id` 为自己或为 NULL（广播）的行，未读计数与「全部已读」只统计自己，标记他人的通知 404。广播行既不计未读也无法被 `read-all` 标记——这是参考实现的行为，Go 跟随，不在移植里改。
- 204 响应带 `Content-Type: application/json`，与参考实现一致（Starlette 对 JSONResponse 默认加该头）。
- 邮箱校验集中在 `internal/api/email.go`，用 `golang.org/x/net/idna` 复刻 Pydantic `EmailStr`（email-validator 2.3）的主路径：去掉首尾空白、本地部分逐字保留、域名经 UTS-46 规范化（小写、`xn--` 反解为 Unicode）、必须有“.”、顶层必须**以字母结尾**、拒绝 `arpa/invalid/local/localhost/onion/test` 及其子域。该函数有表驱动单测，语料另覆盖规范化、双点、无点、尾点、首连字符、保留域、数字 TLD、IP 域名、单字符 TLD 与 51 字符用户名。未对齐的剩余边界：引号本地部分与 display-name 形式；本地部分与总长度上限（实测该版本不限制，两边一致地不限制）；DNS 可投递性检查（两边都不做）。

## 已知差距（尚未移植，语料未覆盖）

S3 已实现创建/详情/字段更新/状态流转/可流转查询、写入校验、标签、跨项目迁移、审计行与组件模块。S4 已实现 RQL 解析与编译、全局/快速搜索、CSV 导出、保存过滤器。S5 已实现权限矩阵读写与统一守卫。以下仍未移植：

- 写路径附带副作用：watch 订阅、站内通知、提及、项目流事件（SSE）、自动化入队、sprint 附加信息；`target_repository_id` 只在非空时校验，未参与"值未变即不更新"的比较。
- 其余 `work-items` 端点：`ai-drafts`、`bulk`、`by-key`、`import`、`intake`、`links`、`specs`、`tree`、code-agent 运行。
- 搜索的 `wiki_page` 与 `comment` 实体（wiki 与评论按清单不移植）；AI 搜索端点 `/search/nl-query`、`/search/suggest-filters`、`/search/explain-results`（属 AI 切片）；语义/混合检索（依赖 embedding 服务）。

- 请求限流：Python 有令牌桶中间件，Go 尚未实现。
- 迭代未移植的部分：容量端点 `/sprints/projects/{id}/capacities`（S13 工时与容量）、AI 排期建议的读取与应用（`/sprints/{id}/schedule-suggestions`，属 AI 切片）、开始/完成时的站内通知与邮件；`metrics/sprints/{id}/prediction` 属 S12。
- 看板移动与排序未移植的副作用：项目流 SSE 事件、自动化入队、`ensure_default_board`（项目创建时自动建默认看板）。
- 原记录的两条删除缺陷已由 T16 在两端修复：删除看板时同事务删除 `kanban_card_moves`，删除迭代时同事务删除 `sprint_snapshots`；语料改回用带历史的种子覆盖 204 并读回历史行数为 0。
- 使用权限守卫但尚未移植的端点：`metrics` 的 `projects/{id}/anomalies`、`projects/{id}/delivery-prediction`、`sprints/{id}/prediction`（`authz.CanViewProject` 已就绪并有单测，端点属指标/AI 切片）。
- 参考实现的权限缺口已在本轮两端修正：矩阵读曾经只校验登录并顺手写 432 行默认值；现在项目矩阵要 `settings.administer`，全局矩阵要全局管理员，读请求不再落库。
- 权限端点与参考实现的已知差异：无（`PUT /permissions/{id}` 的 404 与 422 明细已由 T13 在两端对齐，语料覆盖）。少量端点级规则（跨字段一致性、日期先后）在 Go 里是 `value_error` 且 loc 只到 `["body"]`，与 Pydantic 的自定义校验器同类。
- 其他未移植模块：watch、outbox、MCP 工具、worker/scheduler、AI 与交付模块。
- S8 未移植的部分：`admin/users/agents`（受管 Agent 身份与 API Key 签发，前端零调用）、团队（`/teams`、`/teams/{id}` 及其成员，前端零调用；成员管理走 `/teams/projects/{id}/members`）、`GET /notifications/email-status`、`notification_preferences`（S9）。
- S8 尚未移植的出站行为：`POST /notifications/` 对 webhook/slack 渠道返回 501「该渠道类型的出站投递尚未移植（S9）」，不写通知行；参考实现会做受限 HTTP 投递。站内（in_app）与 email 分支行为一致（email 记 failed）。试点只做站内通知。这一偏离**未获长期差异批准**，属待 S9 补齐的未移植范围，不是已授权的设计差异。

## 已记录的 Python 参考实现缺陷（Go 未跟随）

- `PUT /work-items/{id}` 设置 `owner_id` 时，通知插入把 tz-aware 的 `sent_at` 写进 naive 列，返回 500。Go 正常写入，语料因此不覆盖"设置负责人成功"这条路径。
- `PUT /work-items/{id}` 跨项目迁移时，SQLAlchemy 先 flush `number` 再 flush `project_id`，新编号若与旧项目的现有编号相同就撞 `uq_work_item_project_number`，返回 500。Go 在一条 UPDATE 内同时改两列，语料用不冲突的目标编号覆盖成功路径。（T9 已修，现由回归测试覆盖冲突编号。）
- `PUT /filters/{id}` 只带 `rql`、不带 `conditions` 时曾把 `None` 写进 NOT NULL 列返回 500（T11 已修，语料用 `filters-update-rql-only` 覆盖）。
- 限流中间件曾把 `HTTPException(429)` 抛在 `BaseHTTPMiddleware` 里，实际返回 500（T11 已修）。差分仍给参考实现加 `RDTOOLS_DISABLE_RATE_LIMITING=1`：Go 没有限流，搜索语料会触发参考实现的 30 次/分上限。
- `GET /admin/users/` 对 `role` 不在 `UserRole` 枚举内的用户行返回 500（响应模型校验失败）：`users.role` 只是字符串列，用直接 SQL 写入任意的 `role`（例如 `user`）就会击中。Go 不受影响（不做枚举校验），S8 语料把种子用户的 `role` 改成 `developer` 以覆盖该端点。此缺陷已记录、未修复。

## 目录

```
cmd/server        入口与优雅退出
internal/config   RDTOOLS_* 环境变量解析（含 __ 嵌套命名）
internal/security 密码哈希与 JWT
internal/authz    角色与权限矩阵（唯一真相来源）
internal/store    PostgreSQL 查询
internal/api      HTTP 路由与响应序列化
```
