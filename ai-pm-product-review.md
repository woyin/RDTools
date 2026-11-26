# RDTools 产品优化评审终稿

> 综合 6 份子评审（AI 功能 / 采用与范围 / AI 质量评测 / 成本与可靠性 / 交互流程 / 市场扫描）。所有关键证据已抽查源码与文档核实；未修改任何文件。

---

## 一、执行摘要

**现状一句话定位**：工程底座（草稿协议、审批闸门、用量账本、权限矩阵、决策台账）已经达到甚至超过多数商业竞品的公开能力；但"团队真实用起来"的最后一公里没有通，且 AI 质量口径目前不可信、AI 成本存在绕过口。

### 最要紧的 3 件事

| # | 事项 | 为什么现在做 | 成本 |
|---|---|---|---|
| 1 | **让团队进得来、看得见数**：账号自助 + 成员开通 + 通知可达 + 可访问部署 + 部署调度进程 | 这四项中任意一项缺失，L01"团队实际使用"在物理上都无法成立；燃尽/燃起图恒空、周报自动化永不触发 | 3–5 人日 |
| 2 | **堵住 AI 成本与越权的两个洞**：删除 12 个无治理遗留端点、补迭代预测权限、价格表可配置、熔断不误伤、USD 预算前置校验 | "管理员可设月度上限"的承诺当前不成立；存在一条跨项目越权读取路径；当前配置下 AI 后台任务的人工重试会被冻结成 cancelled | 2–3 人日 |
| 3 | **把 AI 质量口径变诚实、可度量**：CI 门禁改名、真实坏例回流、加 trials、修语义判定误报、下线假洞察页 | 现有"82/92 通过"的数字不能用于门禁决策；不修口径就继续投提示工程是浪费 | 1.5–2.5 人日 |

### 子评审冲突裁决

| 分歧 | 子评审主张 | 终稿裁决与理由 |
|---|---|---|
| 12 个遗留 AI 端点 | ai-features 建议"删除/迁移/补治理三选一"；cost 建议补治理 | **直接删除**。前端页面零调用（仅 `client.ts` 有定义），没有用户在等；删除成本远低于治理。 |
| 迭代/燃尽等智能服务 | ai-features 建议"保留并接线预测/燃尽" | **不接线，删除**。`/metrics/sprints/{id}/prediction` 与 `delivery-prediction` 已提供同类能力且前端已接线（`client.ts:274-275`），重复接线只扩大维护面与评测债。 |
| 会议纪要转任务 | ai-features 建议"复用 AIDraft 协议补草稿闭环" | **先下线**。`meetingIntelligence` 只在 `client.ts` 定义，页面零调用；为不存在的需求投 3–5 人日不划算。 |
| agent 自治（可指派/自主执行/MCP） | market-scan 建议解冻作为差异化机会 | **维持冻结**。`product-scope.md:51` 与 ADR-0014 明确冻结；解冻会同时放大"ACP 成本未知"与"调度器缺失"两个未解决风险。把"受治理自治"当叙事，不当功能。 |
| 评测门禁（stub/无 trials） | ai-quality 判 P0；其他子评审未提 | **接受为 P0，但定性为"口径修复"**。它不阻塞团队使用，但它使"AI 质量受门禁保护"成为错误印象，会误导投资决策。 |
| 洞察页 4 个 AI 页签 | ai-features 建议"接线或移除" | **移除/隐藏优先**。模块默认关（`config.py:235`），接线需 2–4 人日且无评测覆盖。 |

---

## 二、优化清单

### P0（试点前必须完成）

**P0-1 团队进不来：账号自助、成员开通、通知可达、访问范围四段链路断裂**

