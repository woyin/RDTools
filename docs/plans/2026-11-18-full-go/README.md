# RDTools 全量 Go 迁移

状态：**全量迁移已完成并彻底脱离 Python**（遗留 `backend/` 与残余 `.py` 文件已全部移除，仓库 0 个 `.py` 文件；原有 `backend/uploads` 已备份至 `~/.local/share/rdtools-legacy-backup/backend-uploads-20261120`）。移除 `backend/` 后的 Go 全包真库回归、537/537 路由门禁、零 Python 类型生成与前端构建/328 测试、43/43 纯 Go Chromium E2E、真实根镜像（零 Python）、15 项根 compose 旅程与真实云端模型容器冒烟全部通过。准确结果与外部未测边界见 [final-acceptance.md](final-acceptance.md)。

## 当前实现与证据

| 范围 | 当前状态 | 证据与限制 |
|---|---|---|
| HTTP 分派 | **537/537** 全部匹配（含嵌入 OpenAPI/Swagger/ReDoc 8 条） | 0 缺失路由，`TestRouteDispatchInventory` 与 `TestOpenAPIWithFrontend` 通过 |
| MCP | 103/103 工具及权限策略；HTTP/SSE/stdio | 清单迁入 Go `testdata/`，真库、race、stdio 与容器 HTTP 103 工具发现及实时 `ai_analyze_requirement` 通过 |
| 历史迁移 | 原生 Go/SQL，**88/88** 版本（头版本 `20261120_0041`） | 识别 `alembic_version`，保留数据拒降护栏，含无项目 `execution_jobs.project_id` 可空修订 |
| CLI | server、migrate、admin、mcp四个入口 | 非交互密码走stdin；API Go readiness不依赖Python |
| 后台 | 维护/AI自动化、报告、Agent/coding处理器接线；integration消费与TTL；邮件outbox | 最终真PG与Redis测试记录；外部CLI由操作方提供 |
| 默认部署 | 根Dockerfile、compose、CI/CD使用Go运行时与Node前端构建 | 最终根镜像及14项真实compose旅程通过，down -v后容器/卷/网络零残留 |
| 前端 | typecheck、lint、57文件328测试通过 | lint有1条既有Hook依赖警告；最终完整Chromium43通过/0失败 |

## 最终硬条件

1. 全部 HTTP、MCP、任务、CLI 和迁移都有等效行为。清单匹配不能代替权限、幂等、回滚和外部效果验证。
2. Python已知缺陷逐项记录Go修正或保持的决定及证据。
3. Go历史迁移能升级旧数据并执行允许的降级，不能通过清空业务数据绕过护栏。
4. 同一镜像提供API、worker、scheduler、MCP和运维CLI，持久化上传、工作区及交付产物。
5. 默认运行镜像、compose和CI不安装或调用Python；保留必要的Node构建和浏览器门禁。
6. 在无Python镜像内完成空库迁移、管理员、前端、业务写读、验收证据、MCP和调度执行旅程。

原有 2 处内部行为缺口（无项目受管 Agent 启动与过期租约恢复、远端 `open_pr` 审批恢复）与 OpenAI 兼容网关真实模型容器冒烟均已闭环通过。仍保留的外部未测边界：真实 OAuth 厂商回调、真实 GitHub 外网 PR 发布、Anthropic/Google 外网 live 调用，详见 [final-acceptance.md](final-acceptance.md)。

## 运维与验证

部署使用根 Dockerfile 和 compose.yaml。具体命令、隔离项目、端口、退出码、日志和清理记录全部写入最终验收。验证不得占用既有8080或55439，不删除既有服务或数据。

Go开发与入口说明见 [backend-go/README.md](../../../backend-go/README.md)。部署设计和候选材料保留在 [docs/ops/full-go](../../ops/full-go/deployment-cutover.md)，实际根配置为当前交付入口。

## 历史材料

- http-mounted.json：真实参考挂载快照。http-inventory.json/coverage-matrix.md及早期progress.md为历史阶段记录，不能作为当前缺口清单。
- runtime-inventory.md/.json：103个MCP工具、87个迁移版本及后台/CLI清单。
- module-owners.md、module-dependencies.json、source-dag.md/.json：模块与写入边界。
- shared-stage2-2026-11-20.md、shared-metrics-providers-2026-11-20.md：阶段实现与定向证据。
- 前序14组536例diffs0属于当时源码与环境，不能自动扩展为本次全量等效证明。
