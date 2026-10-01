# PM04 旧甘特计划映射规则

本文记录 JR-PM04 的 GanttTask/GanttDependency 到核心项目计划的映射，以及迁移后的兼容行为。旧甘特记录保留原表、原 ID 与原引用；映射结果写入 `gantt_task_mappings` 和 `gantt_dependency_mappings`，不通过删除旧记录完成迁移。

## 任务映射

| 旧数据 | 核心数据 | 规则 |
|---|---|---|
| 已关联且同项目的 WorkItem | 原 WorkItem | 保留关联，不复制事项；旧关联无效或跨项目时标为未映射 |
| 已关联且同项目的 Milestone | 原 Milestone | 保留关联；旧关联无效或跨项目时标为未映射 |
| 独立 `task` | WorkItem，类型 `task` | 复用旧 GanttTask ID，分配项目事项编号与 key alias |
| 独立 `summary` | WorkItem，类型 `task` | 复用旧 ID；旧 parent/summary 层级不转成事项层级，报告说明并保留旧行 |
| `milestone` | Milestone | 复用旧 ID；`end_date` 成为里程碑日期 |

独立任务状态映射为：`not_started → needs_triage`、`in_progress → in_progress`、`completed → done`、`on_hold → needs_review`、`cancelled → closed`。日期解析为结构化日期；无法解析时保留旧记录并在报告中注明。开始日期晚于截止日期时，两端核心日期留空，原字符串仍保留在旧行。负责人只在用户有效且是项目 owner/member 时迁入；无效或非人类执行者留空并记录原因。进度映射到 `completion_percentage`。

## 依赖映射

同项目、两端都成功映射为 WorkItem、类型为 `finish_to_start` 且 `lag_days = 0` 的关系转为规范方向的 `WorkItemLink(blocks)`。若等价 blocks 关系已存在则复用。自依赖、会形成环的关系、跨项目/未映射端点、其他依赖类型或非零 lag 保留为兼容甘特依赖，并逐条记录原因。旧 `GanttDependency` 保留原 ID。

## 迁移后读写

- 默认项目时间线读取 WorkItem、Milestone 和 WorkItemLink；不需要启用旧 `gantt` feature flag。
- 旧甘特读取接口保留历史行及映射报告，支持已映射事项关系的依赖投影。
- 新建兼容甘特行只允许引用已有 WorkItem；独立甘特任务、旧行编辑/删除/排序被拒绝。计划字段在事项详情或项目时间线编辑，并沿用 WorkItem revision、权限和审计。
- 新依赖只写入 WorkItemLink；未映射的旧甘特任务和依赖只读。
- 有任何迁移映射后，Alembic downgrade 会保护性拒绝删除映射表；应以前向修复为准，不能丢弃映射与兼容引用。

报告路由：`GET /api/v1/gantt/projects/{project_id}/migration-report`。它按项目汇总映射状态并逐条返回原 ID、目标实体及兼容原因。空项目返回零计数，不需要执行数据转换步骤。
