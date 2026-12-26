# 企业安全与运维配置（E21–E28）

面向部署与运维的配置、迁移、升级注意和验收限制。功能使用说明见[编码简报与治理观测](coding-governance.md)。

## 迁移

| 迁移 | 内容 |
| --- | --- |
| `20261224_0047` | `project_templates` 增加 `process_config`、`gate_config`、`role_config`；新建 `process_templates`、`team_norms`、`ai_effort_inputs`（工时 CHECK 0<小时≤1000）、`anomaly_thresholds`、`metric_anomalies`（项目+去重键唯一）、`oauth_login_states`；`process_stages` 增加 `gate_role`；`projects` 增加 `ai_benefit_hourly_rate_usd`（CHECK 为空或≥0）与 `organization_id`；`users` 增加 `organization_id`；种子 4 条系统项目模板与 4 条系统流程模板，并写入内置阶段门禁角色 |
| `20261224_0048` | 将 `automation_rules.trigger` 的 CHECK 约束扩展为 10 个值，新增 `pilot_schedule` 与 `sprint_closed` |
| `20261224_0049` | 新建 `scim_group_mappings`（`organization_id`、`team_id` 全局唯一、`external_id` 同组织唯一、`provisioned_by` admin/scim）；`team_members` 增加 `provisioned_by`（默认 `manual`，CHECK manual/scim）与 `provisioned_group_id`（FK `ON DELETE SET NULL`） |
| `20261225_0050` | `users` 增加 `scim_external_id`（部分唯一索引 `uq_users_scim_external_id`），把 SCIM 供给的 `externalId` 与 OAuth/OIDC 登录绑定 `users.external_id` 分列；仅把有证据的 SCIM `externalId` 从登录列迁出（见下文「身份共存」） |

回滚守卫：0047 在存在组织归属用户或项目、人工投入、异常、阈值、团队规范、自定义流程模板或未过期登录状态时拒绝降级；0048 降级前锁表，若存在试点定时或迭代关闭规则则拒绝恢复旧约束；0049 降级前锁表，存在任一组映射或 SCIM 来源成员行时拒绝降级；0050 降级前锁表，若任一账号同时持有登录绑定与 `scim_external_id`，或某账号的 `scim_external_id` 与他人 `external_id` 冲突，则拒绝降级。

升级顺序：依次应用 0047 → 0048 → 0049 → 0050，且应用代码与迁移同步发布。代码先于 0048 落地时，创建 `pilot_schedule`/`sprint_closed` 规则会触发约束错误；代码先于 0049 落地时 SCIM 组创建与映射管理不可用；代码先于 0050 落地时 SCIM 读写仍落旧 `external_id` 列，会与 OIDC 绑定互相覆盖。

## AI 定价与本地 .env 加载

- `RDTOOLS_AI__PRICING`：JSON 数组 `[{"model","input_per_m","output_per_m"}]`（USD/百万 token），显式规则按完整模型名精确匹配并优先于内置目录；未知字段、缺/重复模型或非正/非有限费率启动报错（错误只含下标/字段名，不含值）。未配置时未知模型保持 unknown，不按 0 计；仅设 `monthly_budget_usd` 的请求以 429 `ai_budget_requires_known_pricing` 拒绝。`GET /api/v1/ai/status` 新增 `pricing_known`、`pricing_source`、`budget_policy`（含拒绝码提示）。
- `RDTOOLS_CONFIG__DOTENV_PATH`：仅显式设置时才读取该本地 `.env`；`production` 环境拒绝，`RDTOOLS_DOTENV_DISABLED=1` 可强制关闭；进程环境非空值优先，不做 shell 展开。
- `RDTOOLS_AI__CPA_ENV_ENABLED=1`：允许 openai 提供方回退读取 `CPA_BASE_URL`/`CPA_API_KEY`/`CPA_MODELS`（优先级 canonical `RDTOOLS_AI__PROVIDERS__OPENAI__*` > `RDTOOLS_AI__OPENAI__*` > `CPA_*`）；`CPA_MODELS` 含多个模型时报错并要求用 `RDTOOLS_AI__OPENAI__MODEL` 指定。

