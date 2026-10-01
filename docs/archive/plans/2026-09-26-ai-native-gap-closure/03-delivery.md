# 证据、批准与真实交付

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

基线与通用规则见 [README](README.md)，差距编号见 [分析](00-gap-analysis.md)。本组 13 项；AN-D01、AN-D02、AN-D03、AN-D04、AN-D06、AN-D07 已 verified，其余 7 项待实施。
每张卡是一项原子行为；`（新）` 为计划新增文件。目录范围只允许修改实现本行为所需文件，不代表整目录重构。
所有 BE/API/M/FE 等标记的命令及配套要求见 [验证说明](verification.md)。

| 任务 | 优先级 | 直接依赖 | 单一提交结果 |
|---|---|---|---|
| [AN-D01](#an-d01) | P0 | [AN-F04](01-foundation-execution.md#an-f04)、[AN-R05](01-foundation-execution.md#an-r05) | 固化完整且有可信来源的交付快照 |
| [AN-D02](#an-d02) | P0 | [AN-D01](03-delivery.md#an-d01) | 让审查完成度和覆盖范围真实可判定 |
| [AN-D03](#an-d03) | P0 | [AN-I05](02-intent-specs.md#an-i05)、[AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-R03](01-foundation-execution.md#an-r03) | 审批绑定精确产物与动作 |
| [AN-D04](#an-d04) | P0 | [AN-F04](01-foundation-execution.md#an-f04)、[AN-D01](03-delivery.md#an-d01) | 建立外部发布意图与结果账本 |
| [AN-D05](#an-d05) | P1 | [AN-D03](03-delivery.md#an-d03)、[AN-D04](03-delivery.md#an-d04)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-C04](05-economics.md#an-c04) | 将已批准快照发布为真实 GitHub PR |
| [AN-D06](#an-d06) | P0 | [AN-R02](01-foundation-execution.md#an-r02)、[AN-R03](01-foundation-execution.md#an-r03) | Webhook 接收与处理分离并可恢复 |
| [AN-D07](#an-d07) | P0 | [AN-D01](03-delivery.md#an-d01)、[AN-D04](03-delivery.md#an-d04)、[AN-D06](03-delivery.md#an-d06) | 按精确版本聚合必需 CI 检查 |
| [AN-D08](#an-d08) | P1 | [AN-F04](01-foundation-execution.md#an-f04)、[AN-R11](01-foundation-execution.md#an-r11)、[AN-D01](03-delivery.md#an-d01)、[AN-D06](03-delivery.md#an-d06) | 以持久领域事件推动运行中的事项 |
| [AN-D09](#an-d09) | P1 | [AN-D04](03-delivery.md#an-d04)、[AN-D06](03-delivery.md#an-d06)、[AN-D07](03-delivery.md#an-d07)、[AN-D05](03-delivery.md#an-d05) | 记录权威合并和部署事实 |
| [AN-D10](#an-d10) | P0 | [AN-I06](02-intent-specs.md#an-i06)、[AN-D03](03-delivery.md#an-d03)、[AN-D07](03-delivery.md#an-d07)、[AN-D08](03-delivery.md#an-d08)、[AN-D09](03-delivery.md#an-d09) | 按验收政策判定事项完成 |
| [AN-D11](#an-d11) | P1 | [AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-D03](03-delivery.md#an-d03)、[AN-D07](03-delivery.md#an-d07)、[AN-D10](03-delivery.md#an-d10) | 聚合一个可追溯的审阅决策对象 |
| [AN-D12](#an-d12) | P1 | [AN-F02](01-foundation-execution.md#an-f02)、[AN-D11](03-delivery.md#an-d11)、[AN-R12](01-foundation-execution.md#an-r12) | 在审批页完成证据审阅与版本化决定 |
| [AN-D13](#an-d13) | P2 | [AN-D05](03-delivery.md#an-d05)、[AN-D07](03-delivery.md#an-d07)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04)、[AN-R06](01-foundation-execution.md#an-r06) | 对同一 PR 执行有界 CI 修复 |

<a id="an-d01"></a>

## AN-D01 固化完整且有可信来源的交付快照

- **优先级/差距**：P0；G05。状态：`verified`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)、[AN-R05](01-foundation-execution.md#an-r05)。
- **建议提交**：`feat(delivery): persist trusted versioned artifact receipts`。
- **修改范围**：`backend/app/delivery/artifacts.py`；`backend/app/code_agent/service.py`；`backend/app/core/config.py`；`backend/app/models/delivery_artifact.py`；`backend/mcp_server/tools/delivery_tools.py`；`backend/alembic/versions/20260928_0004_delivery_artifact_receipts.py`；对应 CodeAgent、MCP、SQLite、PostgreSQL 回归测试；`backend/config.yaml`；`backend/pyproject.toml`；`compose.yaml`。
- **实现与兼容**：CodeAgent 在运行进入 completed 前保存完整 `ChangeSnapshot` manifest，并重新校验发起人当前权限；记录 `trusted_runner`、事项/run/attempt/repository/input_version 和目标树摘要。MCP 回传保持 `self_reported` 与 `pending_review`，test_summary 只作为声明，不生成 passed。用 `created_by + operation_id` 唯一约束和规范化请求摘要支持同键重放、拒绝异内容；持久目录显式配置并由 backend/worker 共用卷承载。内容以 SHA-256 寻址，唯一临时文件原子发布，写后同步目录；读取时重新校验摘要与字节数。
- **验收**：1）同键同内容返回同回执，异内容拒绝；2）跨项目/仓库/run 输入不匹配拒绝；3）并发相同 bytes 不覆盖临时文件或丢产物；4）MCP test_summary 不自动成为可信 passed；5）重启后能读取完整内容及原摘要。
- **验证**：`RDTOOLS_TEST_POSTGRES_URL=<隔离 test 数据库> pytest -q -m ai_native_delivery`：11 passed；包含 PostgreSQL 并发同键提交和独立 Python 进程重启后读取原始字节/SHA。CodeAgent/change snapshot/MCP/产物/迁移 SQLite 定向集合：43 passed；PostgreSQL 空库 `upgrade head` 与 `alembic check`：1 passed。全量 Ruff、Pyright（0 errors/0 warnings）、Compose 配置解析和 `git diff --check` 通过。
- **提交**：`94a07f2d5cf70f2faef6e8085817cf51fa6c6f89 feat(delivery): persist trusted versioned artifact receipts`。
- **边界**：这是自动化与隔离 PostgreSQL 验收；尚未在部署环境做真实容器滚动重启、实际 provider 可信结果签发或 LIVE 交付。
- **回退/停用**：停新接收入口，保留历史内容与源信任标签；不删除审计产物。

<a id="an-d02"></a>

## AN-D02 让审查完成度和覆盖范围真实可判定

- **优先级/差距**：P0；G05。状态：`verified`。
- **直接依赖**：[AN-D01](03-delivery.md#an-d01)。
- **建议提交**：`fix(review): gate decisions on actual snapshot coverage`。
- **修改范围**：`backend/app/ai/agents/review_diff.py`；`backend/app/ai/agents/adversarial_reviewer.py`；`backend/app/ai/agents/findings.py`；`backend/app/ai/agents/runtime.py`；`backend/app/models/agent_run.py`；`backend/app/execution/checkpoints.py`；`backend/app/approvals/service.py`；`backend/app/approvals/schemas.py`；`backend/tests/test_ai_native_review_gate.py`；审批页及其 API 类型/测试。
- **实现与兼容**：保留已接入的独立审查，把静态扫描合入同一审查用例；返回状态、实际 covered/omitted、内容寻址 snapshot_id、findings。当前有界策略只向模型提交第一段，剩余文件明确记入 omitted 并标为 partial。严格解析区分显式 findings=[] 与空/缺字段/畸形输出；provider 或静态扫描失败均为 incomplete。硬编码密钥作为 `source=static` 的 error finding 阻塞建议。`open_pr` 始终要求人工审批；阻塞 finding 或不完整审查的例外批准需要单独填写原因，并保存在决策说明中。修复了普通 Agent 路径中 `drive_coding_agent` 在事务 savepoint 内提交导致工具结果丢失的问题。审批 UI 展示状态、覆盖和例外原因。
- **验收**：1）多段只审第一段时不声明全覆盖；2）Provider 超时/空文本/无 findings 字段为 incomplete；3）硬编码密钥在实际 open_pr 前审查路径产生阻塞结果；4）不存在自动批准旁路，人工例外必须单独留理由。
- **验证**：`ai_native_review` 连续两次各 **7 passed**；审查/运行时/审批/API 定向回归 **130 passed**；CodeAgent/checkpoint/审批集合 **66 passed**；`ai_native_i05` 连续两次各 **14 passed、1 skipped**（当前未设置 PostgreSQL URL；此前显式 PostgreSQL 验收见实施记录）。前端全量 Vitest **138 passed / 25 files**；审批页测试 **17 passed**；frontend lint/typecheck、OpenAPI 类型生成、全量 Ruff、Pyright（0 errors/0 warnings）和 `git diff --check` 通过。
- **提交**：`035cf22 fix(review): gate decisions on actual snapshot coverage`。
- **边界**：测试使用确定性模拟 Provider 验证真实 Agent/CodeAgent/open_pr/审批 API 路径；没有调用 `.env` 真实模型或做生产 LIVE 验收。之前 `.env` 真实模型请求记录为上游 500/503，质量保持未评估。
- **回退/停用**：模型审查不可用时转人工复核并显式 incomplete，不将失败当 clean。

<a id="an-d03"></a>

## AN-D03 审批绑定精确产物与动作

- **优先级/差距**：P0；G05。状态：`verified`。
- **直接依赖**：[AN-I05](02-intent-specs.md#an-i05)、[AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-R03](01-foundation-execution.md#an-r03)。
- **建议提交**：`feat(approvals): bind authorization to exact delivery inputs`。
- **修改范围**：`backend/app/approvals/manifest.py`（新）；`backend/app/approvals/{schemas.py,service.py,resume.py}`；`backend/app/ai/agents/{service.py,code_tools.py,open_pr.py}`；`backend/app/models/approval.py`；`backend/alembic/versions/20260928_0005_approval_action_manifest.py`；相关后端/PG 测试、`backend/pyproject.toml`、审批页面与生成 API 类型。
- **实现与兼容**：新建版本化规范审批清单并保存规范化 SHA-256，绑定动作参数、目标项目/仓库/默认分支、冻结 input/context bundle、受信任交付产物、审查记录及工作区 Git tree。决策和恢复时验证清单摘要与当前状态；恢复在副作用前重验，`open_pr` 在本地提交前再验证文件树。受管审批不能由普通 CRUD 改为已批准；缺少有效清单的旧受管审批不允许决策或恢复。当前 `open_pr` 只在隔离工作区本地提交，清单明确 `remote_publish=false`，不会把旧批准扩大成远端发布权。
- **验收**：1）批准后改一个文件或目标分支，发布被拒；2）同内容重试仍可使用原适用批准；3）旧批准仅允许原有动作，不自动升级远端发布权限；4）相同审批只能有一个有效执行意图。
- **验证**：`ai_native_approval` 在隔离 PostgreSQL 上连续两次各 **15 passed**；审批清单/迁移/服务/API/E2E 定向集合 **79 passed**；PostgreSQL 审批 worker 与空库迁移集合 **8 passed**；前端审批页 **18 passed**，typecheck、lint、Ruff、Pyright（0 errors / 0 warnings / 0 informations）和 `git diff --check` 通过。全量后端结果及 SQLite 旧迁移限制见[实施记录](execution-log.md#an-d03-将批准绑定到精确动作与输入)。
- **回退/停用**：停新发布，保留批准对象；旧记录继续展示但不能当新批准使用。
- **提交**：`21511c9 feat(approvals): bind authorization to exact delivery inputs`。

<a id="an-d04"></a>

## AN-D04 建立外部发布意图与结果账本

- **优先级/差距**：P0；G06。状态：`verified`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)、[AN-D01](03-delivery.md#an-d01)。
- **建议提交**：`feat(delivery): model idempotent publication intents and receipts`。
- **修改范围**：`backend/app/models/delivery_publication.py（新）`；`backend/app/delivery/{publication.py,publication_schemas.py,router.py}（新）`；`backend/app/main.py`、`backend/app/models/__init__.py`；迁移 `20260928_0006_delivery_publication_intents.py`；publication fixtures、API/SQLite migration/PostgreSQL 并发测试、`backend/pyproject.toml` 和 PostgreSQL migration marker；生成的 OpenAPI TypeScript schema。
- **实现与兼容**：定义 publication intent/receipt：operation_id、repo、target、artifact、批准引用、稳定 branch/head、provider PR ID/URL、pending/succeeded/unknown/failed。按 actor+operation_id 幂等创建并对异内容返回 409；创建前重验 `open_pr` 审批动作、受信任产物 lineage、运行/仓库绑定和当前权限。只读 API 同时应用项目权限及 API-key project scope；worker service 使用带期限租约原子认领和 fencing token 写回结果。新表采用增量迁移，旧 local-only `open_pr` 结果保持原样，本提交不发送远端写请求。
- **验收**：1）同意图不重复插入，异内容 409；2）unknown 与 failed 区别明确且可对账；3）外部 idempotency marker 稳定可查；4）数据迁移独立可用、旧本地 open_pr 结果仍可读。
- **验证**：隔离 PostgreSQL 上 `pytest -m ai_native_publication` 连续复跑两次，各 **18 passed**，覆盖并发同键创建与单一 claim、错内容冲突、unknown/failed/succeeded 回执、权限/scope、稳定 marker 和空库迁移 + `alembic check`；审批、可信产物和发布联合回归 **44 passed**。新迁移独立 SQLite 升降级保留旧 local-only `agent_runs.answer`。Ruff、格式、Pyright（0 errors / 0 warnings / 0 informations）、OpenAPI 类型生成、前端 typecheck 与 `git diff --check` 通过。未调用真实 Provider 或执行远端写入。
- **边界**：账本只接受清单显式标记 `remote_publish=true` 的新审批；AN-D03 当前创建的 local-only 审批仍会被拒绝。如何创建新的远端发布批准及实际 Provider 写入留给 AN-D05，本项不把旧本地批准升级为远端权限。
- **回退/停用**：保持增量表与历史回执；关闭消费者即可回退。
- **提交**：`cf0c5a7 feat(delivery): model idempotent publication intents and receipts`。

<a id="an-d05"></a>

## AN-D05 将已批准快照发布为真实 GitHub PR

- **优先级/差距**：P1；G06。状态：`todo`。
- **直接依赖**：[AN-D03](03-delivery.md#an-d03)、[AN-D04](03-delivery.md#an-d04)、[AN-R05](01-foundation-execution.md#an-r05)、[AN-R09](01-foundation-execution.md#an-r09)、[AN-C04](05-economics.md#an-c04)。
- **建议提交**：`feat(delivery): publish approved snapshots as idempotent pull requests`。
- **修改范围**：`backend/app/ai/agents/open_pr.py`；`backend/app/delivery/publication.py`；`backend/app/delivery/providers/github.py（新）`；`backend/app/approvals/resume.py`；`backend/tests/test_github_publication.py（新）`。
- **实现与兼容**：受信发布进程依据批准快照构造提交、推稳定命名分支并建 PR，凭据不进入编码容器；执行前复核目标 tree/input/权限。超时先按稳定 marker+branch 回查再重试；冲突 ref 拒绝，禁止无条件 force push。实施时核实官方 API 与最小权限。
- **验收**：1）一次批准得到实际 provider PR URL/head；2）写成功但响应丢失，重试仍同一个 PR/分支；3）产物或目标漂移不 push；4）本地提交成功、远端未知/失败分别展示；5）旧 legacy 模式仍明确 local_only。
- **验证**：`BE`、`API`、`EXEC`；临时 Git remote 与假 provider 合同测试覆盖断连/幂等；真实 GitHub 测试仓库验收纳入 L01。
- **回退/停用**：关远端发布入口；已创建 PR 不自动关闭/重写，保留待对账回执。

<a id="an-d06"></a>

## AN-D06 Webhook 接收与处理分离并可恢复

- **优先级/差距**：P0；G06。状态：`verified`。
- **直接依赖**：[AN-R02](01-foundation-execution.md#an-r02)、[AN-R03](01-foundation-execution.md#an-r03)。
- **建议提交**：`feat(webhooks): persist verified deliveries before processing`。
- **修改范围**：`backend/app/delivery/webhooks.py`；`backend/app/models/delivery_webhook_event.py`；`backend/app/integrations/router.py`；`backend/app/integrations/service.py`；`backend/app/integrations/schemas.py`；`backend/app/execution/worker.py`；`backend/app/core/config.py`；`backend/alembic/versions/20260928_0003_delivery_webhook_inbox.py`；`compose.yaml`；`frontend/src/api/generated/schema.d.ts`；相关 BE/API/PG 回归测试。
- **实现与兼容**：验签/匹配已配置的 integration+repo 后，接收事务写入脱敏 payload/hash；inbox 行本身承载持久消费 job、租约和重试状态，避免收件表与 job 表双写。API 只确认 durable acceptance，独立 Compose worker 再调用既有 Git/CI/IM handler。事件正文最大 1 MiB，完成后保留 30 天并由 worker 清除；哈希和状态长期保留。状态区分 received/processing/processed/retryable/dead_letter；租约过期可恢复，失败指数退避至第 5 次后 dead-letter。唯一键并发重放只创建一条记录；同 ID 异 hash 返回 409 并记录脱敏告警。停用 `RDTOOLS_EXECUTION__WEBHOOK_PROCESSING_ENABLED` 只暂停消费者，保留 inbox。
- **验收**：1）两并发相同事件一次业务效果，无 500 唯一键泄漏；2）接收后崩溃仍可处理，处理失败可重试；3）伪签名/错仓库拒绝且不产生状态变更；4）正常接收路径在提供商时限内完成，不等待模型/CI长操作。
- **验证**：`BE`、`API`、`M`、`PG` 已通过。`ai_native_webhook` 13 passed、1 skipped；相关 webhook/Git/CI/API 集合 103 passed；临时 PostgreSQL 独立连接并发用例 1 passed，空库迁移升级与 `alembic check` 1 passed；SQLite 迁移往返、Compose 配置验证、OpenAPI 类型生成和 frontend typecheck 通过。生产部署与托管环境未验收，见 [执行记录](execution-log.md#2026-09-28-an-d06-webhook-inbox-and-consumer)；固定复跑：`cd backend && uv run --frozen pytest -m ai_native_webhook -q`。
- **回退/停用**：设置 `RDTOOLS_EXECUTION__WEBHOOK_PROCESSING_ENABLED=false` 暂停 inbox 消费；接收与保留照常工作，不能把未处理事件标为 processed。

<a id="an-d07"></a>

## AN-D07 按精确版本聚合必需 CI 检查

- **优先级/差距**：P0；G06。状态：`verified`。
- **直接依赖**：[AN-D01](03-delivery.md#an-d01)、[AN-D04](03-delivery.md#an-d04)、[AN-D06](03-delivery.md#an-d06)。
- **建议提交**：`feat(ci): verify required checks for exact delivery revisions`。
- **修改范围**：`backend/app/delivery/verification.py`；`backend/app/ci_integration/service.py`；`backend/app/ci_integration/schemas.py`；`backend/app/integrations/schemas.py`；`backend/app/models/delivery_check.py（新）`；`backend/alembic/versions/20260928_0007_delivery_check_attempts.py`；publication check API 和 OpenAPI 类型；SQLite/PostgreSQL/webhook/API 回归测试。
- **实现与兼容**：GitHub `workflow_run`/`check_run` webhook 归一化为 `repo + PR + head_sha + check identity + attempt` 并持久化状态、结论和时间；GitHub CI 集成的 `required_checks` 在创建/更新时验证，未配置时保持 unknown 且不能自动通过。全部必需项只在精确批准 SHA 的权威最新 attempt 均成功时为 verified。状态区分 missing/pending/failed/unknown/stale。授权读取 API 显示聚合；需要集成管理权限的 reconcile API 先查 GitHub 当前 PR head，再读 `filter=latest` checks，漏事件可回查；新 head 使已批准版本失效。只将当前受管 WorkItem 的必需检查失败映射到稳定 source_key Issue，并消解重复事件或成功恢复。
- **验收**：1）单个 success 不能覆盖其他 pending/failed 必需检查；2）旧 SHA、错 repo、乱序失败/成功不错误放行；3）重跑按权威当前 attempt 判定；4）受管 CI 失败关联当前 WorkItem，不再无出处制造重复 Issue。
- **验证**：隔离 PostgreSQL 的 `uv run --frozen pytest -m ai_native_ci -q` 连续两次各 **18 passed, 2888 deselected**；包括独立 session 重复收据与并发失败 Issue、webhook inbox→worker→API、GitHub 查询适配器、provider head 漂移和 migration upgrade/downgrade。CI/approval/lifecycle/webhook 定向集合 **14 passed**；全量 Ruff、改动文件格式检查、Pyright（0 errors/0 warnings/0 informations）、PostgreSQL `alembic check`、OpenAPI 类型生成和 frontend typecheck 通过。固定复跑：`cd backend && RDTOOLS_TEST_POSTGRES_URL=<隔离 test 数据库> uv run --frozen pytest -m ai_native_ci -q`。
- **提交**：`06c9102 feat(ci): verify required checks for exact delivery revisions`。
- **边界**：CI API 和接收入口以可重复测试及 mock GitHub HTTP 合同验收；没有访问真实 GitHub 仓库、调用 `.env` 模型或做生产 LIVE 验收。
- **回退/停用**：关闭自动通过判定，显示待核验；保留全部 check 历史。

<a id="an-d08"></a>

## AN-D08 以持久领域事件推动运行中的事项

- **优先级/差距**：P1；G07。状态：`todo`。
- **直接依赖**：[AN-F04](01-foundation-execution.md#an-f04)、[AN-R11](01-foundation-execution.md#an-r11)、[AN-D01](03-delivery.md#an-d01)、[AN-D06](03-delivery.md#an-d06)。
- **建议提交**：`feat(lifecycle): consume durable events for governed progress`。
- **修改范围**：`backend/app/models/delivery_event.py（新）`；`backend/app/work_items/lifecycle_engine.py`；`backend/app/ai/agents/service.py`；`backend/app/delivery/artifacts.py`；`backend/app/execution/worker.py`；`backend/alembic/versions/（新迁移）`。
- **实现与兼容**：生产用例同事务写 outbox：run_started、evidence_ready、approval_decided 等；consumer 按事件 ID/聚合版本去重并调用既有状态用例。当前提交只连接 in_progress/needs_validation 等中间态；ci_verified 不再直接到 done，等待 D10 的完成用例。
- **验收**：1）进程死在提交与通知之间不丢状态推进；2）乱序、重复和 CAS 冲突可重评估且不覆盖新版本；3）start 不能绕过受管 brief 确认；4）事件审计保留发起人/执行 actor/source，不冒充人工。
- **验证**：`BE`、`M`、`PG`；test_work_item_lifecycle.py；新增 API/MCP→outbox→worker 入口测试。
- **回退/停用**：停自动 consumer，人工工作流继续；未处理事件保留并可重放。

<a id="an-d09"></a>

## AN-D09 记录权威合并和部署事实

- **优先级/差距**：P1；G06、G07。状态：`todo`。
- **直接依赖**：[AN-D04](03-delivery.md#an-d04)、[AN-D06](03-delivery.md#an-d06)、[AN-D07](03-delivery.md#an-d07)、[AN-D05](03-delivery.md#an-d05)。
- **建议提交**：`feat(delivery): reconcile merge and deployment receipts`。
- **修改范围**：`backend/app/delivery/providers/github.py`；`backend/app/git_integration/service.py`；`backend/app/releases/service.py`；`backend/app/models/delivery_outcome.py（新）`；`backend/alembic/versions/（新迁移）`。
- **实现与兼容**：消费合并/发布或部署事件并必要时回查，关联 PR head、merge commit、发布环境、版本/tag/产物摘要与回执。处理 squash/rebase 后 SHA 的可证实映射；Release 记录存在只算计划，不能伪装已部署。先采集事实，不自动合并或部署。
- **验收**：1）PR 关闭未合并不算 merged；2）CI 成功但无部署事实不能标 released；3）重复/旧环境/旧 SHA 回执不能更新当前目标；4）回滚/部署失败有独立结果，不能覆盖为成功。
- **验证**：`BE`、`API`、`M`；新增 provider merge/deployment 合同测试；test_releases_api.py；真实回执验证见 L01。
- **回退/停用**：停止自动同步，保留手工登记但标 source=manual、待核验。

<a id="an-d10"></a>

## AN-D10 按验收政策判定事项完成

- **优先级/差距**：P0；G07。状态：`todo`。
- **直接依赖**：[AN-I06](02-intent-specs.md#an-i06)、[AN-D03](03-delivery.md#an-d03)、[AN-D07](03-delivery.md#an-d07)、[AN-D08](03-delivery.md#an-d08)、[AN-D09](03-delivery.md#an-d09)。
- **建议提交**：`feat(delivery): accept work only from complete current evidence`。
- **修改范围**：`backend/app/work_items/lifecycle_engine.py`；`backend/app/work_items/status.py`；`backend/app/delivery/acceptance.py（新）`；`backend/app/models/delivery_outcome.py`；`backend/tests/test_work_item_lifecycle.py`。
- **实现与兼容**：集中 evaluate_acceptance/accept_delivery：对固定输入/产物要求当前规则回执、完整审查、适用批准、全部必需 checks，以及该任务政策的 merged/deployed/manual 条件。输出 missing/blocked/stale 原因；同事务记录一次 acceptance receipt 与状态。
- **验收**：1）仅 ci_verified、空规约、未验证规则、self_reported 测试不得 done；2）非发布任务按明确 merge 政策完成，发布任务等待部署回执；3）新 head/规则使旧结果不能沿用；4）手工例外需权限、理由、审计且从自主成功指标排除。
- **验证**：`BE`、`API`、`M`、`PG`；真实组合事实门禁表驱动测试；test_work_item_status_use_case.py；并发自动/人工验收只落一个结果。
- **回退/停用**：关自动验收，保留 missing 列表及人工受管路径，不自动撤销历史真实验收。

<a id="an-d11"></a>

## AN-D11 聚合一个可追溯的审阅决策对象

- **优先级/差距**：P1；G05、G08。状态：`todo`。
- **直接依赖**：[AN-D01](03-delivery.md#an-d01)、[AN-D02](03-delivery.md#an-d02)、[AN-D03](03-delivery.md#an-d03)、[AN-D07](03-delivery.md#an-d07)、[AN-D10](03-delivery.md#an-d10)。
- **建议提交**：`feat(review): aggregate versioned evidence and allowed decisions`。
- **修改范围**：`backend/app/delivery/router.py`；`backend/app/delivery/review_queries.py（新）`；`backend/app/approvals/schemas.py`；`backend/app/workspace/queries.py`。
- **实现与兼容**：按事项/approval 返回当前任务版本、完整 diff 链接、DoD、审查覆盖/findings、checks、批准适用性、发布与验收状态、成本引用和 allowed_actions；引用原事实，避免再存一份漂移状态。列表按真实待人处理原因聚合。
- **验收**：1）跨项目数据/产物不可聚合泄漏；2）一个当前版本对应一组一致引用，旧版本单列；3）未知费用/缺失证据如实显示；4）API 给出可执行动作与阻塞原因，查询数量有明确上限。
- **验证**：`BE`、`API`；新增 review_queries/permissions/分页/查询上限测试；test_workspace_api.py。
- **回退/停用**：停止新聚合入口，保留原审批/事项读取。

<a id="an-d12"></a>

## AN-D12 在审批页完成证据审阅与版本化决定

- **优先级/差距**：P1；G08。状态：`todo`。
- **直接依赖**：[AN-F02](01-foundation-execution.md#an-f02)、[AN-D11](03-delivery.md#an-d11)、[AN-R12](01-foundation-execution.md#an-r12)。
- **建议提交**：`feat(review-ui): decide from complete version-bound evidence`。
- **修改范围**：`frontend/src/pages/Approvals.tsx`；`frontend/src/features/delivery-review/（新）`；`frontend/src/pages/Workspace.tsx`；`frontend/src/api/client.ts`；`frontend/src/__tests__/pages/Approvals.test.tsx`。
- **实现与兼容**：扩展现有审批页形成审阅台：明确变更版本、规约通过/未验证、部分覆盖、必需 CI、完整产物、执行/外部发布结果；批准携带当前对象版本，支持打回理由和接管。工作台链接到同一对象，不再要求多个页面补卡。接管/修改记录结构化介入事件，区分 review、clarify、code_rework 和 operational_takeover。
- **验收**：1）30 秒内可定位批准对象与阻塞项作为试点可用性观察，不承诺固定提效；2）版本过期 409 保留评论并重新加载证据；3）partial/unknown 不显示全绿；4）批准成功但发布失败分别显示，重试不重复批准。
- **验证**：`FE`；Approvals.test.tsx；Workspace.test.tsx；V03 浏览器验证审阅、打回、过期批准。
- **回退/停用**：可撤掉聚合视图，保留真实错误语义和已有审批入口。

<a id="an-d13"></a>

## AN-D13 对同一 PR 执行有界 CI 修复

- **优先级/差距**：P2；G06。状态：`todo`。
- **直接依赖**：[AN-D05](03-delivery.md#an-d05)、[AN-D07](03-delivery.md#an-d07)、[AN-D10](03-delivery.md#an-d10)、[AN-C04](05-economics.md#an-c04)、[AN-R06](01-foundation-execution.md#an-r06)。
- **建议提交**：`feat(delivery): repair failed checks within the same governed pull request`。
- **修改范围**：`backend/app/delivery/repair.py（新）`；`backend/app/ai/agents/drive_coding_agent.py`；`backend/app/execution/retry.py`；`backend/app/approvals/service.py`。
- **实现与兼容**：从当前 PR 的已验证失败 checks 生成修复输入，沿同一 work item/publication 关联创建新 attempt；限定次数、成本、文件范围与原因。新产物重新审查并获取适用批准，发布到原 PR 稳定分支，禁止开新 PR 躲避历史失败。
- **验收**：1）重复失败事件只派发一个修复；2）权限/配置错误或超预算转人工，不反复调用模型；3）新 head 旧批准失效；4）超过次数保留失败证据与接管动作。
- **验证**：`BE`、`PG`、`EXEC`；新增同 PR 两次 head/CI 失败修复集成测试；重复 webhook、预算与审批失效。
- **回退/停用**：停自动修复，保留原 PR 和人工续做，已批准外部效果先对账。
