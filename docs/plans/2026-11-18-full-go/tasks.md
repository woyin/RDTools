# 当前任务与验收

全部会话固定 GPT-6.1-Sol / low。主会话独占 server.go、cmd/server、config、go.mod/go.sum 和文档。不提交、不推送，不安装系统依赖，不提高预算。Python仅作开发期参考。

| 分区 | 状态 | owner/路径 | 证据与剩余 |
|---|---|---|---|
| 清单与DAG | 已落盘，随实现刷新映射 | 主会话；本目录 | 全仓1069 Python文件；真实HTTP537项、MCP103工具、87revision；匹配仅behavior_pending |
| activities/features/audit/偏好/time_logs/portfolios/comments/events | 已实现接入 | 主会话；各独立api/store文件 | 首波105例diffs0；定向PG通过。events Redis提示尚缺，SSE已测DB重放 |
| teams新增8端点 | 已实现接入 | 主会话；team_crud*.go | TestTeamCRUDPG通过；独立27例diffs0 |
| retired requirements/issues | 已保留16个真实410合同 | 主会话；retired*.go | 37例diffs0；裸集合不重定向已验证 |
| custom_fields6端点 | 已实现接入 | 主会话；custom_fields*.go | 四项PG通过；真实差分待补。事项权限/字段归属作为已知Python缺陷修正单列 |
| Go迁移工具 | 87/87已实现、已真库验收 | 主会话接管internal/migrate、cmd/migrate | 空库head/base往返、旧数据路径继承owner证据；schema对照115关系/1311列/419约束/476索引一致 |
| Go管理员CLI | 已实现、PG通过 | 主会话；cmd/admin | 密码校验/重复身份/实际hash；完整schema由Go建立，无Python参与此测试 |
| 邮件outbox | 已实现、接API生命周期 | 主会话；internal/emailoutbox、config/email、cmd/server | 5项PG race PASS；真实Go进程空PATH发信、ready、优雅退出PASS；非exactly-once |
| 项目模块21缺口 | 子任务运行中 | 原业务Pi；api/project_crud*.go、store/project_crud*.go | 禁止改既有ai-features与共享文件；待回收PG/差分 |
| scheduler与维护任务 | 子任务运行中 | 原迁移Pi；internal/scheduler、store/scheduled_jobs*.go、scheduled_maintenance*.go | 意图/窗口/幂等/选主、快照/健康/工作区清理；AIautomation依赖需明确 |
| 执行worker/MCP/其余业务 | 尚未全部实现 | 待后续分区 | 所有现存能力仍在范围，不能以旧预算跳过 |
| 默认部署切换 | 待功能与运行时完备 | 主会话；根Dockerfile/compose.yaml/现有CI/运维 | 最终无Python镜像与全旅程尚未验收，不能只交旁路镜像 |

可重复开发差分：`bash backend/scripts/parity/run_full_go_wave1.sh [corpus相对backend路径]`。它用独立数据库和源码快照，并在退出时清理服务/容器。详见progress.md及active-tasks.md。