## OIDC 单点登录

| 环境变量 | 说明 |
| --- | --- |
| `RDTOOLS_AUTH__OIDC_CLIENT_ID` / `..._CLIENT_SECRET` | 客户端凭据 |
| `RDTOOLS_AUTH__OIDC_ISSUER` | 签发者，启用后必填并与令牌 `iss` 严格比较 |
| `RDTOOLS_AUTH__OIDC_AUTHORIZE_URL` / `..._TOKEN_URL` / `..._JWKS_URL` / `..._PROFILE_URL` | 授权、换码、公钥与用户信息地址 |
| `RDTOOLS_AUTH__OIDC_REDIRECT_URI` | 回调地址，默认 `http://localhost:8000/api/v1/auth/oauth/oidc/callback` |
| `RDTOOLS_AUTH__OIDC_SCOPES` | 默认 `openid email profile` |
| `RDTOOLS_AUTH__OIDC_ORGANIZATION_ID` | 新建 OIDC 账号归属的组织 UUID |
| `RDTOOLS_AUTH__OIDC_COOKIE_SECURE` | 强制 state cookie 加 Secure；TLS 或反代 `X-Forwarded-Proto: https` 时也会自动加 |
| `RDTOOLS_AUTH__OIDC_ALLOW_LOCAL_IDP` | 默认 false；仅本地 E2E 身份源夹具（`E2E_OIDC_IDP=1`）开启，允许 OIDC 出站访问回环地址，生产保持关闭 |

命名注意：只有 `AUTH` 后是双下划线，`OIDC` 后是单下划线（如 `RDTOOLS_AUTH__OIDC_ISSUER`）。写成 `RDTOOLS_AUTH__OIDC__*` 不会被读取；未配置时登录端点返回 501 而非启动报错，验收必须以登录端点实际行为为准。

接口：`GET /api/v1/auth/oidc/login` 返回授权地址（state 只写 HttpOnly cookie，不出现在响应体）；`GET` 或 `POST /api/v1/auth/oauth/oidc/callback` 完成换码与登录。未配置时两者返回 501。

浏览器会话：浏览器导航（`Sec-Fetch-Mode: navigate`、`Sec-Fetch-Dest: document` 或 `Accept: text/html`）的 `GET` 回调成功时不在响应体返回令牌，而是 `303` 重定向到固定同源 `/login#oidc_handoff=<一次性交接码>`（片段不进访问日志与 Referer，目标是常量，无开放重定向）。前端 `/login` 挂载时读取片段并立即清除，再 `POST /api/v1/auth/oidc/handoff`（请求体 `{"code": "..."}`）换取同款 JWT 会话并写入本地登录态。交接码只存 SHA-256 哈希、60 秒有效、原子一次性消费，重放/未知/过期 401；程序客户端（非浏览器导航）仍收到 JSON 令牌响应。

安全校验：state 只存哈希并一次性原子消费，重放、过期或未知均 401；PKCE 使用 S256；nonce 常量时间比较；公钥按 `kid` 选取并缓存 5 分钟，只接受 RS256/384/512 与 ES256/384/512，拒绝 `none` 与全部 HS 系列；校验 `iss`、`aud`、`exp`/`nbf`（60 秒偏移）与 `nonce`。要求 `sub`、`email` 与 `email_verified=true`，否则 403 且不建号。账号按 `provider:issuer|sub` 绑定，只按绑定复用；邮箱已存在但绑定不同返回 409，不按邮箱自动接管。被停用用户 403。出站请求走现有外部 HTTP 策略，拒绝本地与私有网络。

