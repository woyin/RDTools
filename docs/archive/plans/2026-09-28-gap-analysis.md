# 差距分析与证据（2026-09-28）

> 2026-09-28 调查快照，部分缺口已由后续实施修复。当前结论见[最新差距](../../plans/2026-09-28-jira-replacement/00-gap-analysis.md)。

本文记录制定计划时核实过的事实。凡是标为“实测”的条目，都真实运行过命令；标为“代码”的条目，只阅读了源码，没有运行。

## G1 AI 配置没有接通（阻断）

| 事实 | 类型 | 证据 |
|---|---|---|
| 在 `backend/` 下构造 `Settings()` 时 key 为空，model 为默认值 `gpt-5.4`；而 `.env` 中配置的是 `CPA_MODELS=cline-pass/deepseek-v4.1-flash` | 实测 | `app/core/config.py` 的 `model_config` 没有设置 `env_file`，也不识别 `CPA_*`；只有 `compose.yaml:14-16` 和 `evals/config.py` 做了映射 |
| 手动把 `CPA_*` 映射成 `RDTOOLS_AI__PROVIDERS__OPENAI__*` 后，Provider 的对话和流式输出都返回正常 | 实测 | `OpenAIProvider.chat_completion` / `stream_completion` 均返回 `ok` |
| 网关对该模型的非流式响应多包了一层 `{"data": {...}}`，现有代码已兼容 | 实测 + 代码 | `openai_provider.py:143` |
| embedding 调用返回 404；网关的 71 个模型中没有 embedding 模型；代码写死了 `text-embedding-3-small` | 实测 + 代码 | `openai_provider.py:238` |

## G2 事项模型分裂

| 事实 | 类型 |
|---|---|
| `WorkItem` 没有人类可读编号、排序字段和故事点；`tags` 是纯文本；类型里没有 epic、story、subtask | 代码 `app/models/work_item.py` |
| `Issue` 独立存在，自带 `issue_key`、`story_points`、`labels`、`sprint_id`、`release_id`；共 16 个文件引用它 | 代码 |
| `Requirement` 独立存在，有自己的类型、状态和层级；共 20 个文件引用它 | 代码 |
| `SprintItem` 自己保存 title、description、status、story_points，与关联的事项重复 | 代码 `app/models/sprint.py` |
| 状态固定为 7 个枚举值；工作流只能限制状态之间的转换，不能新增状态；约 30 个文件按状态名写逻辑 | 代码 |
| 组件（`work_item_components`）与修复版本（`work_item_versions`）的多对多关联**已经存在** | 代码 |
| 本地库中 work_items、issues、requirements、sprint_items 均为 0 行，projects 有 6 行 | 实测 sqlite |

## G3 JIRA 日常核心交互缺失

| 能力 | 现状 | 类型 |
|---|---|---|
| 事项详情页与永久链接 | 没有详情路由，只有列表加 `?focus=` | 代码 `App.jsx`、`WorkItems.tsx` |
| 看板、Backlog 拖拽 | 前端没有任何拖拽代码 | 代码（全局 grep） |
| 查询语言 | 没有解析器；`filters` 模块只支持字段/运算符 JSON 条件 | 代码 |
| 编辑器与提及 | 前端依赖只有 axios、dompurify、lucide-react、react、react-dom、react-router-dom、recharts；只有通知模型里有提及字段 | 代码 |
| 邮件 | 没有任何 SMTP 代码 | 代码 |
| 实时 | 已有项目 SSE 流 `/events/projects/{id}/stream`，前端只有 Agent 页面在用 | 代码 |
| 迭代报表 | 燃尽、燃起、速度、累积流图接口已存在，但基于旧的 SprintItem 口径 | 代码 |
| Git 关联 | 已有仓库和 webhook 收件箱，没有按编号关联事项 | 代码 |

## G4 AI 能力的分布

后端已有 30 多个 `/ai/*` 接口（澄清、拆分、测试用例、排期、风险、日报周报、查重、语义搜索、流式等），还有 AI Draft、采纳记录、用量账本和评测框架。问题在于它们没有嵌入 JIRA 式的日常页面，而且受 G1 影响，本地开发时实际上不可用。

## G5 功能面过宽

后端有 60 多个模块、61 个路由挂载。ADR-0013 设定的“真实团队跑完一个迭代”没有找到完成记录。

## 未核实的部分

- 没有启动前端逐页操作，界面质量的判断来自源码。
- 没有检查自定义字段界面、权限方案的完整度，也没有做大数据量测试（由 JR-Q01、JR-Q02 覆盖）。
- 只测试了当前配置的一个模型的响应格式。
- 不清楚团队使用的是 JIRA Cloud 还是 Server/Data Center（JR-J01 开始前需确认）。