- **问题**：① 管理员创建的账号强制改密（`must_change_password=True`），但未改密用户被 403 拦截全部接口，而前端没有任何改密页面；② 项目"添加成员"下拉只返回已有成员，对已有成员提交 409，前端失败后本地插入假成员；③ 站内通知入口在"管理"组且 `adminOnly`，普通成员在导航中看不到，顶栏无未读徽标；④ 试点实例只监听 `127.0.0.1`。
- **证据**：`backend/app/core/deps.py:20,81-82`（`_PASSWORD_ENDPOINTS` 仅 `/auth/me`、`/auth/password`）；`frontend/src/api/client.ts:296` 的 `changePassword` 零页面调用；`frontend/src/layouts/MainLayout.jsx:242-245` 侧栏"设置"是无 `onClick` 的死按钮；`frontend/src/pages/Login.tsx:122-128`；`backend/app/teams/router.py:188-219`；`frontend/src/pages/TeamManagement.tsx:112-124`（catch 后追加 `const mock: Member`）；`frontend/src/lib/navigation.js:54` + `MainLayout.jsx:204`（管理组对非管理员整组不渲染）；`deploy/pilot.env:4-5`；`docs/deployment.md:72` 声称"其余成员由管理员在系统内创建"（系统内没有该入口）。
- **建议动作**：① 二选一：打开内网注册，或补最小"账号设置"页（改密 + MFA，复用现成 API）；② 管理员创建用户时可选不强制改密；③ 新增"全量可选用户"接口（管理员可见、分页搜索）；④ 删除 `TeamManagement` 全部 mock 与本地假成功，失败显式报错；⑤ 通知中心移出管理组、对全体成员可见，顶栏加未读徽标；⑥ runbook 补"团队可访问部署"一节（内网地址/域名、TLS、`FORWARDED_ALLOW_IPS`、备份恢复演练）。
- **收益/成本**：5–10 人可自助进入并使用，避免每人一次容器 CLI；约 1.5–2.5 人日。

**P0-2 调度进程未部署：报表恒空、自动化与 AI 主动提醒永不触发**

- **问题**：`compose.yaml` 只有 postgres/redis/backend/worker；每日快照、周报 AI 规则、`ai_health` 风险扫描、workspace/审批过期回收都只由 `python -m app.execution.scheduler` 入队，而该进程没有任何 compose、脚本、文档引用。
- **证据**：`compose.yaml:67-79`；`backend/app/execution/scheduler.py:219-250,260-288,319`；`backend/app/scheduler/workspace_sweeper.py:22-23`（明确写 "The Web lifespan never starts this work"）；`backend/app/sprint_reports/service.py:133`（无快照时返回"尚无每日快照"）；`docs/deployment.md`、`docs/project-trial-runbook.md`、`README.md`、`scripts/` 中 grep `scheduler` 零命中。
- **建议动作**：compose 增加 `scheduler` 服务（同 backend 镜像，entrypoint `python -m app.execution.scheduler`）；部署文档与 runbook 写明启用步骤；`ai_health` 绑定 `AIUsageContext` 并按项目/日去重（当前按项目广播 `recipient_id=None`）；试点前用一天验证 `sprint_snapshots` 逐日增长与一条周报规则实际触发（含周末补跑）。
- **收益/成本**：恢复 L01 必验项（燃尽/燃起、周报自动化、风险提醒）；约 0.5–1.5 人日。

**P0-3 AI 成本与权限的两个洞：无治理端点 + 越权读取 + 无价目熔断 + USD 预算停摆**

- **问题**：① 12 个遗留 AI 端点（`clarify`/`split`/`brainstorm`/`generate-test-cases`/`assess-release-readiness`/`analyze-test-failure`/`review-code`/`plan-sprint`/`suggest-automations`/`link-code-to-requirements`/`semantic-search`/`stream`）使用未绑定上下文的 `AIService()`，无 `project_id`、无功能开关、无用量归属；`stream` 还允许浏览器覆盖模型且消息数无上限。② `/metrics/sprints/{sprint_id}/prediction` 只依赖登录用户，缺项目 view 权限，相邻的 `delivery-prediction` 有校验。③ 唯一模型 `cline-pass/glm-5.3-flash` 不在价目表内，成本全为 NULL，任务级熔断器把"成本未知"直接冻结任务为 `cancelled`（人工重试被拒）。④ 项目 AI 设置允许只设 USD 上限；当前模型无价目时该项目的每次 AI 调用都返回 429。
- **证据**：`backend/app/ai/router.py:91-139,1101-1256`；前端页面零调用（`client.ts` 有定义，`pages/features/components` grep 为 0）；`backend/app/ai/budget.py:96-97,113-135`；`backend/app/metrics/router.py:235-247` 对比 `:250-259`；`backend/app/ai/pricing.py:8-17`；`backend/app/execution/circuit_breaker.py:78-84`；`frontend/src/features/projects/ProjectAISettings.tsx:123-126`；`.env:4`。
- **建议动作**：① 删除 12 个遗留端点（或仅保留 `/chat` 与已治理路径）；② `prediction` 补项目 view 权限；③ 价格表改为可配置（支持网关别名），熔断语义拆分：成本未知时不立即冻结，改为"token 上限 + 告警 + 允许一次重试"；④ USD 预算在"当前模型无价目"时拒绝保存并返回可操作错误。
- **收益/成本**：账单可预测、越权路径关闭、重试可用；约 2–3 人日。

