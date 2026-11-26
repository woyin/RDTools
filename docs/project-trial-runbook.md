# RDTools 本地试运行手册

## 两个实例的用途

本机同时维护两个互不干扰的 Compose 实例（不同项目名、不同数据卷、不同端口，均只监听 127.0.0.1）：

| 实例 | Compose 项目 | 端口 | 用途 | 环境文件 | 凭据文件 |
|---|---|---|---|---|---|
| 验收测试实例 | `rdtools-trial` | `127.0.0.1:18080` | 验收人按 runbook 做验收测试（`trial_post_deploy_check.mjs` 创建 TRIAL 项目与 TRIAL-1…TRIAL-7 等验收数据） | `deploy/local-trial.env` | `deploy/local-trial-credentials.txt` |
| 团队试运行实例 | `rdtools-pilot` | `127.0.0.1:18090` | 团队日常试用，干净数据（只有管理员账号，无任何预置/测试数据） | `deploy/pilot.env` | `deploy/pilot-credentials.txt` |

两个实例的密钥各自独立生成；命令务必带各自的 `-p` 项目名与 `--env-file`，不要交叉。原定的 `127.0.0.1:8080` 被其他项目（CloudWisePod 的容器，发布地址 `0.0.0.0:8080`）占用，两个实例都避开它；不要停止或改配不属于 RDTools 的服务来释放端口。

## 验收测试实例（18080）端口说明

本机试运行实例的实际访问地址是 **http://127.0.0.1:18080**（前端入口与 API 同源）。原定的 `127.0.0.1:8080` 已被其他项目（CloudWisePod 的容器，发布地址 `0.0.0.0:8080`）占用，因此本轮固定使用 18080，避免影响不属于 RDTools 的服务。

端口由 `deploy/local-trial.env` 中的 `RDTOOLS_PORT` 控制。如需修改端口（例如冲突解除后改回 `127.0.0.1:8080`）：

1. 编辑 `deploy/local-trial.env`，把 `RDTOOLS_PORT=127.0.0.1:18080` 改为目标地址（如 `RDTOOLS_PORT=127.0.0.1:8080`）。不要停止或改配其他项目的服务来释放端口。
2. 重建并重启实例：`docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d`（改 `RDTOOLS_PORT`/`RDTOOLS_PUBLIC_ORIGIN` 只是环境变量与端口映射变化，无需 `--build`；但必须用 `up -d` 重建容器，仅 `restart` 不会重读端口映射）。
3. 用新地址验证：`curl --fail http://127.0.0.1:8080/healthz` 与 `curl --fail http://127.0.0.1:8080/health/readiness`。

## 当前实测状态

本轮使用 Compose 项目 `rdtools-trial` 启动 PostgreSQL、Redis、backend、worker、frontend。数据库 readiness 与前端 `/healthz` 均返回 200；登录、创建项目 `TRIAL`、事项 `TRIAL-1`、生成 AI intake 草稿均成功，草稿记录的模型为 `cline-pass/glm-5.3-flash`。未灌入演示数据。

要求的 `127.0.0.1:8080` 当时被另一项目 CloudWisePod 的容器占用（其 Docker 发布地址是 `0.0.0.0:8080`）。为避免停止或更改其他项目，本次安全地将本机试运行实例绑定到 `127.0.0.1:18080`。清理冲突后，将 `deploy/local-trial.env` 中 `RDTOOLS_PORT` 改为 `127.0.0.1:8080`，再重建 backend，即可使用目标地址；不要通过停止不属于 RDTools 的服务来释放端口。

账号和随机密钥仅在被 Git 忽略、权限为 0600 的 `deploy/local-trial-credentials.txt`、`deploy/local-trial.env` 中。不要打印、复制到日志或提交这些文件。根 `.env` 提供模型配置，本手册不要求修改它。

## 数据位置

- PostgreSQL 命名卷：`rdtools-trial_postgres-data`，容器内 `/var/lib/postgresql/data`。
- 上传和交付附件命名卷：`rdtools-trial_uploads`，容器内 `/app/uploads`。
- 本次自定义格式数据库备份：`eval-artifacts/local-trial/postgres.dump`（被忽略，不进 Git）。
- 试运行使用独立 Compose 项目名 `rdtools-trial`，避免复用默认项目的既有 `rdtools_postgres-data` 卷。

## 启动、检查、停止

