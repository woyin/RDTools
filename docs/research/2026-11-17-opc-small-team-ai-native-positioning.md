# RDTools 面向 OPC 与小团队的 AI Native 定位研究

研究日期：2026-11-17。OPC 在本文指一人公司，而不是单纯的单人开发。小团队以 2–10 人为分析场景，不代表已确认的目标客户画像。

本文依据官方产品文档和当前仓库源码。未运行新测试、竞品实操、用户访谈或价格测算。建议不构成立即实施、解冻自治交付或改变 Go 移植顺序的批准。

## 结论

RDTools 当前是内部团队日常 Jira 替代项目，带受控 AI 草稿。它还不是一人公司的经营系统，也没有证据证明比成熟工具更省时间或更便宜。

“有 AI”“能拆任务”“支持 MCP”“人工确认”都不能单独作为差异化：GitHub 与 Atlassian 已提供其中多项能力，且已有事项到代码/PR 的执行能力。

值得验证的定位是：**为采用多种 AI 编码工具的小团队，整理可执行需求，保留决定与来源，并把交付证据和实际成本放回同一事项。** 外部工具负责写代码、托管与 CI；RDTools 帮助人判断该做什么、交付了什么、是否值得继续。

这是产品机会假设，不是现有优势或已建立的竞争壁垒。如果用户只在 GitHub 内工作，GitHub Issues + Projects + Copilot 应是首选对照基线；RDTools 必须证明额外一层带来净收益。

## 1. 竞品事实与比较口径

### 不应把 Enterprise 当小团队必需品

GitHub 有 Free、Team、Enterprise；Copilot 是另一组个人或组织订阅与用量规则。GitHub Enterprise 平台订阅不等于所有 Copilot 用量免费。Jira Cloud 有 Free 与多个付费计划；Jira Cloud 的 Rovo/MCP 能力不能直接套用于 Data Center，GitHub.com 的 Copilot 能力也不能套用于 Enterprise Server。[S1][S2][S8]

比较实际替代方案：

- OPC：GitHub Free/适用计划 + 个人 AI 编码工具，辅以已有笔记或表格。
- 2–10 人研发团队：GitHub Free/Team + Projects + AI，或适用 Jira Cloud 计划 + AI/集成。
- RDTools：应用与数据库运行、AI API、备份、升级、故障处理、用户整理与切换工具的时间。

因此不能只用“RDTools 免许可证费”对比 Enterprise 座席价。完整成本包括订阅、模型、执行环境、运维和人工返工。Jira 定价页本次因 JavaScript 渲染未读到可靠完整价格；本文不报具体单价，也不据此推导便宜多少。

### 已经具备 AI 与集成能力的成熟工具

| 维度 | 官方资料可确认的事实 | 对 RDTools 的含义 |
|---|---|---|
| GitHub 项目管理 | Projects 提供表格、看板、路线图、自定义字段、迭代字段、自动化与图表，直接关联 Issues 和 PR。[S3] | 看板、迭代、报表或“靠近代码”都不是独有优势。 |
| GitHub AI 执行 | Copilot 可理解仓库、规划修改、改代码、运行测试并创建/审查 PR；付费资格、组织政策和运行环境影响可用性。[S4] | 不宜把“让 AI 执行开发”当无人竞争的空白。 |
| Atlassian 外部 AI 接入 | 官方 MCP 支持搜索、创建和更新工作项/页面，示例含从会议记录创建工作项；使用现有用户权限。[S5] | MCP 和自然语言建任务本身不是壁垒；MCP 也不等于完整业务验收。 |
| Jira AI 执行 | Jira Coding Agent 能利用工作项、团队知识与代码，在沙箱中生成代码，并从沙箱创建 PR，消耗 Rovo credits。[S6] | “Jira 只是传统表单”已不符合当前文档。 |
| AI 使用费用 | Rovo credits 按组织汇总；Copilot 订阅有不同资格与额度。AI、计算与平台座席不是同一成本项。[S2][S4][S7] | RDTools 的预算功能有价值，但“竞品没有预算”不成立。应验证按业务任务归因是否更好用。 |

补充的 OPC 门槛：访问时 Rovo 官方文档要求组织管理员使用已验证企业域名，通用邮箱域名组织无法启用；额度包含在适用的付费云订阅中。[S7] 这是当前采购与接入限制，不能视为持久产品壁垒。页面也明确部分计费变化在未来生效，不能将公布规则写成已经扣费。

官方文档证明能力存在，不证明用户已购买、默认启用、效果可靠或比 RDTools 好。本文没有执行两套产品的同任务试验。

## 2. RDTools 当前到底有什么