**P0-4 AI 质量口径不诚实：stub 门禁 + 无 trials + 语义判定误报 + 假接口页**

- **问题**：① CI 门禁跑 stub provider（按 `expected` 构造输出），结构上不可能发现提示或模型回归；② 92 例核心需求评测单次采样，同配置两次运行 4 例翻转，而 features runner 没有 `--trials`；③ 语义判定要求期望事实逐字出现在验收字段，已知漏判（大量候选已通过 `fact_ids → source_facts[].quote` 绑定事实却判失败）；④ 洞察页 4 个 AI 页签调用不存在的后端路径，异常被静默吞掉，页签保持空白。
- **证据**：`.github/workflows/ci.yml:33`（`--mode stub`）；`backend/evals/features/runner.py:213`（硬校验 `provenance == "synthetic"`）且无 trials（grep 为 0），对比 `backend/evals/runner.py:115`（`trials=3`）；`backend/evals/features/runner.py:695-712`（逐字包含判定）；`docs/verification/2026-10-04-round5-ai-eval-summary.md`（82/92、83/92、31/92，两次运行 4 例翻转）；`frontend/src/pages/Insights/index.tsx:45-62`；`frontend/src/api/client.ts:216-234`；`docs/user-guide.md:50-52` 仍写"未运行真实模型评测"。
- **建议动作**：① 门禁改名 `CONTRACT-STUB`；② features runner 加 `--trials`（门禁子集 3 次），阈值改用区间下界；③ 语义判定改多通道（验收文本字面 / `criteria[].fact_ids → quote` / 同义词原子），并让投影保留 `fact_ids`；④ 洞察页先下线/隐藏；⑤ 同步修订 user-guide 状态描述。
- **收益/成本**：让"AI 质量"从自我感觉变为可度量事实，避免把 31/92 当 82/92 用；约 1.5–2.5 人日。

### P1（试点首周至首月应有结论）

**P1-1 需求完善草稿缺"当前值 vs 建议值"对照；排期只能整体原子采纳**
- **证据**：`frontend/src/features/work-item-detail/RequirementAIPanel.tsx:332-348`（只渲染 suggestion，`original_values` 仅用于取 revision）；后端已返回完整旧值 `backend/app/work_items/ai_requirement_drafts.py:126`；`frontend/src/pages/Sprints.tsx:843-869`（卡片只读显示 assignee/reason，864-869 一次提交全部 assignments）。
- **建议**：每个字段建议旁并列渲染只读当前值并标"有变化"；排期每条加勾选与行内改执行者，默认全选后提交同一原子接口。
- **收益/成本**：采纳从"凭记忆"变"对照确认"；排期一条错派不必整体拒绝。约 1.5–2.5 人日。

**P1-2 站内通知对普通成员不可达 + 通知偏好无 UI**
- **证据**：见 P0-1；另 `frontend/src/api/client.ts:531-536` 的 `notificationPreferencesApi` 零调用；`backend/app/models/notification.py:17-21` 渠道仅 in_app/webhook/email/slack。
- **建议**：与 P0-1 一并做；偏好 UI 顺带 0.25 人日。若团队用钉钉/飞书，明确写"试点仅站内通知 + 可选 Webhook"。
- **收益/成本**：评论提及、被指派、状态变更真正送达；约 0.5 人日。

