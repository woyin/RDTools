# RDTools 文档入口

更新日期：2026-10-02。当前产品定位：传统项目与敏捷管理，加上需求完善、拆分和可控 AI 自动化。不迁移 JIRA 数据。

## 当前产品与计划

- [产品范围](plans/2026-09-28-jira-replacement/product-scope.md)：核心功能、AI 边界及明确排除项。
- [实施计划](plans/2026-09-28-jira-replacement/README.md)：批次、当前任务状态与门禁。
- [剩余工作详细计划](plans/2026-09-28-jira-replacement/remaining-work-plan.md)：工程收尾、冻结验证、逐项验收、部署和团队采用的9个工作包。
- [AI评测指南](ai-quality-evaluation.md)与[团队试运行手册](project-trial-runbook.md)。
- [当前差距](plans/2026-09-28-jira-replacement/00-gap-analysis.md)：源码与定向实测证据，未完成能力。
- [任务卡](plans/2026-09-28-jira-replacement/tasks.md)与[机器清单](plans/2026-09-28-jira-replacement/tasks.json)：同源依赖、范围、验收和回退。
- [验收规程](plans/2026-09-28-jira-replacement/acceptance.md)：区分工程验证、真实模型评测和团队使用。

## 当前实现与使用

- [快速开始](getting-started.md)与[部署配置](deployment.md)。
- [用户指南](user-guide.md)：当前操作入口及尚未交付的目标能力。
- [架构](architecture.md)、[API 参考](api-reference.md)、[RQL](rql.md)。
- [领域语言](../CONTEXT.md)与[架构决策](adr/)。当前范围修订见 [ADR-0015](adr/0015-basic-project-management-and-no-jira-import.md)。

## 验证和历史资料

[测试性能排查](verification/2026-09-30-test-performance.md)记录重复建表、SSE 卡死和本机 DNS 等待及修复验证。[本轮规划基线](verification/2026-09-30-product-planning-baseline.md)包含规划时的定向验证；verification 中其他报告按各自日期和输入使用，不自动代表当前结果。任务实施过程见[实施记录](plans/2026-09-28-jira-replacement/execution-log.md)。

[归档目录](archive/README.md)保留旧方案、执行记录和过时对标；归档文档不作为当前范围或续做指令。ADR 是历史取舍，状态行注明后续替代关系；历史记录不因归档变成已验收功能。

当前开发候选与实际任务/测试映射以 [2026-10-02 开发交付入口](verification/2026-10-02-development-handoff.md) 为准；旧评测和验收报告保留历史，不自动代表当前候选。试点模型已确认GLM，现有.env保持不变。

[AI生成质量提升方案](plans/2026-09-28-jira-replacement/ai-quality-improvement-plan.md) 最新为[第三轮定向续做](verification/2026-10-02-q3-development.md)。生成规范修订4沿用持久草稿v2；新增14次调用：实际首次8/12，严格原字段适配后保存响应重放12/12结构、9/12结构及语义，独立历史错误修复2/2通过。重放不冒充新首次；仍有语义与延迟残差，未追加全量。此前[第二轮](verification/2026-10-02-q2-development.md)、[第一轮](verification/2026-10-02-ai-quality-development.md)保留为历史，计划目录不提交。
