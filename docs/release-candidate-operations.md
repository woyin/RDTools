# 候选环境运维与恢复规程

适用 RW-05 / RW-07。2026-10-02 核对 Compose、Dockerfile、入口脚本、Settings 和 nginx。这里只准备候选运行方式，不代表已部署到团队环境。验收、真实部署、目标域名、登录方式、运维负责人、规模及实际试点由用户后续负责，不阻塞本轮开发交付。

## 候选配置与启动

独立目录保存候选源码、版本/补丁哈希和私有环境文件（权限 0600），不复制现有 `.env`，不输出完整 `docker compose config`，其中可能包含密钥。Compose 项目名必须独立，端口不得占用共享环境。数据库密码若含 URL 保留字符须正确编码，建议用随机十六进制值。

```bash
# 从独立候选源码目录执行；candidate.env 由运维创建，不提交
chmod 600 candidate.env
docker compose --env-file candidate.env -p rdtools-candidate config --quiet
docker compose --env-file candidate.env -p rdtools-candidate up -d --build
docker compose --env-file candidate.env -p rdtools-candidate ps
```

必须设置 POSTGRES_PASSWORD、RDTOOLS_APP_SECRET_KEY、RDTOOLS_JWT_SECRET（三者独立随机生成）、RDTOOLS_PORT、RDTOOLS_PUBLIC_ORIGIN；WEB_CONCURRENCY 固定 1。公网入口须加 HTTPS、限定可信代理网段。生产关闭注册、debug 和 AI stub。标准 Compose 未提供编码 agent 所需 Docker daemon/workspace，保持该能力关闭。

用户已确认试点默认模型为 `z.ai/glm-5.3-flash`。独立 `candidate.env` 的模型示例如下，不含 endpoint 凭据、不修改现有 `.env`：

```dotenv
RDTOOLS_AI__PROVIDERS__OPENAI__MODEL=z.ai/glm-5.3-flash
WEB_CONCURRENCY=1
```

确认 endpoint/key/model、项目 AI 开关及预算后，用授权项目做真实请求；检查失败保留输入、未采纳无写入、预算拒绝和故障恢复。不得自动替换 `.env` 模型。

## 健康、身份与权限

nginx `/healthz` 仅证明前端进程。后端 readiness 只检测数据库，不能证明 Redis、worker 或模型可用。

```bash
docker compose --env-file candidate.env -p rdtools-candidate exec backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/readiness', timeout=3).read().decode())"
docker compose --env-file candidate.env -p rdtools-candidate exec redis redis-cli ping
docker compose --env-file candidate.env -p rdtools-candidate exec backend python -m app.cli create-admin --username admin --email admin@example.com
docker compose --env-file candidate.env -p rdtools-candidate logs --tail 100 backend worker
```

管理员密码通过交互输入。用管理员、项目成员、只读成员及项目外用户分别核对项目/事项/工时/附件/AI 访问；只读和项目外用户不能写入或读取不授权数据。保存状态码与对象编号，不保存 token/password。验证工作流、工作日、人员容量和依赖；自动化规则先停用，逐条检查授权范围及预览再启用。确认 worker 能处理一个受控任务，而非仅查看 running 状态。

## 配对备份与隔离恢复

停止所有业务写入（维护入口、停止 backend/worker），记录维护时间、源码版本、`alembic current`。密钥由独立密钥系统保管，不放入数据压缩包。Redis 是提示缓存，不是唯一数据源。

```bash
mkdir -p backup
chmod 700 backup
docker compose --env-file candidate.env -p rdtools-candidate stop backend worker
docker compose --env-file candidate.env -p rdtools-candidate exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-acl' > backup/database.dump
# backend 已停止仍可借助其挂载；限定候选项目，不硬编码卷名
candidate_backend=$(docker compose --env-file candidate.env -p rdtools-candidate ps -aq backend)
docker run --rm --volumes-from "$candidate_backend":ro -v "$PWD/backup":/backup alpine:3.21 tar czf /backup/uploads.tar.gz -C /app/uploads .
shasum -a 256 backup/database.dump backup/uploads.tar.gz > backup/SHA256SUMS
```

隔离恢复示例（`restore.env` 必须使用隔离端口/密钥，且源码为备份对应版本）：

```bash
shasum -a 256 -c backup/SHA256SUMS
docker compose --env-file restore.env -p rdtools-restore up -d postgres
# 等 postgres healthy 后恢复；新库中执行，禁止指向已有共享项目
docker compose --env-file restore.env -p rdtools-restore exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error --no-owner --no-acl' < backup/database.dump
docker compose --env-file restore.env -p rdtools-restore create backend
restore_backend=$(docker compose --env-file restore.env -p rdtools-restore ps -aq backend)
docker run --rm --volumes-from "$restore_backend" -v "$PWD/backup":/backup:ro alpine:3.21 tar xzf /backup/uploads.tar.gz -C /app/uploads
docker compose --env-file restore.env -p rdtools-restore up -d
```

