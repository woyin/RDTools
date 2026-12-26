# RDTools

![RDTools](docs/assets/brand/rdtools-logo-horizontal.svg)

[![CI](https://github.com/woyin/RDTools/actions/workflows/ci.yml/badge.svg)](https://github.com/woyin/RDTools/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**自托管的 AI4Coding 研发管理平台**：Go 后端（`backend-go/`）+ React 19/TypeScript 前端（`frontend/`）+ PostgreSQL 17，单一容器镜像，可在本机或自己的服务器上运行。仓库发布源码与容器镜像，不提供托管服务。

English: [README.en.md](README.en.md)

## 定位与范围

RDTools 把研发事项、迭代、看板、验收追溯与 AI 辅助治理放在同一套自托管平台里。界面中的 AI4Coding 治理覆盖规格门禁、完成定义（DoD）门禁、AI 影响诊断、成本与收益观测；未配置模型提供方时，AI 面板保持「AI 服务未配置」的真实状态，不调用外部 AI 服务。

仓库只包含源码、文档、测试与流水线定义：没有真实项目数据、真实人员资料、凭据或生产环境。

## 能力概览

| 领域 | 已落地能力 |
| --- | --- |
| 事项与计划 | 事项（工作项）、迭代、项目看板与 WIP 上限、我的工作、RQL 查询与保存过滤器 |
| 验收与追溯 | 验收标准、证据登记、四类节点追溯矩阵、规格门禁与 DoD 门禁、事项流转治理 |
| AI4Coding 治理 | 编码简报与交付证据、独立 AI 评审、AI 影响与流程诊断、团队基线、成本与收益（FinOps）、组合风险总览、管理助手 |
| 企业安全与运维 | OIDC 单点登录、SCIM 2.0 同步、权限矩阵与审计日志、组织隔离、异常中心、系统健康、Agent 运行追踪 |
| 集成与自动化 | MCP 服务（`rdtools-mcp`）、GitHub 集成与交付证明、自动化规则与站内通知、Docker sandbox 执行隔离（`local` / `docker`） |
| 工程化 | 分片 CI、`/merge` 合并守卫、pre-push 守卫、Dependabot、容器镜像与 Release 工作流、文档门户与公开演示 |

## 截图

以下截图来自本机隔离快速体验栈（`rdtools-quickstart`）的真实运行页面，数据全部为合成内容（合成项目 `DEMO`、合成账号 `demo-admin@example.test`）；复拍脚本会幂等补齐 1 个合成迭代与 10 条合成事项。未做页面伪造，复拍方法见 [docs/assets/screenshots/README.md](docs/assets/screenshots/README.md)。

| 登录页 | 我的工作 |
| --- | --- |
| ![登录页](docs/assets/screenshots/01-login.png) | ![我的工作](docs/assets/screenshots/02-my-work.png) |

| 事项池与 RQL 筛选 | 项目看板 |
| --- | --- |
| ![事项池](docs/assets/screenshots/03-work-items.png) | ![项目看板](docs/assets/screenshots/04-board.png) |

![AI4Coding 双闸门治理](docs/assets/screenshots/05-ai-governance.png)

## 快速体验（复制即用）

前置：Docker 与 Compose v2、`bash`、`curl`、`jq`、`openssl`。

```sh
scripts/quickstart.sh
```

- 启动后访问 <http://127.0.0.1:8080>：仅绑定回环地址（`deploy/quickstart/compose.override.yaml` 把后端端口映射改为 `127.0.0.1:${RDTOOLS_PORT}->8000`）。
- 演示管理员账号为 `demo-admin`，口令与数据库/JWT 密钥在首次启动时随机生成并写入仓库外 `~/.config/rdtools-quickstart/quickstart.env`（权限 600），请勿提交入库。
- 幂等写入合成数据：项目 `DEMO`「演示项目（合成）」与 2 条合成工作项（需求 + 缺陷）；重复启动不重复写入。
- 所有 AI provider 密钥留空：不发起外部 AI/网络请求，AI 面板显示未配置提示。
- 健康检查：等待 `/health/readiness` 返回 200 后才报告就绪。

停止与清理：

```sh
scripts/quickstart-stop.sh          # 只停止并删除 rdtools-quickstart 项目的卷与网络
scripts/quickstart-stop.sh --purge  # 同时删除仓库外的凭据文件
```

细节与可用环境变量（`RDTOOLS_QUICKSTART_HOME`、`RDTOOLS_QUICKSTART_PORT`、`RDTOOLS_QUICKSTART_WAIT_SECONDS`）见 [deploy/quickstart/README.md](deploy/quickstart/README.md)。

### 容器镜像（GHCR）

`ghcr.io/woyin/rdtools-oss` 已设为 Public，可匿名拉取（单平台 `linux/amd64`，已实测；`arm64` 需模拟运行）：

```sh
docker pull ghcr.io/woyin/rdtools-oss:0.1.1        # 固定到补丁版 v0.1.1（提交 807ca12）
docker pull ghcr.io/woyin/rdtools-oss:sha-807ca12   # 固定到已验收提交 807ca12
docker pull ghcr.io/woyin/rdtools-oss:0.1.0        # 固定到首个发布版 v0.1.0（提交 ecbcc47）
docker pull ghcr.io/woyin/rdtools-oss:sha-ecbcc47   # 固定到已验收提交 ecbcc47（v0.1.0）
docker pull ghcr.io/woyin/rdtools-oss:latest        # 默认分支最新通过验收的构建
```

当前可用标签：`0.1.1`、`0.1`（指向最新 0.1.x，即 0.1.1）、`sha-807ca12`、`0.1.0`、`sha-ecbcc47`、`master`、`latest`。`v0.1.0`（2026-12-26，提交 `ecbcc47`）与补丁版 `v0.1.1`（2026-12-26，提交 `807ca12`）均已发布，发行说明见 <https://github.com/woyin/RDTools/releases/tag/v0.1.0> 与 <https://github.com/woyin/RDTools/releases/tag/v0.1.1>；`v0.1.1` 为依赖刷新与 CI 合并门禁加固，不含经证实的 CVE/GHSA 修复条目，也不含 API 或数据库迁移变更。

## 文档与演示入口

线上地址：文档门户 <https://woyin.github.io/RDTools/> · 在线体验（公开演示） <https://woyin.github.io/RDTools/demo/>（均已上线，匿名访问 200）。

### 公开演示（浏览器内合成数据）

演示是独立静态应用：不连接后端、不需要登录、不调用真实 AI、无外部网络请求；修改保存在浏览器 `localStorage`（命名空间 `rdtools-demo:v1`），可一键重置。

```sh
cd frontend
npm ci
DEMO_OUT=/tmp/rdtools-demo node node_modules/vite/bin/vite.js build --config demo/vite.config.js
DEMO_OUT=/tmp/rdtools-demo node node_modules/vite/bin/vite.js preview --config demo/vite.config.js --port 4174
# 浏览器打开 http://localhost:4174/RDTools/demo/
```

演示范围与验收脚本见 [frontend/demo/README.md](frontend/demo/README.md)。

### 文档门户

与 `.github/workflows/pages.yml` 相同的完整拼装（文档门户 + 演示），本地预览：

```sh
cd frontend
npm ci
DEMO_OUT=/tmp/rdtools-demo-app node node_modules/vite/bin/vite.js build --config demo/vite.config.js
cd ..
node scripts/build-oss-site.mjs --out /tmp/rdtools-oss-site --stitch /tmp/rdtools-pages/dist-demo --demo-app /tmp/rdtools-demo-app
mkdir -p /tmp/rdtools-preview && ln -sfn /tmp/rdtools-pages/dist-demo /tmp/rdtools-preview/RDTools
cd /tmp/rdtools-preview && python3 -m http.server 8099
# 浏览器打开 http://127.0.0.1:8099/RDTools/（文档）与 http://127.0.0.1:8099/RDTools/demo/（演示）
```

只预览文档门户可运行 `node scripts/build-oss-site.mjs --out /tmp/rdtools-site`，但该产物不含 `demo/`，演示入口会 404；完整拼装与部署目录见 [docs/site/README.md](docs/site/README.md)。

`.github/workflows/pages.yml` 将文档门户与公开演示发布到 GitHub Pages，现已上线（匿名访问均返回 200）：文档门户 <https://woyin.github.io/RDTools/>，公开演示 <https://woyin.github.io/RDTools/demo/>。文档页为 `/RDTools/docs/<slug>.html`（`overview`、`quickstart`、`demo`、`flows`、`transition`、`rql`、`coding-governance`、`deploy`、`ci`、`governance`、`security`、`roadmap`、`en`），站内检索索引为 `/RDTools/search-index.json`。每次 `master` 推送自动重建；门户源码与拼装说明见 [docs/site/README.md](docs/site/README.md)。

## 架构

![RDTools 架构图](docs/assets/brand/rdtools-architecture.svg)

单一镜像（根目录 `Dockerfile`）构建四个二进制：`rdtools-server`、`rdtools-migrate`、`rdtools-admin`、`rdtools-mcp`。根目录 `compose.yaml` 定义以下服务：

| 服务 | 作用 |
| --- | --- |
| `postgres` | PostgreSQL 17（`pgvector/pgvector:pg17`），数据卷持久化 |
| `redis` | 事件与队列缓存（`redis:7-alpine`） |
| `migrate` | 一次性迁移，执行 `rdtools-migrate up --target head` |
| `backend` | API 服务（`rdtools-server api`），默认发布 `8080:8000` |
| `worker` | 后台任务执行（`rdtools-server worker`） |
| `scheduler` | 定时调度（`rdtools-server scheduler`） |
| `mcp` | MCP 服务（`rdtools-mcp --transport http`，容器内 8081，compose 未对外发布端口） |

## 配置界限

| 配置 | 默认 | 边界与说明 |
| --- | --- | --- |
| `JWT_SECRET`（或 `RDTOOLS_AUTH__JWT_SECRET`）、`POSTGRES_PASSWORD` | 无默认，compose 缺失即报错 | 部署时自行生成（如 `openssl rand -hex 32`）；不要写入仓库 |
| `RDTOOLS_PORT` | `8080`，compose 映射 `0.0.0.0:8080→8000` | 对外监听地址与 TLS 反代由部署者负责；快速体验脚本改为 `127.0.0.1` 回环 |
| `RDTOOLS_AUTH__ALLOW_REGISTRATION` | `false`（compose 固定） | 默认无自助注册；首个管理员用 `rdtools-admin create-admin` 创建（见 [deploy/README.md](deploy/README.md)） |
| `RDTOOLS_AI__OPENAI__*` / `RDTOOLS_AI__ANTHROPIC__*` / `RDTOOLS_AI__GOOGLE__*` 密钥 | 空 | 留空时不调用外部 AI；填写后会产生真实外部请求与费用 |
| `RDTOOLS_AI__PRICING` | 未配置 | 未知模型成本保持 unknown，不按 0 计；预算拒绝码与格式见 [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) |
| OIDC / SCIM 相关环境变量 | 未配置即关闭 | 配置项、迁移顺序与回滚守卫见 [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) |
| `RDTOOLS_CONFIG__DOTENV_PATH` | 未设置 | 仅显式设置才读取本地 `.env`；`production` 环境拒绝 |
| `DEPLOY_WEBHOOK_URL`、`DEPLOY_WEBHOOK_SECRET`、`PRODUCTION_URL` | 未配置 | CD 只确认镜像已发布，不执行部署；配置后才会调用你的 webhook |
| `RDTOOLS_FEATURES__<NAME>` | 全部 `false` | 可选模块默认关闭，设为 `true` 开启；非布尔值启动报错 |

可选模块开关名称（`backend-go/internal/config/features.go`）：`INSIGHTS`、`REPOS`、`TRACEABILITY`、`GANTT`、`LEAN_KANBAN`、`AI_AGENT`、`AI_SDLC`、`FIVE_WHYS`、`VALUE_MAP`、`PM_ASSESSMENT`、`PROCESSES`、`DEFECT_ANALYSIS`、`CUSTOM_DASHBOARD`、`METRICS`。

## Verify

本地验证命令：

```sh
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```

`go test ./...` 需要 `RDTOOLS_TEST_DATABASE_URL` 与 `RDTOOLS_TEST_REDIS_URL`；缺少时普通测试会失败并提示缺失变量，`go test -short ./...` 是纯静态运行。

仓库守卫与文档站测试：

```sh
node --test .github/scripts/*.test.mjs scripts/build-oss-site.test.mjs
```

## 项目状态与边界

- **版本与发布**：`v0.1.0`（2026-12-26，提交 `ecbcc47`，[GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.0)）为首个版本；补丁版 `v0.1.1`（2026-12-26，提交 `807ca12`，[GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.1)）刷新前后端与基础镜像依赖并加固 CI 合并门禁，不宣称为特定漏洞修复；[CHANGELOG.md](CHANGELOG.md) 记录两版变更。后续 `vX.Y.Z` 标签会触发版本镜像与 Release 工作流，前提是标签提交已在默认分支通过 `CI`（见 [docs/ci.md](docs/ci.md)）。
- **容器镜像**：工作流固定发布 `ghcr.io/woyin/rdtools-oss`；该 GHCR 包已设为 Public，可匿名拉取（见上文「容器镜像（GHCR）」）。当前可用标签 `0.1.1`、`0.1`、`sha-807ca12`、`0.1.0`、`sha-ecbcc47`、`master`、`latest`，镜像仅提供 `linux/amd64` 单平台。个人账户首次发布的 GHCR 包默认私有且可见性不继承仓库，改为 Public 后匿名拉取才可用（见 [deploy/README.md](deploy/README.md)）。
- **部署**：仓库不包含任何真实生产环境、凭据或数据；自动部署仅在你自己配置 webhook 后生效。
- **Pages**：GitHub Pages 已启用，文档门户 <https://woyin.github.io/RDTools/> 与演示 <https://woyin.github.io/RDTools/demo/> 均已上线（匿名访问 200）。
- **数据**：仓库内的测试、截图与演示数据全部为合成内容。

## 交付流水线

每个 PR 运行 `CI`：Go build/vet 与静态门禁、五路 PostgreSQL 分片测试、前端门禁与测试、Docker sandbox 集成测试、用根 `compose.yaml` 启动交付镜像，以及三路浏览器 E2E。默认分支推送通过 `CI` 后才发布镜像；版本标签发布与 Release 见 [docs/ci.md](docs/ci.md)。`master` 已启用规则集 `protect-master`（id `30555567`，active，仅作用于 `refs/heads/master`，`bypass_actors=[]`），要求必需检查 `CI required` 与 `Dependency review required`，并禁止删除与强推；PR 下由仓库所有者评论 `/merge` 触发合并守卫；本地推送前可用 `.githooks/pre-push` 拒绝没有成功 `CI` 的提交（`git config core.hooksPath .githooks`）。每个工作流都映射在 [docs/ci.md](docs/ci.md)，生产部署与回滚见 [deploy/README.md](deploy/README.md)。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [docs/ci.md](docs/ci.md) | 工作流地图、CI 任务、缓存、合并与失败排查 |
| [docs/rql.md](docs/rql.md) | RQL 查询语言语法与端点 |
| [docs/transition-governance.md](docs/transition-governance.md) | 事项流转、规格门禁与看板 WIP 容量 |
| [docs/coding-governance.md](docs/coding-governance.md) | 编码简报、交付证据、AI 影响诊断与治理观测 |
| [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) | 迁移顺序、OIDC/SCIM、AI 定价与本地 .env 配置 |
| [deploy/README.md](deploy/README.md) | 生产部署、版本发布与自动部署配置 |
| [deploy/quickstart/README.md](deploy/quickstart/README.md) | 本地一键快速体验 |
| [docs/site/README.md](docs/site/README.md) | 文档门户构建与 Pages 拼装 |
| [frontend/demo/README.md](frontend/demo/README.md) | 公开演示范围、构建与验收 |
| [docs/assets/brand/README.md](docs/assets/brand/README.md) | 品牌资产规范与调色板 |
| [docs/assets/screenshots/README.md](docs/assets/screenshots/README.md) | 截图清单与复拍方法 |
| [ROADMAP.md](ROADMAP.md) / [CHANGELOG.md](CHANGELOG.md) | 已落地与候选方向 / 变更记录 |

## 贡献与社区

- 贡献流程、提交与 PR 规范见 [CONTRIBUTING.md](CONTRIBUTING.md)；使用 [.github/ISSUE_TEMPLATE/](.github/ISSUE_TEMPLATE/) 与 [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md)。
- 治理与维护者现状见 [GOVERNANCE.md](GOVERNANCE.md)（当前由仓库所有者 `woyin` 维护；尚无独立 Code of Conduct 文件）。
- 安全问题按 [SECURITY.md](SECURITY.md) 私下报告：不要在公开 issue、PR 或提交中披露漏洞细节。GitHub 私有漏洞上报（Private vulnerability reporting）已启用，可直接使用；细节见 [SECURITY.md](SECURITY.md)。
- 请将 Git author email 设为 GitHub noreply 地址（如 `ID+woyin@users.noreply.github.com`），不要提交真实数据、密钥、个人邮箱或本机绝对路径。
- 路线与变更见 [ROADMAP.md](ROADMAP.md) 与 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

RDTools 以 [MIT License](LICENSE) 发布。Copyright (c) 2026 woyin。第三方依赖遵循各自许可证，依赖清单见 `backend-go/go.mod` 与 `frontend/package.json`。
