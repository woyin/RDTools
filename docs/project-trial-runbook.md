# RDTools 本地试运行手册

## 两个实例的用途

本机同时维护两个互不干扰的 Compose 实例（不同项目名、不同数据卷、不同端口，均只监听 127.0.0.1）：

| 实例 | Compose 项目 | 端口 | 用途 | 环境文件 | 凭据文件 |
|---|---|---|---|---|---|
| 验收测试实例 | `rdtools-trial` | `127.0.0.1:18080` | 验收人按 runbook 做验收测试（`trial_post_deploy_check.py` 创建 TRIAL 项目与 TRIAL-1…TRIAL-7 等验收数据） | `deploy/local-trial.env` | `deploy/local-trial-credentials.txt` |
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

要求的 `127.0.0.1:8080` 当时被另一项目 CloudWisePod 的容器占用（其 Docker 发布地址是 `0.0.0.0:8080`）。为避免停止或更改其他项目，本次安全地将本机试运行实例绑定到 `127.0.0.1:18080`。清理冲突后，将 `deploy/local-trial.env` 中 `RDTOOLS_PORT` 改为 `127.0.0.1:8080`，再重建 frontend，即可使用目标地址；不要通过停止不属于 RDTools 的服务来释放端口。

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
python3 -c 'from pathlib import Path; p=Path("deploy/local-trial.env"); s=p.read_text(); p.write_text("\\n".join("RDTOOLS_PORT=127.0.0.1:8080" if x.startswith("RDTOOLS_PORT=") else x for x in s.splitlines())+"\\n")'

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --build

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
curl --fail http://127.0.0.1:8080/healthz
curl --fail http://127.0.0.1:8080/health/readiness

docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env logs -f --tail=200 backend worker frontend postgres redis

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

当前数据库密码由 Compose env 文件提供给服务；`docker compose exec` 内 shell 的 `POSTGRES_USER` 环境变量可用。上传卷需另行备份：停写后用临时容器归档 `rdtools-trial_uploads`，并在隔离卷恢复后校验文件哈希与数据库附件引用。仓库另有隔离演练脚本：

```sh
cd backend && uv run python scripts/verify_backup_restore.py --application-schema
```

此脚本验证应用 schema/约束/索引及合成附件引用，不替代目标实例备份策略。

本轮实际数据库演练使用 `pg_dump --format=custom` 备份，再恢复到新建空库；源库与恢复库的 users/projects/work_items/ai_drafts 行数一致（各 1）。隔离应用 schema 演练也通过。实际数据备份保留在忽略路径 `eval-artifacts/local-trial/postgres.dump`。

## 升级

1. 备份数据库和 uploads，并确认备份可读、目标恢复空间充足。
2. 获取并审查目标版本代码；保存当前代码版本与镜像标识。
3. 先启动依赖并执行迁移，再逐服务更新。标准 backend entrypoint 启动时会执行 Alembic upgrade；先观察 backend 日志及 readiness。

```sh
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env pull
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env build --pull
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --no-deps backend worker frontend
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env logs --tail=200 backend worker frontend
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
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env build --build-arg GIT_COMMIT="$SHA" backend worker frontend
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env up -d --no-deps --force-recreate backend worker frontend
docker compose -p rdtools-trial --env-file .env --env-file deploy/local-trial.env ps
curl --fail http://127.0.0.1:18080/health/version
curl --fail http://127.0.0.1:18080/version.json
python3 scripts/trial_post_deploy_check.py
```

两个 commit 必须完整等于 `$SHA`；脚本交互输入试用账号密码（也支持 TRIAL_USERNAME/TRIAL_PASSWORD，不打印凭据），核对 TRIAL-1 至 TRIAL-7、D01、D02、T01。全部 PASS 才验收。设置页底部显示同一短 SHA。构建参数只在构建时注入，不以运行时 HEAD 假冒镜像版本。

## 团队试运行实例（18090，项目 `rdtools-pilot`）

用途：给团队日常试用，与 18080 验收实例完全隔离——独立项目名、独立数据卷（`rdtools-pilot_postgres-data`、`rdtools-pilot_uploads`）、独立密钥、只监听 `127.0.0.1:18090`，不导入任何演示或测试数据（数据库只有迁移结果与一个管理员账号）。不要对它运行 `scripts/trial_post_deploy_check.py`（会在库里创建验收测试数据）。

凭据与密钥位置（均被 Git 忽略、权限 0600，不要打印、复制到日志或提交）：`deploy/pilot.env`（SECRET_KEY、JWT_SECRET、POSTGRES_PASSWORD、端口）、`deploy/pilot-credentials.txt`（管理员账号，`username=` / `password=` 格式）。管理员账号用 `backend/scripts/create_admin_user.py` 在 backend 容器内创建（密码从凭据文件读入 shell 变量，不进命令行历史）：

```sh
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env exec -T backend \
  python scripts/create_admin_user.py create --username pilot-admin \
  --email pilot-admin@example.com --password "$PASS" --role admin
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
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env build --build-arg GIT_COMMIT="$SHA" backend worker frontend
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env up -d --no-deps --force-recreate backend worker frontend
```

彻底移除（不可逆删除 pilot 数据卷；确认只针对 `rdtools-pilot`，不要省略项目名）：

```sh
docker compose -p rdtools-pilot --env-file .env --env-file deploy/pilot.env down --volumes --remove-orphans
```