**P1-3 CSV 导入在 UI 不可达、字段不足，无法承担试点 backlog 初始化**
- **证据**：`frontend/src/App.jsx:149` 有路由但 `navigation.js`/`MainLayout.jsx`/命令面板均无入口；`backend/app/import_export/router.py:47-58` 白名单仅 11 项，无 assignee/story_points/labels/parent/sprint；`:92-100` 非法枚举静默替换；无重复检测、无撤销。
- **建议**：加导航入口（项目上下文）；补齐负责人/故事点/父项/迭代/标签列；非法值必须报错；导入前重复检测预览。
- **收益/成本**：试点启动当天能载入现有 backlog，否则全部手工录入；约 1.5–2 人日。

**P1-4 多个管理页显示假数据，集成管理还展示 Jira 同步**
- **证据**：`frontend/src/pages/Integrations.tsx:66-71,116-121`（`mockIntegrations` 含"Jira 同步"，请求硬编码 `'1'` → 422 → 保留 mock）；`frontend/src/pages/DefectAnalysis.tsx:99-107`（`metrics('1')` + keep mock）；`frontend/src/pages/CustomDashboard.tsx:98,118`；`frontend/src/pages/Permissions.tsx:59-95`（失败回落 `mockMatrix`）。产品范围明确排除 Jira 同步。
- **建议**：有项目选择器时用当前项目；失败必须显式报错并置空；保留 mock 的页面加显著"未接入真实数据"横幅或下线入口；删除 Jira 同步项。
- **收益/成本**：避免管理员基于假数据做判断（比失败更危险）；约 1 人日。

**P1-5 评测与线上采纳信号没有真实反馈回路**
- **证据**：10 个数据集 100% synthetic（`backend/evals/features/runner.py:213` 禁止非合成样本）；`AIDraftAdoption.feedback`、`AIDraft.decision_note` 只写不读；需求草稿决策只写 accepted/rejected（`backend/app/ai/drafts/adoption.py:168-181`），`AIDecisionEvent` 无 revision 字段，`adoption_rate` 中 `modified` 对需求类恒为 0；`by_prompt_version` 已计算但 API 丢弃（`backend/app/projects/router.py:92-102`）。
- **建议**：① 开放 `sanitized_real` provenance，建坏例回流脚本（人工确认后入库）；② 决策时写入草稿 revision，`revision>1` 的 accept 记为 modified；③ 驳回原因分类；④ API 暴露按 prompt_version 的采纳率。
- **收益/成本**：终结"只在自造场景上优化"；约 2–3 人日 + 每周 30 分钟复核。

**P1-6 无产品路径的"智能"服务与会议智能应删除，不是补齐**
- **证据**：`backend/app/ai/service.py:216-235` 方法存在但全仓 router grep 无对应路径；同名前端调用指向不存在的路径；`frontend/src/api/client.ts:650` `meetingIntelligence` 页面零调用；`backend/app/ai/services/intelligence_service.py:33-54` 的 `auto_create` 直接创建正式事项并逐项吞错。
- **建议**：删除这些服务方法与前端死调用；会议智能先下线，`auto_create` 路径移除。
- **收益/成本**：减少死代码、攻击面与未来误用；约 0.5 人日（删除）。

**P1-7 AI 功能开关覆盖不全，且新增能力默认开启**
- **证据**：`backend/app/ai/features.py:22-33` 仅 11 项；`backend/app/defect_analysis/root_cause_service.py`、`backend/app/five_whys/service.py:330-355`、`backend/app/ai_sdlc/router.py` 无 feature 校验（grep `ensure_ai_feature_enabled` 为空）；`is_feature_enabled` 对未配置项默认 True。
- **建议**：把 feature 清单扩展到所有会调用模型的入口；新增能力默认关闭（opt-in），与"AI 自动化规则默认停用"的既有原则一致。
- **收益/成本**：成本与风险可按项目关闭；约 1–2 人日。

