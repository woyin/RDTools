# JR-M05 映射表：Issue 数据并入 WorkItem

> 本文件位于计划目录（用户保留文件，不提交）。迁移实现：backend/alembic/versions/20260928_0016_issue_merge.py（逐项与本表一致，测试 tests/test_issue_to_work_item_migration.py 全覆盖断言）。

## 结构

- `work_items` 新增列：`severity` String(50) nullable、`environment` Text、`reproduction_steps` Text（无索引，downgrade 批处理 drop）。
- 数据迁移逐行把 `issues` 复制为 `work_items`，写 `legacy_id_map(entity_type='issue')`；`issues` 表本任务不删除（JR-M06 退役 API 面）。
- 幂等：`legacy_id_map` 已有的 issue 跳过；重跑数据迁移不产生重复事项。

## 类型映射（issue_type → work_items.type）

| issue_type | work_items.type | 备注 |
|---|---|---|
| epic | epic | |
| story | story | |
| task | task | |
| bug | bug | |
| incident | bug | 自动追加 `incident` 标签保留来源 |
| improvement | change | |

未知类型回退 `task`（保守）。

## 状态映射（issue.status → work_items.status / resolution）

| issue.status | work_items.status | resolution |
|---|---|---|
| open | needs_triage | — |
| triaged | ready_for_planning | — |
| in_progress | in_progress | — |
| in_review | needs_validation | — |
| resolved | done | done |
| closed | closed | — |
| reopened | needs_triage | — |

未知状态回退 `needs_triage`。

## 字段直映射

- `summary` → `title`；`description` → `description`；`acceptance_criteria` → `acceptance_criteria`
- `severity` / `environment` / `reproduction_steps` → 同名新列
- `story_points` → `story_points`（Integer→Float 列）；`due_date` → `due_date`
- `priority` 直接映射（枚举值集相同 critical/high/medium/low）
- `assignee_id` → `owner_id`；`reporter_id` → `reporter_id`
- `labels`（逗号分隔字符串）→ 解析为项目级 `labels` 行（不存在则创建，name_lower 唯一）+ `work_item_labels` 关联
- `issue_key` → `work_item_key_aliases`（唯一别名，已存在则跳过）→ 原 key 经 `GET /work-items/by-key/{key}` 仍可解析
- `number`：按 `projects.next_work_item_number` 逐项目分配（沿用 JR-M01 分配器），`rank` 用 base62 `increment()` 尾插；迁移结束回写计数器
- `revision=1`、`completion_percentage=0`、`source_summary='issue_merge'`、created_at/updated_at 保留原值

## 关联映射

| issue 关联 | 目标 |
|---|---|
| `related_work_item_id` | `work_item_links` relates_to（target 存在才建；同对去重） |
| `requirement_id` | 经 `legacy_id_map(entity_type='requirement')` 找到事项后建 relates_to |
| `release_id` | `release_items` 行（title=summary，status='planned'，owner_id=assignee） |
| `sprint_id` | `sprint_items` 行（item_type: bug/incident→bug 其余→task；status: in_progress→in_progress、in_review→in_review、resolved/closed→done 其余→todo；assignee/story_points 照填；JR-M09 会移除冗余列） |
| `test_case_id` | 回链：`test_cases.work_item_id` = 新事项 id |
| `ai_triage` | 一条系统评论（entity_type='work_item'，author=reporter），内容末尾标注「迁移自原 AI 分诊」 |

## Rollback

downgrade 按 `legacy_id_map(entity_type='issue')` 反向清理：评论 → work_item_links → release_items → sprint_items → test_cases.work_item_id 置 NULL → work_item_labels → key aliases → legacy_id_map → work_items；再 drop 三列。`issues` 表保持完整。

## 方言注意

裸 SQL 参数绕过 GUID TypeDecorator：PostgreSQL 原生 uuid 列拒绝无连字符 hex，SQLite CHAR(32) 要求 hex——`_new_id(bind)` 按方言生成（同 0013 修复）。
