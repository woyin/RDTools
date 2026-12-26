# 部署

生产部署只有一个制品：`ghcr.io/woyin/rdtools-oss` 镜像。流水线保证进入生产的每个提交都经过验证：

1. `CI` 在提交上通过（测试、静态门禁、E2E、镜像启动检查）。
2. `Container image` 构建镜像，用根目录的 `compose.yaml` 把整套服务跑起来并通过 `docs/ops/full-go/verify-compose.mjs` 的验收旅程，然后才发布 `sha-<前 7 位>`、`master`、`latest` 标签。
3. 默认分支的 `Container image` 在发布成功后调用 `CD`，传入已验收的提交 SHA。`CD` 先核对镜像清单确实包含 `linux/amd64` 与 `linux/arm64`，再调用部署 webhook，最后检查生产就绪、`/health/version` 报告的提交与请求的提交一致，以及 `/health` 报告的 application version 非空。手动构建和版本标签构建不会自动部署。

## 主机准备

主机需要 Docker 与 compose 插件。镜像发布到 GHCR 包 `ghcr.io/woyin/rdtools-oss`。

GHCR 包的可见性不继承仓库：个人账户首次发布的包默认是 private，匿名拉取会失败。仓库所有者已把 `ghcr.io/woyin/rdtools-oss` 的 visibility 改为 Public，因此现在可以匿名拉取。已发布的 `v0.1.0`、`v0.1.1` 镜像只有 `linux/amd64`；多架构构建（`linux/amd64` + `linux/arm64`）生效后由 `Container image` 发布的镜像才是双架构索引，并按 digest 附带 SPDX SBOM、证明与无密钥签名（见下文“版本口径与产物校验”）：

```sh
docker pull ghcr.io/woyin/rdtools-oss:0.1.1        # 固定到补丁版 v0.1.1（提交 807ca12）
docker pull ghcr.io/woyin/rdtools-oss:sha-807ca12   # 已验收提交 807ca12 的镜像
docker pull ghcr.io/woyin/rdtools-oss:0.1.0        # 固定到首个发布版 v0.1.0（提交 ecbcc47）
docker pull ghcr.io/woyin/rdtools-oss:sha-ecbcc47   # v0.1.0 对应提交 ecbcc47 的镜像
docker pull ghcr.io/woyin/rdtools-oss:latest        # 默认分支最新通过验收的构建
```

当前可用标签：`0.1.1`、`0.1`（指向最新 0.1.x，即 0.1.1）、`sha-807ca12`、`0.1.0`、`sha-ecbcc47`、`master`、`latest`。`v0.1.0`（2026-12-26，提交 `ecbcc47`）与补丁版 `v0.1.1`（2026-12-26，提交 `807ca12`）均已发布，发行说明见 <https://github.com/woyin/RDTools/releases/tag/v0.1.0> 与 <https://github.com/woyin/RDTools/releases/tag/v0.1.1>；生产环境建议固定到版本标签而非 `latest`。若包被改回 private 或遇到匿名拉取限制，主机先用有 `read:packages` 权限的令牌登录一次：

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
| `Release` 工作流 | GitHub Release，发行说明取自标签提交的 `CHANGELOG.md`（由 `.github/scripts/release-notes.mjs` 校验，不再自动生成） | 同上 |

重跑同一标签是幂等的：镜像标签按同一提交重建，已存在的 Release 保持不变（其说明不会被覆盖、删除或重新生成）。版本标签构建不会调用 `CD`，生产部署仍只由默认分支推送后的成功 `CI` 触发（见下文）。

## 版本口径与产物校验

四个版本面互不等价：