**P1-8 AI 路径限流只覆盖 `/api/v1/ai/`，其余按 IP 共享 120 次/分**
- **证据**：`backend/app/core/rate_limit_middleware.py:19-26`（`PATH_PATTERNS` 仅 `/api/v1/ai/`）；`backend/app/core/rate_limiter.py:117`（`api_default` 120/分/IP）；`:48-55` 用户维度键用 JWT 前缀而非 user id；需求草稿、语义搜索、AI SDLC、缺陷分析、五问、代码代理均走默认档。
- **建议**：把上述路径加入 AI 档并用用户维度；限流键改为解析后的 user id；阈值改为配置项。
- **收益/成本**：避免"多人一起用就卡住"的第一印象；约 0.5 人日 + 1 次压测。

**P1-9 AI 运维手册缺失；部署文档指导把密钥写进被跟踪的 config.yaml**
- **证据**：`docs/deployment.md:226-233,243` 示例把 `api_key` 放在 `backend/config.yaml`，而 `git ls-files backend/config.yaml` 有结果；`README.md:164` 明确要求不要提交密钥；`docs/deployment.md:364-372` 只有"检查 key/网络"三条；`.env:5` 的 `JINA_KEY` 全仓代码零引用（仅 `.env` 出现），`ai.embedding.model` 默认为空。
- **建议**：§4 改为只示范环境变量/文件型 secret；补"AI 运行手册"（当前模型与端点、错误码对照、上游故障时产品行为、预算语义、用量查看）；删除 `JINA_KEY` 并写明语义检索走关键词回退（`.env` 未被 Git 跟踪，密钥未泄漏，无需紧急轮换）。
- **收益/成本**：消除凭据泄漏路径、降低值班误判；约 0.5 人日。

**P1-10 L01 交付物模板缺失：并行期规则、例外登记、签署页、上手单**
- **证据**：`tasks.json` JR-L01 要求记录"必须回到 JIRA 的操作与原因"，仓库内无登记表/检查表；`grep 签署` 为 0，而 `docs/plans/2026-09-28-jira-replacement/README.md:82` 声称"已准备团队试运行手册与签署模板"；`docs/user-guide.md` 56 行按模块罗列能力，没有"第一周我该做什么"。
- **建议**：补《并行期规则 + 例外登记表 + 签署页》与《试点上手单》（建项目→导事项→排迭代→站会→工时→缺陷→报表）+ 30 分钟演练脚本。
- **收益/成本**：L01 交付物可直接产出，降低首周挫败；约 1 人日。

**P1-11 审计覆盖不到治理动作，且团队不可见**
- **证据**：`backend/app/audit_logs/router.py:20,29-33` 只有管理端只读 API；`frontend/src/api/client.ts:539-542` 零调用；写审计的模块不含 `projects`、`workflows`、`permissions`、`teams`、`import_export`、`time_logs`、`custom_fields`、`integrations`。
- **建议**：权限变更、成员增删/角色变更、工作流启停、集成与 Webhook 配置变更写审计；加管理组内只读审计页（按人/动作/时间筛选）。
- **收益/成本**：出现"谁改了权限/谁删了成员"可追溯；约 1 人日。

**P1-12 回退方案不可执行：工时、评论、附件、依赖、迭代成员无导出**
- **证据**：`backend/app/import_export/router.py:377-393` 只导事项；管理报表 CSV 含工时（`backend/app/reports/management.py:281-315`）但非完整导出包；JR-L01 `rollback` 写"不适用"。
- **建议**：增加"项目数据导出包"（ZIP：事项 + 工时 + 评论/附件清单 + 依赖/迭代关系 CSV），或书面接受回退时人工重建。
- **收益/成本**：降低"一旦用起来就锁死"的顾虑；约 1–1.5 人日。

### P2（试点后按数据决定）

