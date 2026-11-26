# RDTools 文档入口

更新日期：2026-11-20。RDTools 当前为 **Go 后端 + TypeScript/React 前端 + PostgreSQL** 技术栈，运行、构建、迁移、MCP 与默认部署均已脱离 Python；产品定位仍是传统项目与敏捷管理，结合需求完善、拆分与可控 AI 工作流（不迁移 JIRA 数据）。

## 当前工程基线与交付状态

- [仓库 README](../README.md)：本地 Go/Node 开发、验证脚本、迁移与根 Compose 部署。
- [Go 后端说明](../backend-go/README.md)：二进制入口、环境变量、配置边界与构建测试。
- [Go 历史迁移说明](../backend-go/internal/migrate/README.md)：88 个历史版本（head `20261120_0041`）与拒降护栏。
- [全量 Go 迁移总览](plans/2026-11-18-full-go/README.md) 与 [最终验收记录](plans/2026-11-18-full-go/final-acceptance.md)：537/537 路由、103/103 MCP 工具、43/43 浏览器 E2E、无 Python 根镜像与真实云端模型容器冒烟结果及外部未测边界。
- [AI 工作流五项功能设计](plans/2026-11-17-ai-workflow/product-design.md) 与 [验收记录](plans/2026-11-17-ai-workflow/verification.md)：需求对照采纳、任务书导出、人工验收证据、质量反馈、排期原子应用。

## 当前使用与运维

- [快速开始](getting-started.md) 与 [部署配置](deployment.md)。
- [无 Python 部署说明](ops/full-go/deployment-cutover.md)、[候选环境运维规程](release-candidate-operations.md) 与 [团队试运行手册](project-trial-runbook.md)。
- [用户指南](user-guide.md) 与 [图文使用手册](manual/user-manual.md)（其中 `2026-10-12` 截图与缺陷注释为历史构建记录）。
- [架构文档](architecture.md)、[API 参考](api-reference.md)、[RQL 语法](rql.md)。
- [领域语言](../CONTEXT.md) 与 [架构决策](adr/)（ADR 保留各阶段决策上下文，范围修订见 ADR-0014～ADR-0016）。

## 定位研究与历史资料

- [OPC 与小团队 AI Native 定位研究](research/2026-11-17-opc-small-team-ai-native-positioning.md)：与成熟工具的对比及产品缺口分析。
- [AI 质量评测说明](ai-quality-evaluation.md) 与 [verification 目录](verification/)：保留 `2026-10-02` 等历史 Python 时期评测报告，仅作历史质量基线参照，不代表当前 Go 版本命令。
- [2026-09-28 Jira 替代计划](plans/2026-09-28-jira-replacement/README.md)（其中 [verify-all.sh](plans/2026-09-28-jira-replacement/verify-all.sh) 已切换为当前 Go + Node 全量门禁）与 [归档目录](archive/README.md)：旧方案、历史实施记录与过时对标保留作溯源，不作为当前施工指令。
