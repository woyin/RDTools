# 本地一键快速体验（OSS03）

在宿主机上一条命令拉起整套 RDTools，仅绑定回环地址，使用随机安全凭据与合成演示数据，
不发起任何外部 AI/网络请求。

## 命令

```sh
scripts/quickstart.sh          # 构建并启动，健康检查通过后返回
scripts/quickstart-stop.sh     # 只停止并清理本 quickstart 栈（独立 Compose 项目）
scripts/quickstart-stop.sh --purge  # 额外删除仓库外的凭据文件
```

## 设计

- **复用现有架构**：直接叠加根目录 `compose.yaml`，本目录只提供 `compose.override.yaml`
  把后端端口改为 `127.0.0.1` 回环绑定，其余服务、卷、健康检查、镜像构建原样复用。
- **独立 Compose 项目**：`-p rdtools-quickstart`，`down -v` 只影响本项目，不碰其他栈。
- **默认回环**：`127.0.0.1:${RDTOOLS_PORT}`，默认端口 8080。
- **随机安全凭据**：首次启动用 `openssl rand -hex 32` 生成 PostgreSQL 口令、JWT 密钥与
  演示管理员口令，写入仓库外的 `~/.config/rdtools-quickstart/quickstart.env`（权限 600）。
  重复启动复用同一文件，凭据与数据保持不变。
- **无外发**：所有 AI provider 密钥留空，演示数据全部为合成内容。
- **幂等合成数据**：管理员账号与演示项目/工作项只在缺失时创建，重复启动不重复写入。
- **健康检查**：等待 `/health/readiness` 返回 200 后才报告就绪。

## 凭据位置

仓库外：`${RDTOOLS_QUICKSTART_HOME:-~/.config/rdtools-quickstart}/quickstart.env`（mode 600）。
文件内含 `QUICKSTART_ADMIN_USERNAME` / `QUICKSTART_ADMIN_PASSWORD`。请勿提交入库。

## 环境变量

- `RDTOOLS_QUICKSTART_HOME`：凭据目录，默认 `~/.config/rdtools-quickstart`。
- `RDTOOLS_QUICKSTART_PORT`：首次启动时的宿主机端口，默认 8080。
- `RDTOOLS_QUICKSTART_WAIT_SECONDS`：等待就绪的秒数上限，默认 600。