升级注意：旧版写入的 `external_id` 为 `provider:randomhex`，与新绑定键不匹配，存量 OAuth/OIDC 账号升级后首次登录会得到 409，需账号持有人显式重绑，系统不自动迁移。登录绑定只存放在 `users.external_id`，重绑只替换该列，不改写 `users.scim_external_id`（SCIM `externalId`），两者分列与迁移规则见下文「身份共存」。重绑走两步证明：已登录账户先 `POST /api/v1/auth/oauth/rebind/preview` 只读预览，再 `POST /api/v1/auth/oauth/rebind/confirmations` 签发一次性、10 分钟有效的确认码（只返回一次，库中只存 SHA-256 哈希，同账号旧码作废）；随后新身份完成完整 OIDC 授权码登录，并在回调经短时 HttpOnly Cookie `rdtools_oidc_rebind`（同浏览器自动携带，读完即清除）或 POST 表单体字段 `rebind_code`（程序化/跨设备）提交确认码（query 参数中的 `rebind_code` 被忽略，避免泄漏到日志与 Referer），校验受信任 issuer|sub 与邮箱一致后替换 `external_id`、`auth_epoch+1`（旧 JWT 立即 401）、删除未消费交接码并写审计 `oauth.rebind`。管理员不能直接改 `external_id`，也不能为他人代签（`body.user_id` 不生效）；仅凭邮箱或管理员身份不能接管账号。Microsoft 与 GitHub 登录未加 state 与 `email_verified` 校验，但已改用稳定主体绑定并禁止邮箱复用。同一新身份并发首次登录的约束冲突仍按数据库错误返回，未映射为 409。

已知限制：浏览器回调失败（state 重放或过期、nonce 失败、未验证邮箱、用户停用）仍返回 JSON 401/403/502，不跳转登录页错误提示；真实企业 IdP 的证书与端点未验收，浏览器路径仅由本地回环身份源夹具（`E2E_OIDC_IDP=1`）覆盖。

## SCIM 组织同步

| 环境变量 | 说明 |
| --- | --- |
| `RDTOOLS_SCIM__ENABLED` | 关闭时全部 SCIM 路径返回 404，并忽略任何令牌 |
| `RDTOOLS_SCIM__TOKEN` | 服务令牌，启用时必填 |
| `RDTOOLS_SCIM__TOKEN_PREVIOUS` | 轮换期旧令牌，必须与主令牌不同 |
| `RDTOOLS_SCIM__ORGANIZATION_ID` | 限定同步组织 UUID，新用户归属该组织 |

接口位于 `/api/v1/scim/v2` 前缀下（实际路径为 `/api/v1/scim/v2/`）：ServiceProviderConfig、Users 列表与创建、Users/{id} 读取/修改/删除、Groups 列表/读取/创建/修改/删除。仅接受 SCIM 服务令牌，管理员 JWT 与缺失或错误令牌均返回 401；令牌比较为常量时间。列表支持 `userName eq` 与 `externalId eq` 过滤和分页（每页最多 200）。

停用语义：`active=false`（修改、删除或更新时给出）会置用户停用、递增鉴权纪元使旧令牌立即失效、移除项目成员关系，并写审计。更新按用户名幂等，同一用户名重复创建返回同一用户；跨组织同名冲突返回 409 且不改动原记录。配置了组织时读取、修改、删除都限定在该组织，跨组织返回 404。

注意：未配置 `RDTOOLS_SCIM__ORGANIZATION_ID` 时，对已归属组织的用户更新返回 409（更严格），且 strict 组织的用户对全局令牌不可读、不可停用、不可删除（404/409，列表过滤为 0 条），只有非 strict 组织与无组织账号可被操作；需要管理 strict 组织用户时把令牌限定到组织编号。本部署的 Groups 仅映射已有团队，不创建或删除团队。