恢复只能先到全新隔离项目/库/卷，保持旧环境停止写入。隔离项目使用不同项目名、端口和密钥；启动 postgres 后将 dump 输入 `pg_restore --exit-on-error --no-owner --no-acl`，使用对应 POSTGRES_USER/POSTGRES_DB。通过隔离 backend 容器挂载恢复 uploads，再启动对应版本 backend/worker/frontend。核对迁移版本、项目/事项/工时/依赖/权限计数、附件哈希、引用和授权下载；失败不转向正式库。正式恢复需明确停机、恢复点和新产生数据的处理方案，不执行盲目覆盖。

可运行不读取 `.env`、不接受数据库 URL 的安全工具：

```bash
python3 backend/scripts/verify_backup_restore.py
```

`--application-schema` 模式会使用本机已存在的 `rdtools-backend:latest` 镜像依赖，挂载当前 backend 源码只读，执行真实 Alembic 升级及代表性 ORM 合成数据（用户、项目、看板/状态、父子事项、依赖、工时、AI 草稿及附件引用），恢复后逐表摘要、约束、索引、迁移版本及附件引用比对。它不构建或拉取镜像，依赖镜像缺失时报错，不连接外部数据库。

```bash
python3 backend/scripts/verify_backup_restore.py --application-schema
```

该工具使用 network=none、tmpfs PostgreSQL 17 容器，恢复两条合成关联记录及附件字节，结束移除自身容器。它验证逻辑 dump/restore 和附件归档方法，不能替代应用完整 schema 或目标环境恢复演练。

## 升级与回退边界

保留旧源码/镜像标识和备份；先在隔离环境升级。backend 入口自动执行 `alembic upgrade head`，启动前须审阅每条迁移。升级失败时停止写入并保留故障日志。仅当旧代码兼容新 schema 才能单独回退镜像；`alembic downgrade -1` 不能普遍保证数据无损，也不是默认生产回退动作。需回到旧 schema 时，在隔离库恢复配对备份及旧镜像，核对升级后的新增数据并迁移/对账后，由运维执行正式切换。数据库、uploads、版本必须对应，不能丢弃新增工时或附件。

## 规模与外部入口

目标用户数、并发、项目数、一年事项/工时/附件量、资源配额、HTTP/浏览器指标及观察窗口尚未提供。既有处理器基准只作为工程证据，不能声称满足团队规模。明确目标后在专用可丢弃 PostgreSQL 用现有 `benchmark_core.py` 及代表性 HTTP/浏览器并发测试；本规程不擅自创建 5 万压力档，也不连接正式数据库。

用户后续启动 L01 时检查：验收人签署、目标环境身份/权限与备份恢复检查、已确认模型配置、目标规模边界、实际项目及负责人。团队使用记录和 L01/L02 签署见[试运行规程](project-trial-runbook.md)。

## 本轮隔离演练记录（2026-10-02）

已实际运行 `python3 backend/scripts/verify_backup_restore.py`，network=none 的 PostgreSQL 17 临时容器中两条合成记录 dump/restore 后逐字段相同，附件归档恢复后字节相同；工具退出 0，耗时 1.52 秒，自身容器已删除。附件 SHA256：`fd83fe2832b6955d492cd51f23df00142c5f3c1778dc93cdf173dcb0db39291d`。备份文件包含 PostgreSQL 元数据，dump SHA 仅标识本次临时备份，不作为跨运行一致性要求。随后新增恢复后的主键/外键数量核对并重跑，同样退出 0、耗时 1.70 秒，恢复约束数量为 2；`docker ps -a --filter name=rdtools-restore-drill` 无残留容器。

这份结果仅证明合成数据备份方法；正式部署、应用全库恢复、目标规模验证和人员签署由用户后续执行，未宣称完成。

## 应用 schema 恢复演练（2026-10-02）

`--application-schema` 已真实运行当前迁移和现有默认工作流/看板 helper，恢复比对通过：113 张表全部逐表记录数与规范 JSON 摘要一致，410 条约束及索引一致；包含用户 1、项目 1、父子事项 2、依赖 1、工时 1、AI 草稿 1、附件引用 1、看板 1/列 4、工作流状态 7、迁移版本记录 1。附件引用指向恢复后的事项，附件恢复字节 SHA 与前述一致。首次成功运行耗时 22.22 秒；最终脚本补齐迁移版本/总记录输出后重跑成功，耗时 15.40 秒，21 条总记录，迁移版本 `20261001_0034`，自身容器无残留。

验证器开发期间发现 JSON 文本键序及 PostgreSQL CHECK varchar 数组转 text 的重解析表达差异；已以 JSON 规范序列化及严格限定的等价数组 cast 规范化解决，不忽略约束、不修改产品或迁移。该证据覆盖实际 RDTools schema 和合成代表记录，不代表真实客户全库或目标环境。
