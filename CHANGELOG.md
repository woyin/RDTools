# Changelog / 变更记录

本文件记录 RDTools 的显著变更，格式参考 Keep a Changelog。
日期为提交日期（YYYY-MM-DD），来源于仓库提交历史。

首个版本 `v0.1.0` 已于 2026-12-26 发布（标签 `v0.1.0` 指向提交 `ecbcc47`，[GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.0)）；`Container image` 已发布 `0.1.0`、`0.1`、`sha-ecbcc47`、`master`、`latest` 镜像标签（单平台 `linux/amd64`）。新变更先记在 `[Unreleased]` 下。

## [Unreleased]

（暂无新条目）

## [v0.1.0] - 2026-12-26

### Added

- 首个公开版本：MIT License、公开仓库、首个 GitHub Release `v0.1.0`（2026-12-26，<https://github.com/woyin/RDTools/releases/tag/v0.1.0>），以及公开容器镜像 `ghcr.io/woyin/rdtools-oss`（已设为 Public，可匿名拉取 `0.1.0`、`0.1`、`sha-ecbcc47`、`master`、`latest`；单平台 `linux/amd64`）。
- 公开文档门户与公开演示上线：<https://woyin.github.io/RDTools/>（14 页文档、站内检索、CSP 同源、无外部请求）与 <https://woyin.github.io/RDTools/demo/>（浏览器内合成数据，不连接后端）。
- 中英文 README（`README.md`、`README.en.md`）、真实截图、架构图与品牌资产。
- Go 后端全量迁移：提交记录含 97 个数据库迁移（迁移头 `20261225_0050`，依据 `backend-go/internal/migrate/graph.json`）、103 个 MCP 工具与后台执行器（2026-11-20 首次迁移时为 88 个，后随 0047–0050 等增至 97 个）。
- 前端 React 19 + TypeScript 应用：事项详情、看板、迭代、RQL 搜索与保存过滤器、我的工作、追溯矩阵。
- 治理能力（E18–E28）：工作台权限计数、事项详情分组、治理页深链、项目向导与模板、企业流程模板与团队规范、编码执行隔离与提交回链、四类节点追溯、成本与收益、周报 / 迭代复盘 / 试点报告、OIDC/SCIM/权限审计/组织隔离、异常中心 / 系统健康 / Agent 追踪（2026-12-26 合入）。
- 企业能力：OIDC 登录、SCIM 2.0 同步、权限矩阵与审计日志、组织隔离（`strict` / `portfolio_logical`）。
- 工程化：Docker sandbox 执行隔离（`local` / `docker`）、`/merge` 合并守卫、pre-push 守卫、Dependabot（4 生态）、缓存预热工作流。
- 许可与社区文档：MIT License、CONTRIBUTING.md、SECURITY.md、GOVERNANCE.md、ROADMAP.md、issue/PR 模板与 docs/ci.md 等。
- 版本标签发布：`vX.Y.Z` 标签自动生成 GitHub Release Notes（`.github/workflows/release.yml` + `.github/release.yml`），并在标签指向默认分支已验证提交时发布版本镜像标签（2026-12-26）。
- 公开文档站构建器与守卫：`scripts/build-oss-site.mjs`（零依赖静态生成、检索索引、拼装 `/RDTools/demo/`）与 Pages 产物白名单（2026-12-26）。

### Changed

- 合并前后端为单一容器镜像（2026-10-30）；镜像命名空间固定为 `ghcr.io/woyin/rdtools-oss`（2026-12-26）。
- `ghcr.io/woyin/rdtools-oss` 的可见性改为 Public，匿名拉取可用（2026-12-26）；GitHub Pages 启用并上线文档门户与演示（2026-12-26）。
- CI 重构为并行分片：Go 测试分片、前端门禁、三路 E2E 分片（2026-12-11 起）。
- 部署脚本、发布前 compose 验收与带签名的部署 webhook（2026-12-12）。
- 流水线重构为并行分片并启用 Dependabot（2026-12-11）。
- `Container image` 的版本标签路径改为要求标签提交已在默认分支通过 `CI` 且可从默认分支到达；`deploy/README.md` 更正 GHCR 包默认私有、可见性不继承仓库的说明（2026-12-26）。

### Fixed

- 修复 `verify-compose` 的迁移计数与 head 推导（2026-12-26）。
- 修复 migrate CLI 写入状态 JSON 时管道未排空的问题（2026-12-14）。
- 修复服务容器健康检查、E2E 分片与跨项目竞态等 CI 问题（2026-12-11 起）。

### Security

- 关闭构建 provenance、构建记录与含事件载荷的构建摘要，避免在构建元数据中嵌入提交者姓名与邮箱（2026-12-26）。
- 工作流镜像命名空间与构建来源由 CI 测试强制校验（`.github/scripts/workflow-*.test.mjs`）。
- 仓库未提交真实数据、密钥或个人路径。