SCIM Groups：团队以 `id`=团队 UUID、`externalId`=显式映射 `external_id`（未映射遗留团队回退为 `teams.key`）、`displayName`=映射显示名（缺省团队名）映射为组，成员来自 `team_members`。归属以 `scim_group_mappings`（组织限定显式映射）为权威来源，优先于组合推导；未映射的遗留团队仍按组合推导（`organization_portfolios` 绑定与引用该组合的项目组织）。限定组织令牌只见归属恰为该组织的团队，未限定令牌只见归属 ≤1 且不含 strict 组织的团队，跨组织/无主/多组织歧义一律 404。未限定令牌只可写无主团队，组织归属团队只读（409）。

组创建（`POST /api/v1/scim/v2/Groups`）：仅限组织限定令牌（`RDTOOLS_SCIM__ORGANIZATION_ID`），未限定令牌 403；`externalId`、`displayName` 必填（空值 400）；同组织同 `externalId` 重复投递幂等返回既有组（200，已映射到人工团队则 409）；新建团队 + 显式映射（`provisioned_by=scim`）+ SCIM 来源成员（`provisioned_by=scim`、角色固定 `member`），返回 201 与 `Location`，并发由 advisory lock 与唯一约束保证只建一个。成员须为同组织启用用户：用户不存在 404、已停用 422、跨组织 409。

组删除（`DELETE /api/v1/scim/v2/Groups/{id}`）：仅删除 SCIM 创建且干净的组，成功 204 并写审计 `scim.group.delete`；人工团队/管理员映射团队（409）、含人工成员或被人工改角色（409）、被 `project_teams`/`work_items`/`team_norms`/`metrics_daily`/`workflow_transitions` 引用（409）一律拒绝，不级联删除业务数据。

组更新（PATCH）：仅支持 `replace displayName`（同步 `teams.name` 与映射 `display_name`）与 `add`/`remove members`，拒绝整表替换成员；成员必须是同组织启用用户且角色固定 `member`；移除仅删除 `provisioned_by='scim'`、`role='member'` 且属于本组映射的成员行，人工授权/被提权成员返回 409 保留。

显式组映射（仅平台管理员 JWT，`requireAdmin`）：`GET /api/v1/enterprise/scim/group-mappings`（可带 `organization_id` 过滤）、`POST /api/v1/enterprise/scim/group-mappings`（`organization_id`/`team_id`/`external_id` 必填，`display_name` 缺省取团队名；组织或团队不存在 404，团队已有映射或同组织 `external_id` 重复 409；`provisioned_by=admin`）、`DELETE /api/v1/enterprise/scim/group-mappings/{mapping_id}`（只删映射、保留团队，原 SCIM 成员行转回 `manual`）。均写 human 审计 `scim.group.mapping.create`/`.delete`。管理员界面入口：`/enterprise` 页「SCIM 组映射」面板（`SCIMGroupMappingsPanel`）。SCIM 令牌永远不能调用映射管理接口。

## 身份共存（SCIM externalId 与 OIDC 登录绑定）

- 分列：`users.external_id`（UNIQUE）只存 OAuth/OIDC 登录绑定 `provider:issuer|sub`；`users.scim_external_id`（部分唯一索引 `uq_users_scim_external_id`）只存 SCIM 供给的 `externalId`。SCIM 的读取、创建/更新、停用/启用、删除、`externalId eq` 过滤、同步日志与审计只使用 `scim_external_id`；OIDC 登录、首次建号与 P07 重绑只写 `external_id`。两者互不覆盖，SCIM 响应、过滤与审计不会出现登录绑定（`oidc:...`）。
- 冲突与隔离：SCIM `externalId` 与另一账号的 `scim_external_id` 重复返回 409 且两个账号均不被改动；组织限定令牌跨组织读取/过滤/改写/停用分别返回 404/空列表/409/404。
- 共存顺序：先 SCIM 供给再 P07 重绑，或先 OIDC 建号再 SCIM 供给，两个标识都保留；SCIM 停用、删除会递增 `auth_epoch`、移除项目成员并保留两个标识，重新启用后 OIDC 登录仍解析同一账号。
- 0050 回填规则（升级）：只把能证明是 SCIM `externalId` 的值迁到 `scim_external_id`——证据为 `scim.user.provision` 审计的 `external_id` 或成功的 `scim_sync_logs` upsert 记录；排除 `oidc:`/`github:`/`microsoft:` 形态、全局重复值以及与其他账号 `external_id` 冲突的值。迁移不改动登录绑定；若该值原先占用 `external_id` 则清空登录列（值已移到 `scim_external_id`）。无证据、重复或歧义的值保留在 `external_id` 不动，升级后这些账号的 SCIM `externalId` 回读为空，需人工核对，或等 IdP 重新投递 `externalId` 时写入 `scim_external_id`。
- 回滚/恢复（0050 降级）：满足守卫后，`scim_external_id` 合并回 `external_id`（仅当 `external_id` 为空，`coalesce(external_id, scim_external_id)`），再删索引与列；降级到 0049 后两个标识重新共用唯一列，升级前应确认没有账号同时持有两者。