| 能力 | 证据与状态 | 可主张的范围 |
|---|---|---|
| 受控需求完善与拆分 | Python `backend/app/work_items/ai_requirement_drafts.py:76` 检查来源版本；`:87` 起创建完善草稿；`:221` 起进入采纳流程。`backend/app/ai/drafts/adoption.py:136` 为统一决策入口。 | 有代码基础：生成与正式写入分开，采纳有版本/权限/幂等约束。不是本轮真实模型质量验收。 |
| 来源与事实引用 | `backend/app/ai/requirement_generation.py` 有引用定位与校验；`backend/app/work_items/intake.py:177` 起记录来源字段。 | 可继续做来源可追溯；不能推断已贯通客户原话到 CI/发布的全链路。 |
| AI 成本治理 | Python `backend/app/ai/budget.py:163` 起调用前预留，`:221` 起结算；`backend/app/ai/pricing.py` 是价格来源。 | 已有项目预算基础；未知模型费用与价格维护是实际问题，不能把未知成本记为零。 |
| 外部 agent 接入 | Python `backend/mcp_server/server.py`、`backend/mcp_server/tool_policy.py` 存在工具与权限策略。 | 存在接入基础；协议可用性、具体工作旅程本轮未运行验证。 |
| Go 产品状态 | `backend-go/README.md`：S1–S8 核心已移植；“已知差距”仍列 AI、MCP、worker/scheduler、交付等未移植。 | S8 的 507 例差分证明已测核心一致，不证明 Go 已具备 AI 产品体验。 |
| 自治交付 | ADR-0014 决策 6 与当前 product-scope 明确冻结；部分交付校验代码仍存在。 | 冻结不等于没有代码，更不等于已承诺可用；本研究不解冻。 |
| 商业结果 | 当前范围聚焦研发，客户门户、Service Desk 等排除；`customer_feedback` 事项类型不等于客户、合同、收入系统。 | 不能称为一人公司的经营系统。可以研究轻量外部引用，不必先做 CRM。 |

当前 Python 可运行并非“AI 与核心不能同时使用”；准确说法是 Go 尚未具备同一产品范围，移植切换前不能把 Python 能力算成 Go 优势。现有 ADR 已选择 Go 优先，本研究不另行建议切回 Python 试点。

人工采纳、审计、中文、自托管和可选模型都只能是设计特征。没有同任务对照与用户证据，不能宣称成熟工具或其插件“没有等价物”。

## 3. OPC 与小团队不是同一需求

| 场景 | 关键问题 | RDTools 值得验证的方向 | 不应默认添加 |
|---|---|---|---|
| OPC，产品型业务 | 这周先做什么？依据是什么？上线后有人用吗？ | 来源证据、最小范围、验收条件、上线后反馈；个人每日决策视图。 | 复杂角色、工时审批、强制 Scrum。 |
| OPC，客户项目交付 | 客户到底承诺了什么？变更多花多少？客户是否接受？ | 客户原话与外部单号引用、范围变更预览、交付验收记录。 | 完整 CRM、合同/财务系统、客户门户。 |
| 2–10 人研发团队 | 需求如何交给人或 AI？哪些工作受阻？结果谁验收？ | 一份共享任务材料、决定记录、外部 PR/CI 证据、明确人工接管点。 | 企业多站点治理、插件市场、全量组织级预算池。 |

同一产品可以采用少量默认值和渐进展示。尚无证据支持另建一个 OPC 版本。研发以外的一人公司业务，也不能因为名字含 AI Native 就推断适用。

## 4. 五个可弥补的缺口

下列顺序是产品研究建议，不是工程排期；尤其不覆盖已有 S9–S11 的依赖与批准。

### 第一：先让最小 AI 旅程在实际交付栈中可用

现有 Go 移植把核心做得更完整，但尚未让 AI 与核心成为同一可验收产品。按已批准切片完成一个真实旅程：导入原话 → 澄清 → 可编辑完善/拆分 → 人工采纳 → 正式事项。配套模型与价格配置、失败保留输入、预算与后台运行验证。

验收建议：用同一组真实且脱敏需求比较人工整理与 AI 辅助；记录采纳、修改、事实遗漏、耗时、费用及失败原因。测试通过与用户能用要分开报告。

### 第二：减少向 AI 编码工具重复交代上下文

为一个已确认事项提供有版本的任务材料：目标、来源、范围内/外、约束、验收标准、相关代码/文档链接、依赖与未决问题。先支持复制或导出也有价值，不必先建设完整 agent 调度平台。

验收建议：让外部 pi/Codex/Claude Code 或其他工具处理同一任务，统计追问次数、补录时间和返工；任务版本改变时能识别旧材料。外部工具完成报告不应直接等于事项验收通过。

### 第三：把验收标准接到实际交付证据

关联外部 PR、提交 SHA、CI 结果、测试与人工验收记录。区分“代码已合并”“当前版本检查通过”“已部署”“用户已验收”。先做读取与证据展示，不要求 RDTools 自动写代码或合并 PR。

验收建议：重复、乱序与旧 SHA 的事件不能把当前事项误标为通过；缺证据显示未知。可参考既有研究中的 webhook 与陈旧证据原则。[L4]

这是接入交付事实的建议，不是批准恢复冻结的自治交付线；如具体方案触及冻结模块，需在实施计划中明确决策边界。

