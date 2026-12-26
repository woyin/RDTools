# 路线图 / Roadmap

本文件区分**已落地**能力与**候选**方向。候选方向不构成时间、优先级或交付承诺，可能随反馈调整。

This file separates **landed** capabilities from **candidate** directions. Candidates are not commitments to timing, priority or delivery.

## 已落地 / Available now

以下能力已在当前 `master` 代码中实现（依据 [README.md](README.md)、[docs/coding-governance.md](docs/coding-governance.md) 与提交历史）：

- 平台：Go 后端 + React 19/TypeScript 前端 + PostgreSQL 17；单一容器镜像 `ghcr.io/woyin/rdtools-oss`。
- 核心：事项（work items）、看板、迭代、RQL 查询与保存过滤器、四类节点追溯矩阵。
- 治理：编码简报与交付证据、AI 影响诊断、组合风险总览、通用自动化与站内通知、团队基线、风险干预、知识沉淀、管理助手（E18–E28）。
- 企业：OIDC 登录、SCIM 2.0 同步、权限矩阵与审计日志、组织隔离（`strict` / `portfolio_logical`）、异常中心、系统健康、Agent 运行追踪（E27–E28）。
- 成本与报告：AI FinOps 成本与收益、周报 / 迭代复盘 / 试点报告（E25–E26）。
- 工程化：Docker sandbox 执行隔离（`local` / `docker`）、`/merge` 合并守卫、pre-push 守卫、Dependabot、缓存预热工作流、并行分片 CI（见 [docs/ci.md](docs/ci.md)）。
- 许可与社区：MIT License、[CONTRIBUTING.md](CONTRIBUTING.md)、[SECURITY.md](SECURITY.md)、[CHANGELOG.md](CHANGELOG.md)、[GOVERNANCE.md](GOVERNANCE.md)。
- 发布：首个版本 `v0.1.0` 已于 2026-12-26 发布（标签 `v0.1.0` → 提交 `ecbcc47`，[GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.0)）；镜像 `ghcr.io/woyin/rdtools-oss:0.1.0` 可匿名拉取（单平台 `linux/amd64`）。

## 候选方向 / Candidates

以下方向来自仓库文档中明确标注的现状缺口与 `docs/plans/` 中的历史计划，**未承诺**时间或顺序：

- 异常中心手动触发接口（[docs/coding-governance.md](docs/coding-governance.md) 说明当前暂无接口）。
- 异常 `ai_status` 分析（当前恒为不可用）。
- Agent 追踪制品下载链接（当前恒为空）。
- 组合治理页接入 `ActionDialog`。
- FinOps 人工投入表单的事项 / 迭代 / 人员选择器。
- 在公开仓库启用分支保护（[docs/ci.md](docs/ci.md) 记录了私有仓库的限制；仓库公开后可评估）。
- 独立的 Code of Conduct 与行为举报渠道（当前缺失，见 [GOVERNANCE.md](GOVERNANCE.md)）。
- 合并链的 `MERGE_TOKEN` 自动续跑（[docs/ci.md](docs/ci.md) 提到为可选项）。
- AI 原生与 Jira 替代计划中的后续里程碑（见 `docs/plans/2026-09-28-jira-replacement/tasks.json` 与 `docs/archive/plans/`）。

如需提出新方向，请使用 [.github/ISSUE_TEMPLATE/feature_request.yml](.github/ISSUE_TEMPLATE/feature_request.yml)。
