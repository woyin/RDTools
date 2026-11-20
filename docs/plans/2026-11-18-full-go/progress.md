# 当前实施进度与证据

状态：全量迁移进行中；最终无 Python 条件尚未满足。模型 GPT-6.1-Sol，thinking low。禁止提交推送。

## 当前定向验证

以下 go test 均从 backend-go 执行，RDTOOLS_TEST_DATABASE_URL 指向自建55439隔离PostgreSQL；凭据不入文档。开发期由 Alembic 建表，不能作为最终无 Python 启动证据。

| 命令 | 退出码 | 结果/限制 |
|---|---|---|
| go test ./internal/api -run '^TestListActivities$' -count=1 | 0 | 0.693s；排序、实体过滤、空数组、分页；完整权限/错误体等效待补 |
| go test ./internal/api -run '^TestListFeatures$' -count=1 | 0 | 0.454s；鉴权、14开关默认与开启 |
| go test ./internal/config | 0 | 0.268s；含TestFeatureSettings布尔值和拒非法值 |
| go test ./internal/api -run '^TestAuditLogs$' -count=1 | 0 | 0.651s；admin权限、过滤、日期范围、详情/404、非法参数；日期完整Pydantic格式/错误体待差分 |
| go test ./internal/api -run '^TestNotificationPreferences$' -count=1 | 0 | 0.463s；5端点旅程、默认值、更新/清空/空更新不改时间、他人创建拒绝、删除404；跨用户修改删除及错误体待补 |
| go build ./... | 0 | 通知偏好移植后通过；后续仅改无操作更新时间及测试 |
| go vet ./internal/api ./internal/store ./internal/config | 0 | 审计模块完成时通过；通知偏好新增后尚未重跑 |

## 清单与DAG

- http-mounted.json：真实导入 app.main 读取 app.routes，537个方法路径项（含自动文档/HEAD与健康）。
- http-inventory.json / coverage-matrix.md：方法路径逐项映射，匹配只标behavior_pending，缺失标missing；Go schedule subtree显式展开，实际路由分派待核准。
- module-dependencies.json / module-owners.md：79模块组、514文件的import图与路径；source-dag.json / source-dag.md合并循环依赖后54分量、4层，最大循环组26模块。
- runtime-inventory.json / .md：148文件，103个MCP工具和87个迁移revision及父版本。
- 清点器为开发期Python工具，不进入最终镜像或默认CI。

## 已确认迁移转换难点

PG方言下 Alembic upgrade head --sql 退出1。20260713_0016_add_fk_indexes.py:30 调用 sa.inspect(bind)，离线MockConnection无inspection。日志 /tmp/full-go-historical-up.log，部分输出 /tmp/full-go-historical-up.sql，后者不完整且不得作为迁移发布物。必须逐版本移植条件分支，不能以拼接离线SQL声称87版本等效。降级有数据拒绝护栏需保留，不能强制清空。

## 并行限制

agents.start通知偏好任务被Fabric拒绝：spent $11.290611 / $10.000000。未创建子任务，未提高上限；通知偏好改由当前会话实际完成。无需用户再次批准常规实现，当前会话继续。

## 本轮集成与实际差分

- 首批真实差分R1：39例、10处差异，日志 `/tmp/full-go-wave1-parity.log`。修正共享422 formatter以匹配Python主入口去除input；UUID短值消息、日期短值错误、创建偏好enabled=null的bool_type，以及204内容类型。
- R2：39例、diffs:0、退出0，日志 `/tmp/full-go-wave1-parity-r2.log`。语料 `backend/scripts/parity/corpus/full_go_wave1.json`。只忽略创建ID和时间等易变字段，不忽略detail。
- activities外部用户403、通知偏好跨用户修改删除403已补PG回归并通过。原删除成员测试仍为项目owner，改用另一真实用户，未修改业务权限。
- time_logs已注册主路由。`TestTimeLogsPG` 真库通过（退出0，0.524s），覆盖读写、汇总、viewer限制、nonmember可见性、他人记录与管理员；子任务owner_id=NULL夹具违反NOT NULL，已改为另一真实owner并确保清理顺序。
- `go test ./internal/migrate ./cmd/migrate -count=1 -v` 真库退出0（0.578s），0040往返/receipt/evidence/feedback拒降、互斥、0016-0020路径全部PASS，无skip。该历史时间点引擎/图/CLI及9版本已实现，当时剩余78版本、不能空库head；最新87/87状态见下节。
- 已在原Pi会话接续：迁移其余版本task `d0ce0025-429d-4f14-8581-bf7f21cc2529`；业务子任务转comments task `5e149d17-6d4e-4918-8fec-ae1b450c82e0`。模型仍固定GPT-6.1-Sol low，主会话继续server唯一owner。
- 工时记录已加入差分，R3为61例/3差异；修正204内容类型、date错误与float_type后R5为61例diffs0。