| 事项 | 证据 | 动作 | 成本 |
|---|---|---|---|
| 回顾行动项→事项草稿 | `backend/app/ai/report_drafts.py:107-113` narrative 只有 next_steps | 每条 next_step 转 AIDraft 候选，勾选后原子创建 | 2–4 人日 |
| 工时智能填报 | `backend/app/time_logs/` 无 AI 引用 | 基于事项活动生成"待补工时"草稿 | 4–8 人日 |
| 缺陷根因结构化 | `backend/app/defect_analysis/root_cause_service.py:45-60` `facts`/`hypotheses` 为硬编码字面量 | 要求结构化 `facts[]`（带来源）与 `hypotheses[]`；模块默认关，可延后 | 3–5 人日 |
| 决策台账扩面 + 按 prompt_version 采纳率 | `backend/app/ai/decisions.py:174,190`；`backend/app/projects/router.py:92-102` | 会议/缺陷/五问/报告发布写 ledger；API 暴露版本维度 | 1–1.5 人日 |
| 成本报表按人/月 + 预算告警调度 | `backend/app/ai/budget.py:214-240` 仅按 feature 分组；`backend/app/metrics/alerts.py:26-31` 无 AI 规则 | 管理员成本报表端点 + "AI 预算 80%/100%"告警规则 | 1–2 人日 |
| 生成端点幂等/缓存 | 仅摘要用 `source_hash`（`backend/app/ai/router.py:387-401`） | 引入 `(user, endpoint, source_hash)` 短窗口幂等键 | 1–2 人日 |
| 预算预留清扫 + 中文 token 估算 | `backend/app/ai/budget.py:27-35,60-71,193-212`；全仓无清扫任务 | 过期 reserved 置 released；CJK 感知估算 | 1 人日 |
| 指标加 model/feature 维度 + worker 指标 | `backend/app/core/observability/metrics.py:217-231`；worker 无 `/metrics` | 增加维度；从 `ai_usage_records` 派生对账指标 | 1–2 人日 |
| AI SDLC 改名/标注；五问降级标注；触屏 | `backend/app/ai_sdlc/service.py:373-380`（`deterministic_template`）；`backend/app/five_whys/service.py:341-355`；看板仅 PointerSensor | 改名"需求模板编排"并标注非模型生成；降级时标注"模板建议"；文档写明试点仅支持桌面 | 0.5–1 人日 |

### 明确不做 / 维持现状（伪需求或超范围判断）

| 项 | 判断 | 理由 |
|---|---|---|
| agent 作为可指派参与者、自主执行、对外 MCP server | **不做**（维持 ADR-0014 冻结） | 与产品边界冲突；解冻前必须先解决调度器缺失与 ACP 成本未知 |
| embedding/语义检索接线 | **不做，只删 key** | 关键词模式已支撑查重与搜索；语义检索不是试点门槛，接线与评测成本高于收益 |
| 移动端/触屏拖拽 | **不做，只写边界** | 无需求；文档写明"试点期桌面浏览器优先" |
| 会议智能草稿闭环 | **不做，先下线** | 前端零调用，没有用户 |
| AI SDLC 接入模型 | **不做，只改名** | 模块默认关，与需求三件套重叠 |
| 多模型路由/降级链 | **降为 P2** | 试点可接受人工重试；先解决价格表与超时口径，再考虑回退链 |

---

## 三、30 / 60 / 90 天建议节奏

**第 1–30 天：让试点真正跑起来（目标：L01 具备启动条件）**
- 第 1 周：P0-1（账号/成员/通知/可访问）+ P0-2（部署 scheduler）→ 验证 `sprint_snapshots` 逐日增长、一条周报规则实际触发。
- 第 2 周：P0-3（删遗留端点、补 prediction 权限、价格表与熔断、USD 预算校验）+ P1-3（CSV 导入）+ P1-4（假数据清理）→ 团队录入 backlog 之前必须完成。
- 第 3 周：P0-4（门禁改名、trials、语义判定修复重跑）+ P1-10（并行期规则/上手单）+ P1-2（通知偏好）。
- 第 4 周：试点开跑。观察指标：429 计数、AI 调用成本/token、采纳率与驳回原因、首周回退 JIRA 的操作清单。
- **出口条件**：L01 验收所需的三类记录（JIRA 例外清单、AI 采纳/修改/失败/费用、管理时间基线）有采集载体。

**第 31–60 天：把 AI 从"能用"变成"可信"**
- P1-5（坏例回流 + 编辑量信号 + prompt_version 采纳率）、P1-7（feature 开关覆盖）、P1-8（限流）、P1-9（运维手册/密钥）、P1-11（审计）。
- 用真实坏例重跑评测，得到"契约+语义"的可比基线；再决定是否继续投提示规则。
- P1-12（回退导出）。
- 需求→测试→缺陷链条的摩擦点收口：测试草稿回链来源事项、需求完善值对照、排期逐条勾选。
- **出口条件**：能回答"哪个功能在花钱、采纳率多少、为什么被驳回"。