从仓库根目录执行；本机端口冲突解除后配置目标端口为 8080：

```sh
# 仅在端口冲突已由其所有者解决后设置为目标地址；不显示秘密，也不创建含密钥的备份副本
node -e 'const fs=require("fs"),p="deploy/local-trial.env";const lines=fs.readFileSync(p,"utf8").split(/\r?\n/).filter((x,i,a)=>i<a.length-1||x!=="").map(x=>x.startsWith("RDTOOLS_PORT=")?"RDTOOLS_PORT=127.0.0.1:8080":x);fs.writeFileSync(p,lines.join("\n")+"\n")'

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --build

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
curl --fail http://127.0.0.1:8080/healthz
curl --fail http://127.0.0.1:8080/health/readiness

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env logs -f --tail=200 backend worker postgres redis

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env stop
# 需要启动回来时

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env start
```

本轮端口冲突尚未解除时，实测地址为 `http://127.0.0.1:18080`，健康检查可用：

```sh
curl --fail http://127.0.0.1:18080/healthz
curl --fail http://127.0.0.1:18080/health/readiness
```

## 备份与恢复

备份命令会将数据库凭据留在容器环境中，不放入命令行参数或 shell 输出。备份文件应妥善保护并放在 Git 忽略的存储中：

```sh
mkdir -p eval-artifacts/local-trial
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-acl' \
  > eval-artifacts/local-trial/postgres.dump
```

恢复演练先创建隔离的空数据库，禁止向仍在写入的源数据库直接覆盖：

```sh
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env exec -T postgres \
  sh -c 'createdb -U "$POSTGRES_USER" rdtools_trial_restore'

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env exec -T postgres \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d rdtools_trial_restore --exit-on-error --no-owner --no-acl' \
  < eval-artifacts/local-trial/postgres.dump

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d rdtools_trial_restore -c "SELECT version_num FROM alembic_version"'
```

当前数据库密码由 Compose env 文件提供给服务；`docker compose exec` 内 shell 的 `POSTGRES_USER` 环境变量可用。上传卷需另行备份：停写后用临时容器归档 `rdtools-trial_uploads`，并在隔离卷恢复后校验文件哈希与数据库附件引用。Go 迁移与 schema 校验可直接运行隔离库回归（`TestPostgresEmptyHead` / `TestPostgresHistoricalDataToHead`），并用 `docs/ops/full-go/verify-compose.mjs` 核验整栈迁移与读写链路。

本轮实际数据库演练使用 `pg_dump --format=custom` 备份，再恢复到新建空库；源库与恢复库的 users/projects/work_items/ai_drafts 行数一致（各 1）。隔离应用 schema 演练也通过。实际数据备份保留在忽略路径 `eval-artifacts/local-trial/postgres.dump`。

## 升级

1. 备份数据库和 uploads，并确认备份可读、目标恢复空间充足。
2. 获取并审查目标版本代码；保存当前代码版本与镜像标识。
3. 先启动依赖并运行 `migrate` 服务执行 Go 迁移（88 个修订至 `20261120_0041`），再逐服务更新。先观察 `migrate` 完成状态与 `backend` readiness（`rdtools-server readiness`）。

```sh
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env pull
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env build --pull
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --no-deps migrate
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --no-deps backend worker scheduler mcp
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env logs --tail=200 backend worker
```

若升级验证失败，停止写入并按“恢复”流程在隔离项目/卷恢复；禁止未经明确恢复点批准覆盖生产卷。

## 重置或彻底移除本地试运行

以下命令不可逆地删除该隔离 Compose 项目的 PostgreSQL 与 uploads 数据；确认只针对 `rdtools-trial`，不要省略项目名：

```sh
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env down
# 只有明确要销毁所有试运行数据时执行：
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env down --volumes --remove-orphans
```

确认数据不再需要后，再由操作者手动删除本地忽略文件 `deploy/local-trial.env` 和 `deploy/local-trial-credentials.txt`；不要在共享终端打印凭据。
## 升级到当前代码（18080，保留数据卷）

在仓库根目录执行，先备份数据库（见上文），不执行 down 或删除卷，不操作其他项目：

```bash
cd /Users/woyin/Development/RDTools
SHA=$(git rev-parse HEAD)
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env build --build-arg GIT_COMMIT="$SHA" backend worker
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --no-deps --force-recreate backend worker
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
curl --fail http://127.0.0.1:18080/health/version
curl --fail http://127.0.0.1:18080/version.json
node scripts/trial_post_deploy_check.mjs
```

