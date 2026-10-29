# 圈复杂度与性能开销：批量编辑、人员负荷、流程阶段与 RQL 转换

日期：2026-10-29。范围：`backend/app/work_items/operations.py`、`backend/app/projects/workload.py`、`backend/app/metrics/flow_stages.py`、`backend/app/filters/rql_convert.py`，以及 `backend/tests/test_bulk_edit.py` 的一条回归用例。未改变公开 API、请求/响应模型、权限语义与审计字段。

## 结论

| 函数 | 圈复杂度（前 → 后） | 分支（前 → 后） | 语句（前 → 后） |
|---|---:|---:|---:|
| `bulk_edit_work_items` | 40 → 9 | 39 → 8 | 107 → 40 |
| `project_workload` | 22 → 8 | 23 → 7 | 86 → 42 |
| `FlowStagesCalculator.calculate_work_item_stages` | 21 → 8 | 20 → 6 | 57 → 34 |
| `conditions_to_rql` | 20 → 5 | 21 → 4 | 73 → 22 |

全仓库 `ruff` C901/PLR0912/PLR0915 告警数从 177 降到 165；上表四个函数不再出现在告警列表。

批量编辑 50 个事项的数据库语句数从 111–112 降到 17–18；同一基准的 P50 从 44.47 ms 降到 21.44 ms，P95 从 54.69 ms 降到 29.44 ms。

## 性能测量

环境：本机 macOS，一次性 Docker `postgres:17-alpine`（端口 55432，库名 `rdtools_perf_test`），Alembic 迁移到 head。测量调用服务层函数并计入响应序列化，单并发，不含 HTTP 与浏览器。原始输出在 `eval-artifacts/perf-baseline-before.json`、`eval-artifacts/perf-after.json`。

### 批量编辑（`bulk_edit_work_items`，50 事项 × 20 轮）

| 指标 | 改动前 | 改动后 |
|---|---:|---:|
| 语句数（最小/最大） | 111 / 112 | 17 / 18 |
| P50 | 44.47 ms | 21.44 ms |
| P95 | 54.69 ms | 29.44 ms |

语句构成（改动后，10 事项）：批量载入 1 条、标签 selectin 1 条、标签 reload 1 条、项目/成员/权限各 1 条、用户 1 条、批量 UPDATE 1 条、审计 INSERT 1 条，其余为测试夹具与身份映射带来的固定查询。逐事项的 `ensure_work_item_access` 与 `db.refresh` 都已消失。

### 核心处理器（`scripts/benchmark_core.py`，5 项目 / 5000 事项 / 20 迭代）

| 操作 | 改动前 P50/P95 | 改动后 P50/P95 | 查询数 |
|---|---:|---:|---:|
| RQL 搜索 | 8.21 / 10.97 ms | 5.74 / 6.67 ms | 8 → 8 |
| 进行中迭代看板 500 | 45.22 / 56.63 ms | 35.02 / 40.08 ms | 15 → 15 |
| Backlog 400 | 42.23 / 81.53 ms | 31.15 / 43.55 ms | 12 → 12 |
| 事项详情 | 7.36 / 10.34 ms | 5.39 / 6.15 ms | 8 → 8 |
| 排序插入 | 19.59 / 23.65 ms | 12.05 / 14.17 ms | 23 → 23 |
| 人员负荷 | 51.14 / 97.61 ms | 52.67 / 109.98 ms | 19 → 19 |
| 管理报表 | 103.15 / 151.93 ms | 115.57 / 163.25 ms | 32 → 32 |

查询数没有变化，说明这些处理器本次只做了结构简化。单次运行的毫秒差受机器与缓存波动影响，人员负荷和管理报表的上升不作改进或退化结论；本次对它们的目标是降低复杂度，而不是提速。

## 改动要点

1. **批量编辑改为“每批一次”，不再“每事项一次”**：权限判定按不同项目去重后各判一次（同一项目的全部事项共享同一项目级结论），存在性、版本号、迭代归属的逐项判定收敛为一个纯函数；写阶段先算出标签计划再统一应用；`updated_at` 由一次带 `populate_existing` 的批量 SELECT 取回，替代逐事项 `db.refresh`。审计字段、失败码、失败顺序、原子性语义保持不变。
2. **修正一处多余查询**：`_existing_sprint_memberships` 原先不带 `WHERE`，每次读取全库迭代成员关系；现在按本批事项 ID 过滤。
3. **人员负荷**：把成员/容量加载、迭代指派加载、单事项排期与工时累计、成员行构造各自成为独立函数；`overloaded` 的三值语义（None 表示容量未知或不完整）保持不变。
4. **流程阶段**：删除审计循环里重复的区间计算和函数内的 `import json`，改为 `_transition_states`、`_interval_seconds`、`_waiting_review_seconds` 三个小函数。保持“以审计记录里的 `from` 状态为准、缺失时回退到上一状态”的既有规则。
5. **RQL 转换**：条件到片段的过程拆为字段映射、运算符映射、值引用三步；报告条目内容与跳过原因文案保持不变。

## 验证

| 检查 | 结果 |
|---|---|
| `pytest`（全量，默认 xdist） | 3434 passed，115 skipped，1 failed |
| 唯一失败 | `tests/test_evaluation_artifact_policy.py::test_git_tracks_no_raw_evaluation_outputs_or_oversized_evidence`，仅因上一提交 `73f1995` 引入的 `docs/manual` 图片与 `user-manual.md` 超过 200 KB；与本轮改动无关，未处理 |
| `pyright`（四个改动模块） | 0 errors |
| `ruff check`（改动模块） | 通过；仓库内剩余 4 条告警位于 `tests/test_board_config.py`、`tests/test_teams_permissions.py`，本轮未触碰 |
| `ruff` C901/PLR0912/PLR0915 | 四个目标函数已清零 |
| `python -m compileall app` | 通过 |
| `python -m evals.features.runner --mode stub` | 64/64 首轮契约通过 |