**第 61–90 天：用数据决定投资，并形成差异化**
- 按 60 天的采纳率与单位成本，决定 P2 优先级（工时智能填报 vs 缺陷根因结构化 vs 成本报表）。
- 上线"AI 成本中心"：按人/迭代/功能归因 + 预算告警（复用现有用量账本与预留机制）。
- 完成 L02 观察窗口签署；确认无"必须回到 JIRA 写入"的操作。
- **出口条件**：AI 投资有可解释的 ROI 叙事，而非功能清单。

---

## 四、与市场对标的差异化定位建议

**定位一句话**：自托管、自带密钥、以"人类确认"为默认的研发管理 + AI 草稿平台。卖点是**可预测成本与可追溯决策**，不是"自主 agent"。

| 机会 | 市场参照与缺口 | RDTools 的独占依据 | 建议 |
|---|---|---|---|
| **AI FinOps**：调用前拦截 + 按功能/人/迭代归因 | Atlassian/Notion/Wrike 都在做 credit 面板，但账单不可预测是集体痛点；且它们不允许自带密钥、不暴露单价 | `ai_budget_reservation`（调用前生效）+ `AIUsageRecord`（延迟、计价版本、USD 成本）+ 按功能采纳率 | **最优先**。做成"AI 成本中心"：按人、按迭代、按采纳率折算单位成本。这是商业竞品结构上做不到的 |
| **需求 → 测试 → 缺陷的可追溯草稿链** | 竞品 AI 集中在建单、摘要、分诊；这段研发价值最高却最少被覆盖 | traceability + 测试草稿 + 缺陷分析 + RQL 查询已存在，缺的是串成一条链 | **次优先**。每步带事项引用与采纳记录，直接对研发团队交付 |
| **受治理自治 + 信任 KPI** | 2026 年采购阻力是治理而非能力；Linear/ClickUp 主打"放手让 agent 干" | `ApprovalRequest`、`AgentRunStatus.awaiting_approval`、审计日志、`ActorType`，以及现成的 `autonomy_rate`/`first_pass_rate`/`human_bottleneck_ratio` | **作为叙事与指标，不作为功能**。把"agent 只能提议、人确认后落地"做成卖点，并让信任指标可视化 |
| **显式模型档位**（快答/推理/编码） | Atlassian 用 Basic/Premium 两档划成本线；Notion 用 Auto 让系统选模型 | 已有 `budget` 调用前拦截与 provider 抽象 | 可做，但**前置依赖价格表可配置**；先给出"可预测的成本上限"承诺 |
| agent 工作量接工时 | 无竞品把 agent 产出与工时/负荷对账 | TimeLog + 剩余估算 + 迭代容量 | 依赖 agent 解冻，列为后续；不要在试点期承诺 |

**明确不追的方向**：agent 自主执行、对外 MCP、多 agent 编排、移动端。市场热度不等于本团队的采用前提；当前阶段的最大风险是"团队用不起来"，不是"能力不够新"。

---

## 五、边界与未验证

- 本终稿基于静态源码与文档核实，未启动服务、未跑测试、未在浏览器验证渲染。P0-2 的"报表恒空"、P0-4 的"洞察页空白"为高置信静态结论，建议在目标实例上花 30 分钟快速复核：触发一次报告草稿任务、打开 insights 各页签点一次、检查 `sprint_snapshots` 是否逐日增长。
- 成本估算以人工小时计，不含模型调用费用。中文 token 估算偏低倍数、`180s > 120s` 反代超时均为代码推断，需实测确认。
- 真实模型质量与团队收益仍以 `docs/verification/2026-10-04-round5-ai-eval-summary.md` 与尚未执行的 L01/L02 签署为准。当前"契约+语义 31/92"在修复测量伪影前不可用作门禁。
- 三项试点参数无法从仓库确认，需团队提供：目标用户数与并发、一年数据量、试点预算（决定 token 上限与限流阈值）。