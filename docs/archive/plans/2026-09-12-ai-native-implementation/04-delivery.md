# 交付证据、审批、PR 与 CI

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

返回 [实施计划总览](README.md)。本清单共 18 项，全部为待实施；执行前阅读总览中的提交规则与验证标记。

编号表达归属，实际顺序由依赖决定。例如 T01 是身份接入基础，需要提前于 R03；不能把文件顺序当作依赖顺序。

<a id="P01"></a>

### P01 生成完整且稳定的变更快照

- [x] **状态：已提交。**
- **直接依赖：** [R04](03-execution.md#R04)。
- **修改范围：** backend/app/ai/agents/change_snapshot.py（新）；code_tools.py、review_diff.py；tests/test_change_snapshot.py（新）。
- **实施内容：** 以明确 base revision 捕获已提交/暂存/未暂存/新增文件，记录删除、重命名、二进制和无法展示内容；生成规范化文件清单、内容摘要及目标 tree；不只读取 git diff HEAD 的片段。
- **验收条件：** 新增文件进入快照；编码 Agent 已提交的变更仍被捕获；同内容同摘要；超限/二进制明确标记，不报告完整审查；路径逃逸拒绝。
- **原子提交与兼容边界：** 先在一个采集入口使用；保留展示用截断文本，但摘要基于完整内容。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(evidence): capture complete repository change snapshots`。

<a id="P02"></a>

### P02 持久化交付产物及归属

- [x] **状态：已提交。**
- **直接依赖：** [P01](04-delivery.md#P01)、[R02](03-execution.md#R02)。
- **修改范围：** backend/app/models/delivery_artifact.py（新）；app/delivery/artifacts.py（新）；Alembic 新迁移；产物测试。
- **实施内容：** 保存 artifact_id、project/work_item/run/attempt、来源快照、base/head 或 target_tree、hash、大小和存储引用；使用现有持久卷内受控路径；只读读取与授权关联。
- **验收条件：** 应用重启后可读取同一字节内容；跨项目读取拒绝；重复同摘要可复用但不丢来源；工作区清理不删除仍被审批引用的快照。
- **原子提交与兼容边界：** 新增独立产物目录，不先引入对象存储；历史文本 diff 保留但标缺完整快照。
- **验证：** `BE` + `M`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(evidence): persist scoped delivery artifacts`。

<a id="P03"></a>

### P03 记录本地验证执行的可信结果

- [ ] **状态：待实施。**
- **直接依赖：** [P02](04-delivery.md#P02)、[R22](03-execution.md#R22)。
- **修改范围：** backend/app/ai/agents/code_tools.py；app/delivery/verification.py（新）；必要验证记录模型/迁移；验证测试。
- **实施内容：** 把实际 run_tests 的命令配置 ID、退出码、开始/结束时间、工具/环境标识、基线/目标快照和日志摘要写为验证记录；命令来自受控项目配置，模型文本只作说明。
- **验收条件：** 测试未运行/超时/失败与通过明确区分；新提交不能复用旧快照结果；伪造 observation 不产生通过证据；日志大小受限。
- **原子提交与兼容边界：** 保留 run_tests 工具；此证据仅表示本地验证，不能替代远端 required checks。
- **验证：** `BE` + `M` + `EXEC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(evidence): persist actual test execution results`。

<a id="P04"></a>

### P04 独立审查使用同一完整快照

- [x] **状态：已提交。**
- **直接依赖：** [P02](04-delivery.md#P02)。
- **修改范围：** backend/app/ai/agents/review_diff.py、findings.py、runtime.py；审查测试。
- **实施内容：** 独立审查只消费已持久化快照和审查规则；记录 covered_files、omitted_files、review status 和提示词/模型版本；大变更按明确预算分段；模型失败/解析失败用结构化状态。
- **验收条件：** 新增文件不会因未暂存被漏审；超预算显示 partial；解析失败不等于零问题；Findings 引用可回到对应快照。
- **原子提交与兼容边界：** 保留人工最终判断；不自动把 info fallback 当审查通过。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(review): bind findings to complete change snapshots`。

<a id="P05"></a>

### P05 让 PR 审批绑定具体产物与目标

- [ ] **状态：待实施。**
- **直接依赖：** [P02](04-delivery.md#P02)、[P03](04-delivery.md#P03)、[P04](04-delivery.md#P04)、[R12](03-execution.md#R12)。
- **修改范围：** backend/app/approvals/{schemas,service,router}.py；models/approval.py；ai/agents/service.py；必要迁移；审批测试。
- **实施内容：** 新增 payload schema version，保存操作、仓库、目标分支、artifact/hash、task/context revision、Findings 和验证引用；提交审批时原子保存；决定仅允许具备项目权限的人类身份。
- **验收条件：** 缺目标/快照不能进入新 PR 审批；agent 不能作为最终批准者；用户看到的引用可读且同项目；决定与恢复 job 原子。
- **原子提交与兼容边界：** 旧审批走明确 legacy 解析分支；缺证据的旧 PR 只能保持 local_only，不能升级为远端发布许可。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(approvals): authorize a specific reviewed delivery artifact`。

<a id="P06"></a>

### P06 恢复时复核批准内容并构造准确提交

- [ ] **状态：待实施。**
- **直接依赖：** [P05](04-delivery.md#P05)、[R01](03-execution.md#R01)。
- **修改范围：** backend/app/approvals/resume.py；ai/agents/open_pr.py；app/delivery/publication.py（新）；批准内容漂移测试。
- **实施内容：** 核对批准的仓库/分支/事项版本和完整快照；从批准产物构造提交或验证当前 tree 完全一致；禁止恢复时 git add -A 把新增未审内容带入；真实 Git 失败返回 typed error。
- **验收条件：** 批准后改文件/新增文件/换仓库都会停止发布并标需重新审阅；提交 tree 与批准 hash 对应；空变更不会伪造 PR 成功。
- **原子提交与兼容边界：** 在远端 Adapter 接入前仍仅生成 local_only 结果；此阶段不推送。
- **验证：** `BE` + `EXEC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `fix(approvals): execute only the approved change content`。

<a id="P07"></a>

### P07 增加远端发布操作回执

- [ ] **状态：待实施。**
- **直接依赖：** [R08](03-execution.md#R08)、[P05](04-delivery.md#P05)。
- **修改范围：** backend/app/models/publication_operation.py（新）；delivery/publication.py；Alembic 新迁移；回执测试。
- **实施内容：** 持久化 operation_id、approval/artifact、provider/repo/base_branch/head_branch、commit、PR URL/number 和 pending/pushed/created/unknown/failed；以批准对象和目标约束唯一操作。
- **验收条件：** 相同批准不生成第二个发布意图；请求超时可保存 unknown；旧 worker 不能覆盖新回执；回执不存令牌明文。
- **原子提交与兼容边界：** 只有新增 schema 与内部存储；尚不对远端写入。
- **验证：** `BE` + `M` + `PG`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery): persist idempotent publication receipts`。

<a id="P08"></a>

### P08 接入 GitHub 凭据解析与只读预检

- [ ] **状态：待实施。**
- **直接依赖：** [P07](04-delivery.md#P07)、[A04](01-foundation.md#A04)。
- **修改范围：** backend/app/delivery/github.py（新）；core/config.py；集成配置；tests/test_github_publication.py（新）。
- **实施内容：** 首个托管平台按 GitHub 规划：服务器解析 credential_ref，只读验证仓库、目标分支和必要权限；HTTP 通过现有 outbound_http 限制；错误脱敏；编码容器拿不到发布凭据。
- **验收条件：** 无凭据/权限不足/错误仓库给可操作错误；预检不 push/创建 PR；跨项目 credential_ref 不可复用；测试使用 HTTP 替身。
- **原子提交与兼容边界：** 若真实团队使用 GitLab，仅替换 P08–P10 的平台实现与真实验收，P05/P07 的批准和回执协议不变。
- **验证：** `BE` + `OPS`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(github): preflight publication with scoped credentials`。

<a id="P09"></a>

### P09 推送批准提交并保存推送结果

- [ ] **状态：待实施。**
- **直接依赖：** [P06](04-delivery.md#P06)、[P07](04-delivery.md#P07)、[P08](04-delivery.md#P08)、[R09](03-execution.md#R09)。
- **修改范围：** backend/app/delivery/{github,publication}.py；推送测试。
- **实施内容：** 用稳定 operation_id 生成目标分支；仅发布已核对的 commit；先检查远端分支现状，匹配则复用，不匹配则拒绝；禁止无条件 force push；结果写回执。
- **验收条件：** 重复运行不产生新分支；冲突分支不覆盖；来源仓库默认分支不被改动；未知网络结果进入查询核对。
- **原子提交与兼容边界：** 只增加推送阶段，主 open_pr 路径尚未启用；固定请求超时与重试范围。
- **验证：** `BE` + `EXEC`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(github): push approved commits idempotently`。

<a id="P10"></a>

### P10 创建或找回同一远端 PR

- [ ] **状态：待实施。**
- **直接依赖：** [P09](04-delivery.md#P09)。
- **修改范围：** backend/app/delivery/{github,publication}.py；GitHub Adapter 测试。
- **实施内容：** 按 head/base/operation 标识查询已有 PR，再创建；持久化 PR number/URL、remote head；HTTP 超时后先核对，不直接再建；归档/拒绝等终态可解释。
- **验收条件：** 重复请求只有一个 PR；创建成功但客户端断线后可找回；远端冲突不当成功；返回 URL 对应当前批准提交。
- **原子提交与兼容边界：** 不自动合并 PR 或触发生产部署；锁定实际使用的平台接口契约。
- **验证：** `BE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(github): create or reconcile pull requests`。

<a id="P11"></a>

### P11 将 open_pr 接到持久发布流程

- [ ] **状态：待实施。**
- **直接依赖：** [P10](04-delivery.md#P10)、[R12](03-execution.md#R12)、[R13](03-execution.md#R13)、[R23](03-execution.md#R23)。
- **修改范围：** backend/app/ai/agents/open_pr.py；approvals/resume.py；execution/worker.py；AgentRunResponse；相关测试。
- **实施内容：** 审批后的 job 驱动 preflight→commit→push→PR create/reconcile；每阶段写回执；只有确认远端 PR 才返回 remote_created；保留 local_only 模式供未配置项目使用。
- **验收条件：** 成功运行能读到 PR URL、commit、operation_id；失败/unknown 与 approved 分开；不重复模型推理；本地提交不再被误报为远端成功。
- **原子提交与兼容边界：** 按项目开关灰度启用；缺发布配置时明确 local_only，不能静默假成功。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(agent): publish approved changes through durable PR operations`。

<a id="P12"></a>

### P12 验证并持久化 Git/CI Webhook 投递

- [x] **状态：已完成。**
- **直接依赖：** [A14](01-foundation.md#A14)、[R08](03-execution.md#R08)。
- **修改范围：** backend/app/integrations/{router,service}.py；git_integration/router.py；ci_integration/router.py；投递记录模型/迁移；webhook 测试。
- **实施内容：** 按集成配置验证签名及事件来源；以 provider+integration+delivery_id 去重，保存已验证载荷并同事务入处理队列；从集成解析项目，忽略载荷自行宣称的权限范围。
- **验收条件：** 重复投递只处理一次；伪造签名拒绝；提交后 worker 重启仍可处理；不同集成相同 delivery_id 不冲突；无签名的旧配置不被当作可用于放行的可信证据。
- **原子提交与兼容边界：** 保留旧 token URL 入口用于既有信息展示；项目启用发布证据门禁时必须采用验证过的事件源。
- **验证：** `BE` + `M` + `PG` + `API`；`uv run pytest tests/test_webhook_delivery.py tests/test_integrations_api.py`（5 项测试全部通过，校验 token 严格鉴权、delivery_id 唯一约束入库与幂等防重）。
- **建议提交：** `fix(webhooks): verify and deduplicate delivery events`。

<a id="P13"></a>

### P13 将 CI 检查关联到确切提交

- [ ] **状态：待实施。**
- **直接依赖：** [P11](04-delivery.md#P11)、[P12](04-delivery.md#P12)。
- **修改范围：** backend/app/ci_integration/{schemas,service}.py；delivery/verification.py；CI 证据模型/迁移；CI 测试。
- **实施内容：** 保存 repository、head SHA、workflow/check ID、attempt、状态、required checks 配置版本和来源；乱序处理按同 check/attempt 的权威终态更新；按批准 head 聚合。
- **验收条件：** 旧 SHA 通过不能让新 SHA 通过；重复/乱序不倒退终态；缺 required check 是 pending/missing；不相关仓库事件不关联当前事项。
- **原子提交与兼容边界：** 保留已有构建通知和指标接口；不会仅因收到 success 文本把事项置 done。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(ci): bind verified checks to exact delivery revisions`。

<a id="P14"></a>

### P14 提供事项交付证据聚合接口

- [ ] **状态：待实施。**
- **直接依赖：** [P02](04-delivery.md#P02)、[P03](04-delivery.md#P03)、[P04](04-delivery.md#P04)、[P05](04-delivery.md#P05)、[P13](04-delivery.md#P13)、[R07](03-execution.md#R07)。
- **修改范围：** backend/app/delivery/{router,queries,schemas}.py（新）；traceability/router.py；main.py；证据 API 测试。
- **实施内容：** 返回事项验收条目→产物→本地测试/CI→Findings→审批→PR 的可见关联；分别表示 missing/pending/passed/failed/stale/partial；返回来源链接和版本。
- **验收条件：** 项目权限覆盖全部关联对象；历史失败不覆盖新版通过；旧证据保留但不会混进当前验收；未运行与失败不混淆。
- **原子提交与兼容边界：** 先新增聚合视图；原需求追踪矩阵保留并增链接，不迁移全部历史数据。
- **验证：** `BE` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery): aggregate versioned evidence for work items`。

<a id="P15"></a>

### P15 在事项与审批页展示证据包

- [ ] **状态：待实施。**
- **直接依赖：** [P14](04-delivery.md#P14)、[R20](03-execution.md#R20)。
- **修改范围：** frontend/src/pages/{WorkItems,Approvals,Traceability}.tsx；frontend/src/features/delivery-evidence/（新）；api/client.ts；页面测试。
- **实施内容：** 展示当前版本、验收覆盖、测试/CI、未审文件、Findings 和 PR；审批前可查看确切批准对象；突出过期/部分/未知，支持回到源记录。
- **验收条件：** 不能把 local_only 显示成已开 PR；审查失败不显示零发现通过；版本漂移后审批按钮给明确重新准备入口；正常人工流程可继续。
- **原子提交与兼容边界：** 复用一份证据视图，保留独立页面路径；不在前端自行计算放行权限。
- **验证：** `FE`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery-ui): review artifacts checks and approvals together`。

<a id="P16"></a>

### P16 关联发布版本与交付证据

- [ ] **状态：待实施。**
- **直接依赖：** [P14](04-delivery.md#P14)。
- **修改范围：** backend/app/releases/{service,schemas,router}.py；models/release.py 或关联模型；Alembic 新迁移；发布测试。
- **实施内容：** 将发布关联到确切仓库提交/证据快照和事项；记录发布结果、验证人及回滚说明引用；人工无代码任务允许显式人工验证记录，不能伪造 CI。
- **验收条件：** 一个 release 可追踪对应 head 和事项；旧 release 证据未知可读；失败发布不标成功；每个新证据保持项目隔离。
- **原子提交与兼容边界：** 此步记录交付事实，不新增自动部署；生产执行继续使用既有权限与流程。
- **验证：** `BE` + `M` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(releases): link release records to delivery evidence`。

<a id="P17"></a>

### P17 增加按证据版本的人工验收

- [ ] **状态：待实施。**
- **直接依赖：** [P16](04-delivery.md#P16)、[A07](01-foundation.md#A07)。
- **修改范围：** backend/app/delivery/acceptance.py（新）；work_items/status.py；delivery/router.py；Releases.tsx、WorkItems.tsx；验收测试。
- **实施内容：** 增加显式 accept_delivery 用例：记录验收人、验收条目、目标 revision、证据快照与备注；同事务执行允许的状态流转；按项目策略要求必要验证；若允许例外须记录权限与原因。
- **验收条件：** 过期/失败证据不能被普通验收标通过；人工任务可采用明确人工证据；并发验收不覆盖新版本；未启用证据策略的旧项目行为保持。
- **原子提交与兼容边界：** 采用项目开关增量启用，不把所有 done 强制解释为代码已上线。
- **验证：** `BE` + `FE` + `PG` + `API`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `feat(delivery): accept work against reviewed evidence revisions`。

<a id="P18"></a>

### P18 验证 PR 发布与 CI 故障场景

- [ ] **状态：待实施。**
- **直接依赖：** [P11](04-delivery.md#P11)、[P13](04-delivery.md#P13)、[P17](04-delivery.md#P17)、[R25](03-execution.md#R25)。
- **修改范围：** backend/tests/delivery_integration/（新）；frontend/e2e/delivery.spec.ts（新）；验证记录。
- **实施内容：** 使用可控制响应的托管平台测试端和真实本地 Git 验证 push 成功后崩溃、PR 创建响应丢失、凭据撤销、重复审批、陈旧 CI、分支冲突及批准内容漂移。
- **验收条件：** 每种场景都只产生一个可解释发布结果；不覆盖他人分支；旧证据不放行；界面和数据库对失败状态一致。
- **原子提交与兼容边界：** 这是系统契约和故障测试；真实托管账号的端到端验收单列 O03。
- **验证：** `BE` + `PG` + `EXEC` + `E2E`；同时执行本任务修改范围中的定向测试。标记含义和命令见总览。
- **建议提交：** `test(delivery): verify idempotent PR and CI evidence flows`。