## 组织隔离运维

隔离模式为 `strict` 或 `portfolio_logical`。strict 下跨组织访问统一返回 404 或从列表消失，覆盖项目、事项、指标与预测、追溯矩阵、FinOps 与人工投入、报告与草稿、AI 搜索与草稿、共享上下文、组合风险、团队规范以及 MCP 治理资源。未归属组织（空值）的用户与项目在 strict 下按 fail-closed 不可见。组合绑定不回填项目组织。

回填：系统不自动迁移存量数据。存量无组织用户与项目由平台管理员通过 `POST /api/v1/enterprise/organizations/backfill` 显式回填 `users.organization_id` / `projects.organization_id`：每项必须给出 `kind`(user|project)、`id`、`organization_id` 与声明当前值的 `expected_organization_id`（null 表示未归属），不按邮箱域名/团队/组合推断归属。省略 `apply` 或 `apply=false` 为 dry-run 预览（返回 digest 与逐项 action/counts，不写任何行）；`apply=true` 必须回传与预览一致的 `confirm` 摘要，目标组织含 strict 模式时还需 `acknowledge_strict=true`。任一项原值冲突整批 409 且事务回滚；成功时单事务写 users/projects 与 `organization.backfill` 审计，重复 apply 幂等（applied=0、不新增审计）。存量无 `project_teams` 关联的项目级团队规范不再参与解析，需补关联或清理。

语义提醒：只要库中存在任一 strict 组织，`portfolio_logical` 组织的成员即被收敛到本组织（看不到其它组织或未归属组织的项目、事项、搜索、指标、追溯、FinOps 与共享上下文），未归属组织的用户保持 fail-closed；全部 strict 组织解除后自动恢复旧的不过滤语义（已有测试固定）。strict 组织内团队规范的读取未限制为团队成员；团队增删改与成员管理、流程模板列表读取仍无严格组织过滤。

## 审计与权限

审计动作：登录成功、登录失败（区分未知用户、凭据错误、已停用、非本地账号）、多因素挑战、OAuth 绑定、权限矩阵变更、组织创建、组合绑定、隔离模式切换、SCIM 建号与停用启用。服务端动作的操作者类型记为 service。

限制：审计日志接口按动作完整值精确匹配，不支持前缀。响应包含操作者类型 `actor_type`（人工操作为 `human`，服务端动作为 `service`），前端在存在该字段时显示「操作者类型」列；审计列表客户端请求 `/api/v1/audit-logs/` 尾斜杠路径，不再经过 301。权限资源共 21 项，`ai_finops` 无默认授权且项目所有者无捷径。

## 执行隔离配置