### 第四：补上最少的业务背景与结果反馈

先允许关联外部客户/反馈记录、预期结果、选择理由，以及发布后一次结果复盘。OPC 需要知道“值得做什么”，不只是“可以再生成多少任务”。证据不足时呈现未知，不能让 AI 给出虚假的收入或 ROI 精确值。

验收建议：完成事项后能回答需求来自哪里、原先预期是什么、实际反馈是什么。若业务证据存于外部系统，只保留权威链接即可，不必重复维护另一套客户主数据。

### 第五：把少维护作为交付能力

自托管可能满足私有网络与数据控制，但维护成本落到使用者身上；调用云模型也不等于数据完全留在本地。需把升级、迁移、备份、恢复验证、模型配置与诊断做得可靠。

验收建议：记录首次配置到第一个可用项目的实际时间、升级人工时间、恢复演练结果与每周维护时间。比较总成本，而非只比较许可证。Go 单二进制是实现方向，不等于数据库、备份与模型配置成本已经消失。

## 5. 真正的比较单位：一次业务任务

建议用相同需求、代码仓库、模型/工具约束做三个旅程对照。基线为团队当前实际工具链，不强迫购买 Enterprise。

1. 客户一句话 → 明确范围与可执行任务。
2. 已确认任务 → 外部 PR/CI 结果 → 人工验收。
3. 临时变更或缺陷 → 识别受影响事项 → 确认新验收条件 → 更新交付记录。

记录：人工整理与追问时间、上下文重复录入、返工与事实遗漏、错误关闭次数、AI/执行费用、维护时间、用户是否回到原工具处理关键步骤。用实际基线决定阈值，不预设不存在的行业标准。

试点建议采用短周期内重复出现的真实任务，OPC 与多人团队分别观察。如果 RDTools 只是多录一次数据，即使功能更丰富也不构成胜出。若只在混合 AI 工具或私有部署场景获益，定位就应收窄到这些用户。

## 6. 不值得追的方向

- 全量 Jira 字段、屏幕、流程与报表兼容。
- 为了“AI Native”自建代码托管、CI 或通用编码沙箱。
- 无具体旅程需求就引入多 agent 编排、复杂模型路由、企业额度池。
- 把自动建任务数量、模型数量、工具数量当价值指标。
- 先建设完整经营系统、CRM、客户门户，再寻找用户。
- 宣称“AI 更强”“更便宜”“国内小团队天然更合适”，却没有用户与成本证据。

如果用户主要在 GitHub 工作、需求较清楚且没有特别的私有部署要求，成熟工具组合很可能足够。RDTools 最值得探索的是多工具之间的需求与验收负担，而非复制各家平台的全部能力。

## 7. 来源与局限

外部来源均于 2026-11-17 访问。产品处于快速变化中，涉及具体采购时需重新核对资格、套餐、用量和部署版本。

- [S1 GitHub Pricing](https://github.com/pricing)：平台计划与定位；本文不列价格。
- [S2 Plans for GitHub Copilot](https://docs.github.com/en/copilot/get-started/plans)：个人/组织计划、额度与 Enterprise Server 限制。
- [S3 About Projects](https://docs.github.com/en/issues/planning-and-tracking-with-projects/learning-about-projects/about-projects)：项目视图、字段、自动化与 Issues/PR 关联。
- [S4 GitHub Copilot on GitHub.com and GitHub Mobile](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-on-github)：仓库问答、规划/代码修改/审查、云与 Actions 环境、政策与额度。旧 about-coding-agent 链接访问时已指向更新内容。
- [S5 Get started with the Atlassian MCP server](https://support.atlassian.com/atlassian-ai-gateway/docs/get-started-with-the-atlassian-remote-mcp-server/)：自然语言读写、来源权限与 MCP 接入。
- [S6 What is the Jira Coding Agent?](https://support.atlassian.com/jira-software-cloud/docs/what-is-the-jira-coding-agent/)：工作项到沙箱代码/PR、Rovo credits。
- [S7 How Rovo credits work](https://support.atlassian.com/rovo/docs/rovo-usage-limits/)：额度池、域名资格、适用云订阅、未来计费生效日。
- [S8 Explore Jira Cloud plans](https://support.atlassian.com/jira-cloud-administration/docs/explore-jira-cloud-plans/)：计划差异。此来源由研究子终端读取；不据此推导 Free 含全部扩展能力。
- [L1 当前产品范围](../plans/2026-09-28-jira-replacement/product-scope.md)。
- [L2 ADR-0014](../adr/0014-jira-replacement-core-with-embedded-ai.md)。
- [L3 Go 现状](../../backend-go/README.md)。
- [L4 既有 AI Native 一手来源研究](2026-09-26-ai-native-primary-sources.md)：是此前的架构验收原则，本轮没有重新验证全部外部链接。

研究未证明竞争对手完全缺失任何所建议能力；已有能力也可能经插件、API、自动化组合实现。真正待验证的是 RDTools 能否让目标用户以更低的整体复杂度完成工作。
