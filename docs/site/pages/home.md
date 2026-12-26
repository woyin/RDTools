## 为什么选择 RDTools

RDTools 是一个可自托管的研发项目管理平台：后端为 Go，前端为 React 19 + TypeScript，数据落在 PostgreSQL 17，缓存使用 Redis，并以单一容器镜像 `ghcr.io/woyin/rdtools-oss` 交付。项目采用 MIT 许可，全部源码、文档与流水线都在公开仓库中。

## 能力一览

- **核心协作**：事项、看板、迭代、RQL 查询与保存过滤器、四类节点追溯矩阵。
- **交付治理**：编码简报与交付证据、AI 影响诊断、组合风险总览、团队基线、风险干预与站内通知。
- **企业能力**：OIDC 单点登录、SCIM 2.0 同步、权限矩阵与审计日志、组织隔离（`strict` / `portfolio_logical`）。
- **成本与报告**：AI FinOps 成本与收益、周报 / 迭代复盘 / 试点报告。
- **工程化**：Docker sandbox 执行隔离、`/merge` 合并守卫、pre-push 守卫、Dependabot 与并行分片 CI。

完整清单与候选方向见[路线图与变更记录](docs/roadmap.html)。

## 发布与在线体验

首个版本 `v0.1.0` 已于 2026-12-26 发布，发行说明见 [GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.0)。固定版容器镜像 `ghcr.io/woyin/rdtools-oss:0.1.0` 可匿名拉取（单平台 `linux/amd64`；`arm64` 需模拟运行）。在线体验：[在线演示](https://woyin.github.io/RDTools/demo/)。

## 文档地图

| 目标 | 入口 |
| --- | --- |
| 本地一条命令体验 | [快速开始](docs/quickstart.html) |
| 浏览器内在线演示 | [演示入口](demo/) |
| 端到端流程地图 | [关键流程](docs/flows.html) |
| 生产部署与自动部署 | [部署](docs/deploy.html) |
| 流水线与合并守卫 | [CI 与交付流水线](docs/ci.html) |
| 治理与贡献方式 | [治理与贡献](docs/governance.html) |
| 漏洞上报与安全配置 | [安全](docs/security.html) |

## 架构速览

| 层 | 技术 | 位置 |
| --- | --- | --- |
| 后端 | Go 1.27，15 个 internal 包，9 个 cmd | `backend-go/` |
| 前端 | React 19、react-router 7、Vite 8、Tailwind 4 | `frontend/` |
| 数据 | PostgreSQL 17 + Redis | `compose.yaml` |
| 交付 | 单一镜像 + compose 验收旅程 | `.github/workflows/`、`deploy/` |

## 参与贡献

贡献流程、提交规范与合并纪律见[治理与贡献](docs/governance.html)；安全问题的私下上报方式见[安全](docs/security.html)。本门户为纯静态站点，不加载任何外部脚本、字体或跟踪代码。