两个 commit 必须完整等于 `$SHA`；脚本交互输入试用账号密码（也支持 TRIAL_USERNAME/TRIAL_PASSWORD，不打印凭据），核对 TRIAL-1 至 TRIAL-7、D01、D02、T01。全部 PASS 才验收。设置页底部显示同一短 SHA。构建参数只在构建时注入，不以运行时 HEAD 假冒镜像版本。

## 团队试运行实例（18090，项目 `rdtools-pilot`）

用途：给团队日常试用，与 18080 验收实例完全隔离——独立项目名、独立数据卷（`rdtools-pilot_postgres-data`、`rdtools-pilot_uploads`）、独立密钥、只监听 `127.0.0.1:18090`，不导入任何演示或测试数据（数据库只有迁移结果与一个管理员账号）。不要对它运行 `scripts/trial_post_deploy_check.mjs`（会在库里创建验收测试数据）。

凭据与密钥位置（均被 Git 忽略、权限 0600，不要打印、复制到日志或提交）：`deploy/pilot.env`（JWT_SECRET、POSTGRES_PASSWORD、端口）、`deploy/pilot-credentials.txt`（管理员账号，`username=` / `password=` 格式）。管理员账号用镜像内置的 `rdtools-admin` 在 `backend` 容器内创建（密码经标准输入传入，不进命令行参数）：

```sh
printf '%s\n%s\n' "$PASS" "$PASS" | docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T backend \
  rdtools-admin create-admin --username pilot-admin \
  --email pilot-admin@example.com
```

日常启动、检查、停止（从仓库根目录执行；对比 18080 的命令只需替换项目名与 env 文件）：

```sh
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env up -d
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env ps
curl --fail http://127.0.0.1:18090/healthz
curl --fail http://127.0.0.1:18090/health/readiness
curl --fail http://127.0.0.1:18090/health/version
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env stop
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env start
```

升级到指定代码版本（保留数据卷；先备份，见上文备份命令，把项目名与 env 文件换成 pilot）：

```sh
SHA=$(git rev-parse HEAD)
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env build --build-arg GIT_COMMIT="$SHA" migrate backend worker scheduler mcp
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env up -d --no-deps migrate
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env up -d --no-deps --force-recreate backend worker scheduler mcp
```

彻底移除（不可逆删除 pilot 数据卷；确认只针对 `rdtools-pilot`，不要省略项目名）：

```sh
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env down --volumes --remove-orphans
```

## 团队可访问部署（内网地址、TLS、转发头信任、备份恢复演练）

本节只说明如何让团队成员从内网访问试运行实例，不修改仓库里的部署配置。`deploy/` 与 `compose.yaml` 保持原样；以下环境变量写在各自的 env 文件（`deploy/pilot.env`、`deploy/local-trial.env`）中，或由反向代理配置承担。

### 1. 内网地址与域名

- 当前两个实例只绑定回环地址（`RDTOOLS_PORT=127.0.0.1:18090` / `127.0.0.1:18080`）。只把回环地址告诉同事，他们无法访问；这是当前意图（仅本机验收）。
- 团队可访问的前提是有一个团队成员能解析并路由到的内网地址。两种做法：
  1. **内网域名 + 反向代理**（推荐）：在反向代理上为一个内网域名（例如 `rdtools.<内网域>`）配置上游 `127.0.0.1:18090`，并在内网 DNS 里登记该域名。实例仍只监听回环地址。
  2. **内网 IP 直连**：把 `RDTOOLS_PORT` 改成 `<内网IP>:18090`，此时实例直接暴露在局域网。端口映射变化必须用 `up -d` 重建容器，`restart` 不会重读端口映射。
- 改地址后必须同步 `RDTOOLS_PUBLIC_ORIGIN`（compose 用它设置后端的 CORS 允许来源，缺省 `http://127.0.0.1:8080`）。地址与来源不一致时，浏览器请求会被 CORS 拒绝——这也是“能登录但页面空白”的常见原因。示例（写进 env 文件，不要写在命令行里）：`RDTOOLS_PUBLIC_ORIGIN=https://rdtools.<内网域>`。
- 只给团队访问时，不要同时开放 18080 验收实例；两个实例相互隔离，混用会让验收数据与试用数据互相污染。