| 面 | 来源 | 标签构建 | 其他构建 |
|---|---|---|---|
| 发行版本 | 语义标签 `vX.Y.Z` 与镜像标签 | `X.Y.Z` | 无 |
| 应用版本（`/health` 的 `version`、`/version.json` 的 `version`、环境变量 `RDTOOLS_APP__VERSION`） | 构建参数 `APP_VERSION`；代码默认值是中性的 `0.0.0-dev` | `X.Y.Z` | `0.0.0-dev` |
| API 契约版本（`openapi.json` 的 `info.version`） | 仓库内的 OpenAPI 文档 | 不随标签变 | 不随标签变 |
| 提交追溯（`/health/version` 与 `/version.json` 的 `commit`） | 构建提交 SHA | 标签指向的提交 | 实际构建提交 |

部署后可以自行核对真实版本（`/health/version` 必须等于部署的提交，`/health` 的 `version` 不能为空；默认分支构建是 `0.0.0-dev`）：

```sh
curl -fsS http://127.0.0.1:8080/health/version   # {"commit":"<提交 SHA>"}
curl -fsS http://127.0.0.1:8080/health           # version 字段是应用版本
curl -fsS http://127.0.0.1:8080/version.json     # {"commit":"…","version":"…"}
```

镜像产物（多架构清单、SPDX SBOM、无密钥签名与证明）用 cosign 校验；证书身份与签发方固定为工作流身份，不是个人：

```sh
image=ghcr.io/woyin/rdtools-oss
ref=sha-<7 位提交>   # 或双架构生效后发布的版本标签
digest="$(docker buildx imagetools inspect "$image:$ref" --format '{{.Manifest.Digest}}')"
docker buildx imagetools inspect "$image:$ref" --raw \
  | jq -r '.manifests[] | "\(.platform.os)/\(.platform.architecture) \(.digest)"'
cosign verify \
  --certificate-identity-regexp '^https://github\.com/woyin/RDTools/\.github/workflows/container-images\.yml@refs/(heads/master|tags/v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$image@$digest"
cosign verify-attestation --type spdxjson \
  --certificate-identity-regexp '^https://github\.com/woyin/RDTools/\.github/workflows/container-images\.yml@refs/(heads/master|tags/v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$image@$digest"
```

SPDX SBOM 也作为工作流产物上传（`sbom-amd64-<7 位提交>` 与 `sbom-arm64-<7 位提交>`，保留 90 天）。`v0.1.0`、`v0.1.1` 是双架构与签名生效前的镜像，只有 `linux/amd64`，也没有签名或 SBOM。

`v0.1.0`（2026-12-26，提交 `ecbcc47`，Release：<https://github.com/woyin/RDTools/releases/tag/v0.1.0>）为首个版本；补丁版 `v0.1.1`（2026-12-26，提交 `807ca12`，Release：<https://github.com/woyin/RDTools/releases/tag/v0.1.1>）为依赖刷新与 CI 合并门禁加固，不含经证实的 CVE/GHSA 修复条目，也不含 API 或数据库迁移变更。变更记录见 [CHANGELOG.md](../CHANGELOG.md)。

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

公开仓库的 `master` 已启用规则集 `protect-master`（id `30555567`，enforcement=active，仅作用于 `refs/heads/master`，`bypass_actors=[]`，`current_user_can_bypass=never`），要求两个必需状态检查 `CI required` 与 `Dependency review required`，并含删除保护与禁止强推（non_fast_forward）规则；未满足必需检查的 PR 不能合并，文档类改动同样走 PR。另有两条约束：

- 在 PR 下评论 `/merge`（仅仓库所有者）：`Merge when green` 工作流等全部检查通过后才合并；可用 Secret `MERGE_TOKEN`（个人访问令牌）让合并自动触发后续流水线，否则工作流会自己为合并提交依次启动并等待 `CI`、`Container image` 和 `CD`：默认令牌发起的运行不会再联动后续工作流，所以这两级由守卫带上传入的 `commit` 手动触发，镜像工作流会先核对这次提交确有成功的 `CI`。
- 本地克隆执行一次 `git config core.hooksPath .githooks`：之后向 `master` 的推送若包含任何没有成功 `CI` 运行的提交会被拒绝。紧急情况用 `PUSH_UNVERIFIED=1 git push` 明确绕过。
