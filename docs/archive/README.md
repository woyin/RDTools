# RDTools 历史文档归档

归档日期：2026-09-30。有效范围与实施入口见[当前计划](../plans/2026-09-28-jira-replacement/README.md)。这里保留原设计、历史状态和证据，不作为当前实现说明、优先级或自动执行指令。

## 归档内容

| 原资料 | 归档位置 | 处理理由 |
|---|---|---|
| 早期 V2、AI 时代分析、9 月 12/23/25 日方案 | [plans](plans/) | 已被统一事项和当前基本管理计划取代，未勾选项不再自动排程 |
| 9 月 26 日自治交付线 | [冻结计划](plans/2026-09-26-ai-native-gap-closure/README.md) | 已实现成果保留；未完成任务继续冻结，只有当前任务明确依赖才复用 |
| 旧 superpowers 设计与执行清单 | [superpowers](superpowers/) | 保留来源和历史设计，不再使用旧提示词驱动当前会话 |
| 全量 JIRA 对标 | [旧对标](jira-comparison-analysis.md) | 当前只替代用户明确使用的管理能力，不追求全量产品对齐 |
| Cloudflare Free Tier 方案 | [旧部署分析](cloudflare-free-tier-analysis.md) | 描述 Hono/D1 架构，与当前 FastAPI/SQLAlchemy 部署不同；不作为部署指南 |
| 观测设计与实施总结 | [设计](plans/observability-design.md)、[总结](observability-summary.md) | 历史扩展清单，不是当前交付门禁；当前观测结构见架构 |
| 原用户指南 | [原指南](user-guide-pre-2026-09-30.md) | 保留扩展模块操作参考；有效指南已按统一事项与实际入口重写 |
| 9 月 28 日差距快照 | [原差距](plans/2026-09-28-gap-analysis.md) | 保留调查来源，其中 AI 配置和基础交互缺失结论已过时 |

本轮将 44 个旧文件移出有效文档位置，另保留一份原差距快照；移动时保留内容和记录，仅调整本地链接、添加归档声明。历史 JSON 中的范围路径和命令表示当时方案，不是当前执行位置。没有删除业务源码、数据库备份或验证报告。