### 2. TLS

- 内网也建议全程 HTTPS：`RDTOOLS_PUBLIC_ORIGIN` 用 `https://`，由反向代理终止 TLS（证书可由内网 CA 签发），上游继续用 HTTP 连回环地址。
- 如果由内网 CA 签发证书，需要把根证书下发到成员设备，否则浏览器会报证书错误。不要用“点击继续访问”绕过：此时连接仍有 TLS 加密，但客户端无法验证服务器身份，可能连到冒充的主机并遭遇中间人攻击，凭据的安全性不再成立。
- 明文 HTTP 只允许在单机回环地址（`127.0.0.1`）上临时使用。
- 反向代理要转发 `Host`、`X-Forwarded-For`、`X-Forwarded-Proto`，否则后端生成的重定向与同源判断会与实际访问地址不符。

### 3. `FORWARDED_ALLOW_IPS` 信任边界

- 后端只信任来自 `FORWARDED_ALLOW_IPS` 列表内的代理转发头。compose 的缺省值是 `172.16.0.0/12`：它是 Docker 常用的私有网段，但列入信任集合的判据是“对端地址落在这个网段里”，与“是不是同一个 Docker 网络”无关。任何能以该网段地址连到本服务的对端都会被当成代理。
- 信任边界的含义（按 Uvicorn 的实际实现）：只有直接对端地址在列表内时才读取 `X-Forwarded-For`；读取后从**最右**一跳开始（最后追加的是最近一跳）跳过仍在信任集合内的地址，把第一个**不在**信任集合内的地址当作客户端 IP；整条链都在信任集合内时退回最左一跳。列表是 `*` 表示无条件信任，永远取最左一跳。直接对端不在列表内时，转发头被忽略，客户端 IP 取 TCP 对端地址。审计、日志、限流都依赖这个判断。
- 三条规则：
  1. 按**实际代理来源**收紧：把 `FORWARDED_ALLOW_IPS` 写成代理自身的 IP 或它真正所在的网段，不要沿用 `172.16.0.0/12` 这类宽网段，也不要用 `*`。
  2. 不要为了“让日志里的 IP 好看”而放宽到全网段：任意客户端都能伪造 `X-Forwarded-For`，从而污染审计与限流。
  3. 变更后在代理后面请求一次 `/healthz`，再看 backend 日志里的客户端 IP 是否为真实访问者地址；不是就说明信任边界配错了。
- 直连部署（不经反向代理）时把 `FORWARDED_ALLOW_IPS` 设为空或 `127.0.0.1`，不要保留 Docker 网段，避免内网客户端伪造转发头。

### 4. 备份与恢复演练（团队访问前必做一次）

顺序固定：备份 → 恢复到隔离的新库 → 比对行数 → 才允许团队开始写入。

```sh
# 1) 备份（凭据留在容器环境里，不进命令行参数与 shell 输出）
mkdir -p eval-artifacts/pilot
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-acl' \
  > eval-artifacts/pilot/postgres.dump

# 2) 恢复到隔离的新库（不要覆盖仍在写入的源库）
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'createdb -U "$POSTGRES_USER" rdtools_restore_check'
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d rdtools_restore_check --no-owner --no-acl' \
  < eval-artifacts/pilot/postgres.dump

# 3) 比对关键表行数（源库与恢复库必须一致）
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select (select count(*) from users), (select count(*) from projects), (select count(*) from work_items)"'
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d rdtools_restore_check -Atc "select (select count(*) from users), (select count(*) from projects), (select count(*) from work_items)"'

# 4) 演练通过后删除临时库
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T postgres \
  sh -c 'dropdb -U "$POSTGRES_USER" rdtools_restore_check'
```

- 演练也要覆盖 uploads 卷：`docker run --rm -v rdtools-pilot_uploads:/data -v "$PWD/eval-artifacts/pilot:/backup" alpine tar czf /backup/uploads.tgz -C /data .`，恢复时反向解包到新卷。
- 备份文件放在被 Git 忽略的路径（`eval-artifacts/`），权限 0600，不放进共享目录。
- 至少记录一次“备份时间、备份文件大小、恢复库行数比对结果、演练人”；没有演练记录的备份不算可恢复。
- 团队开始写入后，按固定节奏（例如每日）重复备份，并在每次升级前再备份一次（见上文升级流程）。