`RDTOOLS_CODE_AGENT__SANDBOX` 取 `local`（默认，独立 worktree 克隆并移除 origin）或 `docker`（`--rm --network none`，内存默认 2g、进程数默认 256、默认使用宿主 uid:gid，可由 `RDTOOLS_CODE_AGENT__SANDBOX_IMAGE`、`_MEMORY`、`_PIDS_LIMIT`、`_USER` 覆盖）。docker 模式未配置镜像时拒绝执行。未获远程发布授权的运行不触达外部代码托管。

沙箱 Docker 细节（Colima / Docker Desktop 等非默认 socket）：
- `DOCKER_HOST` 仅透传受信任的本地 `unix://` 绝对路径（如 `unix:///Users/<you>/.colima/default/docker.sock`）；`tcp://`、`ssh://`、`http(s)://`、`fd://` 与相对路径一律拒绝，`DOCKER_CONTEXT` 不透传。docker 子进程只继承白名单环境（PATH/HOME/TMPDIR/DOCKER_HOST 等），不继承模型提供方密钥。
- 镜像引用与命令做注入校验：拒绝 `--privileged`、额外 `-v`/`--mount`、`--cap-add`、`--pid=host` 等参数注入；护栏断言容器参数不含 `docker.sock`。
- workspace 必须位于 Docker VM 共享目录：Colima 默认仅共享 `$HOME`，`$TMPDIR`（`/var/folders/...`）内的工作目录无法挂载（Permission denied）。生产须把 workspace 放在共享目录下，或由部署侧另行配置共享目录；系统不扩大挂载面。
- 验证：`SANDBOX_LOG=/tmp/sandbox.log deploy/sandbox/verify-docker-sandbox.sh`（构建桩镜像、单元护栏、真实执行路径、可挂载性、网络隔离与非 root 断言）。真实 Docker 集成测试：`cd backend-go && SANDBOX_TEST_IMAGE=<镜像> go test -tags sandboxdocker -run 'TestRealDocker(SandboxExecutionPath|WorkspaceMountability)' -count=1`。
- 商业编码 CLI（codex/claude/pi/opencode）在空 HOME、断网、无密钥下仅版本输出可用，不能完成真实模型任务；需在镜像内提供凭据且授予外部访问策略才可实际运行。

## 备份与恢复

`scripts/pilot-backup-drill.sh` 在隔离回环库上演练：合成数据 → `pg_dump` → 恢复到**另一个**空库 → 逐表行数与内容哈希比对 + 业务不变量比对。

安全契约（写入前全部强制）：必须 `RDPDB_DRILL_ALLOW=1`；两个库名均以 `rdtools_drill_` 开头且互不相同；任何 PG URL 必须指向回环地址；恢复库非空时需 `RDPDB_DRILL_RESET_RESTORE=1`；不创建/删除 Docker 卷、不触碰生产主机。

```sh
set -a; . /tmp/rdp.env; set +a
RDPDB_DRILL_ALLOW=1 \
RDPDB_SRC_CONTAINER=rdpdb-pg17-src RDPDB_SRC_DB=rdtools_drill_src \
RDPDB_RESTORE_CONTAINER=rdpdb-pg17-restore RDPDB_RESTORE_DB=rdtools_drill_restore \
RDPDB_SRC_PASSWORD="$RDPDB_PG_SRC_PASSWORD" RDPDB_RESTORE_PASSWORD="$RDPDB_PG_RESTORE_PASSWORD" \
RDPDB_DRILL_RESET_RESTORE=1 \
scripts/pilot-backup-drill.sh
```

备份恢复覆盖全部业务表（当前 135 张，含 `users.external_id` 与 `users.scim_external_id` 两列）；演练以逐表内容哈希与 17 项业务不变量比对，不修改源库。恢复旧备份后若迁移头低于 `20261225_0050`，需重跑升级迁移并复核「身份共存」的回填与守卫结论。

生产发布前必须另做一次真实备份与回滚演练并留存证据（当前无生产目标，属硬缺项）。

## 自动化触发条件

