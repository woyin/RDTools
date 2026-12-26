# 部署

生产部署只有一个制品：`ghcr.io/woyin/rdtools-oss` 镜像。流水线保证进入生产的每个提交都经过验证：

1. `CI` 在提交上通过（测试、静态门禁、E2E、镜像启动检查）。
2. `Container image` 构建镜像，用根目录的 `compose.yaml` 把整套服务跑起来并通过 `docs/ops/full-go/verify-compose.mjs` 的验收旅程，然后才发布 `sha-<前 7 位>`、`master`、`latest` 标签。
3. 默认分支的 `Container image` 在发布成功后调用 `CD`，传入已验收的提交 SHA。`CD` 核对镜像标签后调用部署 webhook，再检查生产就绪。手动构建和版本标签构建不会自动部署。

## 主机准备

主机需要 Docker 与 compose 插件。镜像发布到 GHCR 包 `ghcr.io/woyin/rdtools-oss`。

GHCR 包的可见性不继承仓库：个人账户首次发布的包默认是 private，匿名拉取会失败。仓库所有者已把 `ghcr.io/woyin/rdtools-oss` 的 visibility 改为 Public，因此现在可以匿名拉取（已实测，单平台 `linux/amd64`；`arm64` 需模拟运行）：

```sh
docker pull ghcr.io/woyin/rdtools-oss:0.1.0        # 固定到首个发布版 v0.1.0（提交 ecbcc47）
docker pull ghcr.io/woyin/rdtools-oss:sha-ecbcc47   # 当前已验收提交 ecbcc47 的镜像
docker pull ghcr.io/woyin/rdtools-oss:latest        # 默认分支最新通过验收的构建
```

当前可用标签：`0.1.0`、`0.1`、`sha-ecbcc47`、`master`、`latest`。首个版本 `v0.1.0` 已于 2026-12-26 发布，发行说明见 <https://github.com/woyin/RDTools/releases/tag/v0.1.0>；生产环境建议固定到版本标签 `0.1.0` 而非 `latest`。若包被改回 private 或遇到匿名拉取限制，主机先用有 `read:packages` 权限的令牌登录一次：

```sh
echo "<token>" | docker login ghcr.io -u <github-user> --password-stdin
```

准备环境文件（权限 600），`compose.yaml` 需要的变量：

```sh
JWT_SECRET=<openssl rand -hex 32>
POSTGRES_PASSWORD=<数据库口令>
RDTOOLS_PORT=0.0.0.0:8080        # 对外监听地址
# 可选：RDTOOLS_AI__* 等其余配置见 compose.yaml
```

## 部署一个提交

```sh
RDTOOLS_IMAGE_TAG=sha-abc1234 deploy/deploy.sh --env-file /etc/rdtools/production.env
```

脚本拉取镜像、先跑迁移、重启全部服务，等到就绪探针通过才返回 0；失败时打印迁移与后端日志并以非 0 退出。

## 版本发布

版本标签 `vX.Y.Z`（可带 `-prerelease` 后缀）是发布标记，触发两条互不依赖的流水线，均不自动部署：

| 触发 | 产物 | 前提 |
|---|---|---|
| `Container image` 的版本标签路径 | `ghcr.io/woyin/rdtools-oss` 的 `X.Y.Z`、`X.Y`、`sha-<7>` 镜像标签 | 标签指向的提交在默认分支上，且已有该提交的成功 `CI` 推送运行 |
| `Release` 工作流 | GitHub Release 与自动生成的 Release Notes（按 `.github/release.yml` 分类） | 同上 |

重跑同一标签是幂等的：镜像标签按同一提交重建，已存在的 Release 保持不变。版本标签构建不会调用 `CD`，生产部署仍只由默认分支推送后的成功 `CI` 触发（见下文）。

首个版本 `v0.1.0` 已于 2026-12-26 发布（标签 `v0.1.0` 指向提交 `ecbcc47`，Release：<https://github.com/woyin/RDTools/releases/tag/v0.1.0>），`0.1.0`、`0.1`、`sha-ecbcc47` 镜像标签可匿名拉取（单平台 `linux/amd64`）；首版变更记录见 [CHANGELOG.md](../CHANGELOG.md)。

首个管理员：

```sh
docker compose --env-file /etc/rdtools/production.env exec backend rdtools-admin create-admin --username <name> --email <email>
```

## 接通自动部署

在仓库设置中添加：

| 位置 | 名称 | 内容 |
|---|---|---|
| Secrets | `DEPLOY_WEBHOOK_URL` | 主机上接收部署请求的地址 |
| Secrets | `DEPLOY_WEBHOOK_SECRET`（可选） | 校验 webhook 签名的共享密钥 |
| Variables | `PRODUCTION_URL` | 生产地址，CD 用它的 `/health/readiness` 做部署后检查 |

`CD` 发送 `POST`，正文例如 `{"repository":"woyin/RDTools","sha":"<完整提交>","image":"ghcr.io/woyin/rdtools-oss:sha-abc1234","workflow":"CD"}`；设置了密钥时带请求头 `X-RDTools-Signature: sha256=<正文的 HMAC-SHA256 十六进制>`。接收端校验签名后执行：

```sh
RDTOOLS_IMAGE_TAG="sha-${sha:0:7}" deploy/deploy.sh --env-file /etc/rdtools/production.env
```

在以上三项配置之前，`CD` 只确认镜像已发布，不部署。公开仓库若未配置这三项，部署 webhook 步骤直接跳过，公开 PR 也无法触发 `CD`：`Container image` 只接受本仓库默认分支推送的成功 `CI` 运行。

## 合并纪律

当前公开仓库的 `master` 尚未启用分支保护或 ruleset（GitHub Free 的私有仓库不能开分支保护），Merge 按钮不会拦截未通过的 PR。两条替代约束：

- 在 PR 下评论 `/merge`（仅仓库所有者）：`Merge when green` 工作流等全部检查通过后才合并；可用 Secret `MERGE_TOKEN`（个人访问令牌）让合并自动触发后续流水线，否则工作流会自己为合并提交依次启动并等待 `CI`、`Container image` 和 `CD`：默认令牌发起的运行不会再联动后续工作流，所以这两级由守卫带上传入的 `commit` 手动触发，镜像工作流会先核对这次提交确有成功的 `CI`。
- 本地克隆执行一次 `git config core.hooksPath .githooks`：之后向 `master` 的推送若包含任何没有成功 `CI` 运行的提交会被拒绝。紧急情况用 `PUSH_UNVERIFIED=1 git push` 明确绕过。