新增回归用例 `test_bulk_edit_does_not_scale_queries_per_item`：20 个事项的批量编辑实测 14 条语句，断言上限 25。该用例在改动前的实现上失败，可防止逐事项权限检查或逐行 refresh 回归。

## 第二轮：全仓库 165 → 0（六个并行 worker）

第一轮结束后仍有 165 条 C901/PLR0912/PLR0915 告警，分布在 60 个文件。第二轮按文件分区，交给六个长期 worker 并行处理；每个 worker 独占一组文件，互不重叠。

| 包 | 文件数 | 覆盖告警 | 主要函数（圈复杂度 前→后） |
|---|---:|---:|---|
| work_items（草稿、命令、状态、访问、查询） | 8 | 30 | `ai_triage_drafts.decide_triage_draft` 32→?、`update_triage_draft` 18→?、`commands.update_work_item` 27→? |
| ai-core（生成、调度建议、路由、用量） | 8 | 31 | `requirement_generation.project_protocol` 62→6、`repair_diagnostics` 26→2、`agents.service._drive_existing_run` 29→8、`schedule_drafts.normalize_schedule_suggestion` 17→2、`router.chat` 18→3 |
| ai-agents（评审、快照、供应商、预算） | 12 | 21 | `run_independent_review` 17→2、`capture_change_snapshot` 16→7、`_drive_impl` 13→3、`stream_completion` 12→6 |
| execution（worker、恢复、授权、检查点、重试） | 7 | 24 | `worker._execute_once` 19→?、`recovery.recover_expired_jobs` 45→?、`checkpoints.execute_checkpointed_tool` 29→?、`retry.retry_failed_job` 23→? |
| code_agent + delivery | 7 | 25 | `start_run_internal` 19→6、`_resolve_lineage` 23→4、`summarize_publication_checks` 19→3、`start_run` 15→7 |
| misc（审批、自动化、SDLC、报表、RQL、杂项） | 18 | 34 | `resume_agent_run` 26→9、`validate_sdlc_draft_graph` 18→2、`build_project_management_report` 17→3、`_compile_equality` 18→4、`tokenize` 14→1 |

`?` 表示该 worker 的结果回执没有记录逐函数前后值，以 `ruff` 的零告警为主要证据。

### 结果

- `ruff check --select C901,PLR0912,PLR0915 app`：**All checks passed**（165 → 0）。
- 变更规模：64 个 `backend/app` 文件，10295 行新增 / 5593 行删除。
- 未修改任何测试、迁移或 `frontend`；`git status` 中 `backend/app` 之外只有本轮新增的这份记录和一条测试用例。

### 完整性检查

| 检查 | 结果 |
|---|---|
| 公共符号（模块级与类级函数名、参数列表）对比 HEAD | 0 个删除、0 个签名变化（AST 对比 64 个文件） |
| 新增 `# noqa` | 净增 0（8 条新增均为 `BLE001`，且 8 条同类被移除；仓库 ruff 只启用 `F` 规则） |
| 新增 `except Exception` | 0（HEAD 42 → 41，唯一减少来自第一轮流程阶段改用 `ValueError`） |
| 新增 `# type: ignore` | 0 |
| `ruff check app scripts evals` | 通过 |
| `pyright app scripts evals` | 0 errors |
| `pytest`（全量） | 3434 passed，115 skipped，1 failed（仅上一提交 `73f1995` 的 `docs/manual` 超 200 KB） |
| `compileall app` | 通过 |
| `alembic upgrade head` + `alembic check`（临时空库） | No new upgrade operations detected |
| `evals.features.runner --mode stub` | 64/64 首轮契约通过 |

### 性能复测（全部重构后）

`scripts/benchmark_core.py`（5 项目 / 5000 事项 / 20 迭代）查询数不变：RQL 8、看板 15、Backlog 12、详情 8、排序插入 23、人员负荷 19、管理报表 32。P50/P95 与本轮第一轮及重构前相比处于同机波动范围（本轮 RQL 7.19/8.88、看板 40.87/50.76、Backlog 35.76/43.53、详情 6.55/7.92、排序 23.36/25.45、人员负荷 57.87/108.72、管理报表 117.96/166.03 ms）。第二轮以结构简化为目标，未声称吞吐提升。

原始输出：`eval-artifacts/perf-baseline-before.json`、`eval-artifacts/perf-after.json`、`eval-artifacts/perf-after-all.json`。

## 未完成与限制

- 复杂度门禁尚未加入 CI：`ruff` 只启用 `F` 规则，新增的复杂函数不会被自动拦截。若要保持 0 告警，需要在 `[tool.ruff.lint]` 增加 `C901`/`PLR0912`/`PLR0915` 与 `mccabe.max-complexity = 10`，否则本轮成果会随新代码缓慢回退。这一步会改变全仓库门禁口径，未在未确认的情况下启用。
- 性能数字是本机单并发直接调用测量，不代表生产容量、多用户并发或浏览器延迟。
- `apply_labels` 在批量编辑里仍会对每个有标签变化的事项各触发一次 flush；全部事项加同一批标签时语句数随事项数线性增长，需要给它加批量模式，属于另一处接口改动。
- 六个 worker 各自运行了目标测试模块，但未逐个复核每一处抽取的语义等价性；现有证据是全量测试、类型检查、公共符号对比与异常处理对比的通过。行为等价性最终仍以测试覆盖为界。