`automation_rules.trigger` 允许 10 个值（迁移 0048）：`status_changed`、`test_failed`、`approval_decided`、`release_ready`、`manual`、`work_item_created`、`work_item_updated`、`weekly_schedule`、`pilot_schedule`、`sprint_closed`。界面仅支持创建、启停与模拟，不支持编辑已有规则。降级到 0047 前若存在 `pilot_schedule`/`sprint_closed` 规则会被拒绝。

## 权限

| 能力 | 权限要求 |
| --- | --- |
| 组织创建、组合绑定、隔离模式切换 | 平台管理员（`requireAdmin`） |
| 组织归属回填 `POST /api/v1/enterprise/organizations/backfill` | 平台管理员；默认 dry-run，apply 需 `confirm=digest`，strict 组织需 `acknowledge_strict=true` |
| SCIM 组映射 `GET/POST/DELETE /api/v1/enterprise/scim/group-mappings*` | 平台管理员 JWT；SCIM 令牌不可调用 |
| OAuth 重绑预览 `POST /api/v1/auth/oauth/rebind/preview` | 已登录用户本人；管理员可预览他人（`user_id`），非管理员跨账户 403 |
| OAuth 重绑确认码 `POST /api/v1/auth/oauth/rebind/confirmations` | 已登录用户本人；确认码始终绑定当前登录账户，管理员不能代签（`body.user_id` 无效） |
| SCIM 2.0 `/api/v1/scim/v2/*` | 仅 SCIM 服务令牌（`RDTOOLS_SCIM__TOKEN` 或轮换 `TOKEN_PREVIOUS`）；管理员 JWT 401 |
| SCIM 组创建 | 仅组织限定令牌（`RDTOOLS_SCIM__ORGANIZATION_ID`），未限定 403 |
| AI 状态/定价与预算 | `GET /api/v1/ai/status` 含 `pricing_known`/`pricing_source`/`budget_policy` |
| 前端入口 | `/enterprise`（组织回填 + SCIM 组映射，非管理员仅显示守卫说明）；`/account`（OAuth 重绑面板） |

## 试点验收命令

前置：`set -a; . /tmp/rdp.env; set +a; unset RDTOOLS_DATABASE__URL`（否则 `RDTOOLS_DATABASE__URL` 会覆盖 `cmd/migrate` 的 `DATABASE_URL` 导致 `go test ./...` 失败，属环境碰撞非代码缺陷）。

```sh
cd backend-go
go build ./... && go vet ./... && go run ./cmd/codecheck
go test ./internal/migrate ./cmd/migrate -count=1
go test ./internal/api -run 'TestOrgBackfillPG|TestOAuthRebind|TestSCIM|TestOpenAPI|TestRDPJoinIntegrationRoutesMounted|TestRDPFinalJoin' -count=1
go test ./internal/store -run 'TestOrgBackfill|TestValidRebindSubject|TestOAuthRebindReasons|TestNormalizeRebindEmail' -count=1
cd ../frontend && npm run generate:api-types && npm run typecheck && npm run build
cd .. && ./scripts/verify-ai-pricing.sh
./scripts/pilot-acceptance.sh              # 离线合成验收（external_calls=0）
./scripts/pilot-local-smoke.sh             # 真实 cmd/server + 临时库 + 回环 stub
RDPDB_DRILL_ALLOW=1 ... scripts/pilot-backup-drill.sh
deploy/sandbox/verify-docker-sandbox.sh    # 真实 docker 沙箱
```

外部未接入项（真实企业 IdP、SCIM 客户端、模型提供方、GitHub、生产目标与生产备份演练）不属本地验收范围。

## CI 与浏览器验收