## 后续集成（最新状态）

- R8：93例diffs0；R9：105例diffs0，日志`/tmp/full-go-wave1-parity-r9.log`。覆盖portfolio、comments与project recent/run replay；comments比较watch、通知、activity读回。
- teams：新增8端点，TestTeamCRUDPG真库通过；独立27例差分diffs0，`/tmp/full-go-teams-parity-r1.log`。
- retired requirements/issues：按真实源码保留16个410端点；尾斜杠不重定向改写已测；37例diffs0，`/tmp/full-go-retired-parity-r1.log`。
- TestProjectEventsPG、TestRunEventReplayPG真库通过：游标优先级/legacy cursor/未提交不可见/SSE权限/大整数。Redis提示尚未接入。
- emailoutbox 5项PG race首跑SQL42P08，修status参数显式text后全部PASS。TestServerEmailLifecyclePG实际构建并运行Go API，子进程PATH为空，发邮件落库/ready/优雅停止通过（1.495s）；这不是完整无Python容器验收。
- `go test ./internal/api ./internal/store ./internal/config -count=1`真库通过（API2.145s/store1.121s/config0.269s），这是当时源码证据，后续新模块另有定向测试。
- custom_fields已接入；4项PG tests PASS（0.957s）。Python值端点缺事项权限及跨项目检查，Go予以修正，完整差分需将该已知缺陷作为显式例外，不掩盖差异。
- 迁移owner交付87/87，真实空schema到head、无数据head/base/head、含旧数据连续升级及CLI路径通过。主会话继承其原路径测试，不重复无变化测试。新增最终schema对照R1发现5差异（两处原因），修版本PK名及event_sequence默认表达式后R2 PASS；115关系、1311列、419约束、476索引一致，触发器/函数/enum/序列/视图两端计数均为0，即两端均不存在，不代表复杂对象行为经过测试；日志`/tmp/full-go-schema-parity-r2.log`。
- Go cmd/admin实现create-admin，TestCreateAdminPG用Go迁移创建私有完整schema后校验hash/身份/重复username或email；通过（1.445s）。项目直接依赖x/term v0.47.0，复用原有传递版本，未升级其他既有依赖。
- 当前子任务：projects21缺失端点（保留既有ai-features），scheduler/维护任务；均原Pi会话续跑，固定模型low。
- 全量迁移尚未完成：MCP、执行worker、其余业务、默认Docker/compose/CI/运维切换和完整无Python旅程仍是硬条件。

## 最新补充验证

- custom_fields R1 24例仅204内容类型差异，修后R2 24例diffs0，`/tmp/full-go-custom-fields-parity-r2.log`；这批不包含已明示的Python权限漏洞等效例外。
- watches/votes：10端点已接入。TestInteractionsPG与TestCommentsPG真库同时通过；提取共用实体项目解析以避免两模块权限漂移。独立37例差分0，`/tmp/full-go-interactions-parity-r1.log`。
- git-integration事项links：TestWorkItemGitLinksPG真库通过，含排序、provider、outsider403、projectless空数组；首次测试清理因projectless记录脱离harness项目删除失败，已增加恢复project_id的清理，不改业务。
- projects任务1200秒到期，保留八源码/测试文件，纯测试/编译与4项PG测试全部通过（0.772s）；主路由接入，whole mux与sprint dispatch通过。原Pi会话接续核对准确交付，不重写覆盖；coding-agent启动写端点仍缺。
- scheduler owner交付意图和3维护处理器，其6项PG通过证据继承；AIautomation执行明确缺失，文件删除与事务限制要求继续修。原会话现实现execution worker底座，任务16f01dea-bc61-4e9d-8180-d0e1e673f1f1。
- 鉴权新增TestAccessTokenRejectsMissingVersion先红后绿；Go原来把无ver签名令牌当ver=0，现拒绝缺失版本，匹配Python访问身份合同，防止后续MFA pending令牌混用。security包通过。
- cmd/core-journey已写纯Go空库迁移/bootstrap/API核心旅程，但尚未运行；构建遇worker分区临时`scheduled_maintenance_sweep.go:115`变量声明错误，已通知owner，未覆盖它的文件。

