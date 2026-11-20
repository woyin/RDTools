# RDTools 全量 Go 迁移

状态：默认部署和 CI 已切换到 Go + Node；最终冻结Go、前端、43例Chromium E2E、真实根镜像和独立无Python容器旅程全部通过。功能等效边界仍保留。未提交、未推送。准确结果见 [final-acceptance.md](final-acceptance.md)。

用户授权范围是全部现存后端能力迁移，最终运行不依赖 Python。前端 TypeScript + React 保留。遗留 backend/ 源码作为开发参照保留，不安装到运行镜像。

## 当前实现与证据

| 范围 | 当前状态 | 证据与限制 |
|---|---|---|
| HTTP 分派 | 537个参考方法路径中529项匹配；缺少8项均为自动OpenAPI/docs GET/HEAD | [最终分派快照](final-http-dispatch.json)；0遗漏业务路由，分派不等于行为等效 |
| MCP | 103/103工具及权限策略；HTTP/SSE/stdio | 清单、真库、race和真实stdio测试；外部写效果另受授权和provider约束 |
| 历史迁移 | 原生Go/SQL，87/87版本 | 识别alembic_version，保留数据拒降护栏，历史schema对照和往返测试 |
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

当前不能宣称全部硬条件达成：无项目受管Agent启动和远端open_pr仍有内部实现缺口；真实厂商模型、OAuth和GitHub live成功路径没有实跑；全部旧提示词和错误体等价性未穷举。最终验收必须把内部未完成与外部未测分开。

## 运维与验证

部署使用根 Dockerfile 和 compose.yaml。具体命令、隔离项目、端口、退出码、日志和清理记录全部写入最终验收。验证不得占用既有8080或55439，不删除既有服务或数据。

Go开发与入口说明见 [backend-go/README.md](../../../backend-go/README.md)。部署设计和候选材料保留在 [docs/ops/full-go](../../ops/full-go/deployment-cutover.md)，实际根配置为当前交付入口。

## 历史材料

- http-mounted.json：真实参考挂载快照。http-inventory.json/coverage-matrix.md及早期progress.md为历史阶段记录，不能作为当前缺口清单。
- runtime-inventory.md/.json：103个MCP工具、87个迁移版本及后台/CLI清单。
- module-owners.md、module-dependencies.json、source-dag.md/.json：模块与写入边界。
- shared-stage2-2026-11-20.md、shared-metrics-providers-2026-11-20.md：阶段实现与定向证据。
- 前序14组536例diffs0属于当时源码与环境，不能自动扩展为本次全量等效证明。