- `ci.yml` 的 e2e job 分 3 片（`e2e-shard.mjs 3`）：`e2e/pilot-p06-p07.spec.ts` 在 shard 1，`e2e/oidc-browser-login.spec.ts` 在 shard 3（每片各自启动独立的一次性 schema）。单身份 IdP 夹具（`oidc-e2e@example.test`）在同一 schema 内不能被两个用例同时占用，因此本机把两个 spec 放在同一次 Playwright 调用里运行会触发 skip 守卫（非失败）；P06/P07 的完整浏览器验收需在全新 schema 单独运行 pilot spec。
- e2e job 设置 `E2E_OIDC_IDP=1` 启动本地身份源夹具，若 runner 无 `psql` 则安装 `postgresql-client` 并断言 `psql "$E2E_DATABASE_URL" -tAc 'select 1'`；shard 1 额外解析 Playwright JSON 报告，断言 pilot spec 恰好 3 条且全部 `passed`、无 `skipped`（避免缺 psql/夹具时静默跳过仍绿）。`CI` 环境下夹具前置不满足会直接报错而不是 skip。
- frontend job 运行 `npm run generate:api-types` 后 `git diff --exit-code src/api/generated/schema.d.ts`，OpenAPI 与生成类型必须同步；go-static 运行 `go vet ./...` 与 `go run ./cmd/codecheck`；`sandbox-docker` job 以 `-tags sandboxdocker` 跑真实 Docker 沙箱测试（离线桩镜像，无数据库/密钥/外网/发布）。
- `scripts/**` 与文档在 `paths-ignore` 内且 ci.yml 无对应步骤：备份演练、验收与定价脚本的绿灯只能由本机复演，CI 不背书。
- 推非 `main`/`master` 分支 + `workflow_dispatch ci.yml --ref <分支>` 不触发镜像发布与 CD；推/派发 master 会经 `container-images` 的 `workflow_run` 发布镜像并调用 `cd.yml`。

## 验收限制与遗留

| 项 | 状态 |
| --- | --- |
| 真实 IdP、SCIM 客户端、GitHub、编码 CLI、Docker 镜像与真实 AI 提供方 | 未验收，仅以本地模拟身份源、假 GitHub、可执行 CLI 桩与假 docker 验证 |
| 浏览器端到端 | 33 个 Playwright spec 分 3 片运行；P06 回填与 P07 重绑/拒绝路径由真实 Chromium + 本地 IdP 夹具在独立 schema 验收（CI 断言不跳过）；`/processes` 与 `/traceability` 默认受模块开关关闭，CI 只验证「模块未启用」门禁与后端 API，完整 UI 路径需在环境开启 `RDTOOLS_FEATURES__PROCESSES/TRACEABILITY` |
| SCIM externalId 与 OIDC 绑定共存 | 已由 0050 分列并覆盖共存回归（先 SCIM 后换绑、先 OIDC 后 SCIM、冲突 409、跨组织隔离、停用/删除保留双标识）；无证据/重复的旧值不自动迁移，需人工核对 |
| OIDC 浏览器回调建立前端会话 | 已闭环（一次性 fragment 交接码 + `POST /api/v1/auth/oidc/handoff`）；CI E2E 以 `E2E_OIDC_IDP=1` 启动本地身份源夹具覆盖，真实企业 IdP 仍未验收 |
| 审计前缀过滤 | 未支持（按动作完整值精确匹配）；操作者类型字段与尾斜杠 301 已修 |
| 制品下载地址 | 恒为空，无下载路由；仅合法 PR 地址渲染链接 |
| 异常 `ai_status` | 恒为不可用，未接真实模型；阈值按类型校验字段名与数值范围（越界或未知字段 422 且零写入）；无手动触发入口，E2E 确认/忽略夹具需在一次性 schema 直插 |
| 自动化规则 | 界面仅支持创建、启停与模拟，不支持编辑已有规则 |
| 人工投入表单 | 不提供事项、迭代、人员选择器 |
| 脱敏 | 模式匹配不穷尽自定义格式；步骤自由文本中的用量数字不隐藏 |
| 页面路由门禁 | `/enterprise`、`/system-health`、`/audit-logs`、`/process-templates` 仅菜单按管理员隐藏，直达由后端 403 拦截 |
