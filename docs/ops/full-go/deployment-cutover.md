# 无 Python 部署切换与运维说明

状态：根 `Dockerfile`、根 `compose.yaml`、默认 CI/CD 及前端 E2E/类型生成均已切换为纯 Go + Node，仓库已移除遗留 `backend/`（0 个 `.py` 文件）。此目录中的 `Dockerfile`、`compose.candidate.yaml`、`ci.candidate.yaml` 保留为候选期参考，实际交付以根文件为准；同目录下的 `verify-compose.mjs` 与 `verify-live-ai.mjs` 为当前容器与真实模型冒烟验证脚本。最终验收证据与外部未测边界见 [final-acceptance.md](../../plans/2026-11-18-full-go/final-acceptance.md)。

根 Dockerfile 用独立 Node 构建阶段生成前端 static，再用 Go 构建 server、migrate、admin 和 mcp 四个二进制；运行镜像不包含 Node 构建环境。根文件固定已核对的官方Node和Alpine摘要。根API端口8000，候选文件的8082属于开发方案。运行镜像保留 Git、证书和时区数据。以非 root 用户运行。API、维护 worker、scheduler 和 MCP 独立进程；API 内部仍负责 email outbox。上传目录和编码工作区使用独立持久卷。

启动候选 compose 前，设置 `RDTOOLS_DATABASE__URL`、`RDTOOLS_POSTGRES_PASSWORD` 和 `RDTOOLS_AUTH__JWT_SECRET`。数据库 URL 的主机使用 postgres，数据库和用户名使用 rdtools。密码中的 URL 保留字符必须编码。不要把这些值写入仓库或验证日志。生产使用的 AI、SMTP、OAuth 和 MCP YAML 配置仍需按实际环境注入；当前候选文件未虚构 provider 凭据。

先执行只读配置校验：

```sh
docker compose -f docs/ops/full-go/compose.candidate.yaml config --no-interpolate --quiet
```

所有功能门禁完成后，才可构建并启动候选环境：

```sh
docker compose -f docs/ops/full-go/compose.candidate.yaml build
docker compose -f docs/ops/full-go/compose.candidate.yaml up -d
```

迁移服务须在启动各服务前成功执行 Go 的 88 版本历史迁移。已有数据升级必须先使用数据库备份，并复用已验收的迁移回归证据。回滚版本必须遵守 receipt/evidence/feedback 数据护栏，不能强制清空业务表。

## 切换前的必要证据

1. 真实 mounted HTTP 路由及 MCP 清单逐项闭环。注册成功只证明分派，不证明业务等效。
2. 所有执行任务都有真实处理器。包括 AI automation、agent/coding run、approval resume、report draft 和 integration delivery；不能以 pending、空回调或注册扩展测试代替处理完成。
3. 真库运行 Go 测试，确认没有因缺少数据库环境而 SKIP。对真实 Redis、SMTP 和本地模型协议上游分别保留日志。
4. 构建候选镜像，检查 Python 命令和包均不存在。运行 API、MCP、scheduler、worker、迁移和管理员命令；检查 subprocess 及 provider 适配器没有偷偷调用 Python。
5. 完成原有差分语料、前端 typecheck/lint/test 和纯 Go 核心旅程。浏览器使用候选 API，验证写入后读回、权限、幂等重放、失败回滚和进程重启恢复。
6. 验证部署依赖。尤其是编码代理所需的外部可执行文件、沙箱、仓库访问和工作区权限。当前 Dockerfile 尚未加入未交付的编码代理 CLI，不能声称编码执行已可部署。

CI 的最终切换应使用 Go setup/build/test、临时 PostgreSQL 和 Redis 服务、候选镜像 smoke test，以及现有前端检查。Python 差分参考实现可以保留为开发期显式工作流；默认交付、镜像和启动不得依赖它。所有门禁通过后再替换根部署与 CI 文件，保留可审阅的变更和准确退出码。
