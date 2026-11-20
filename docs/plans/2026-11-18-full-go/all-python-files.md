# 全仓Python文件清单

使用git ls-files（含未跟踪、尊重ignore）枚举，不把仅backend/app的列表当全部依赖。逐文件分类见 all-python-files.json。script-or-tool项必须继续核查Docker/CI/运维调用点；未确认前不得宣称脱离Python。

| 类别 | 文件数 |
|---|---|
| evaluation-tool | 23 |
| historical-migration | 88 |
| runtime-source | 515 |
| script-or-tool-needs-callsite-review | 24 |
| test-reference | 419 |

## 脚本与工具（逐项待替代/归类）

| 路径 | 状态 |
|---|---|
| `backend/manage_api_keys.py` | 待核查调用点/Go替代 |
| `backend/scripts/backup_restore_application_seed.py` | 待核查调用点/Go替代 |
| `backend/scripts/benchmark_bulk_update.py` | 待核查调用点/Go替代 |
| `backend/scripts/benchmark_core.py` | 待核查调用点/Go替代 |
| `backend/scripts/benchmark_work_item_status.py` | 待核查调用点/Go替代 |
| `backend/scripts/create_admin_user.py` | 待核查调用点/Go替代 |
| `backend/scripts/e2e_bootstrap.py` | 待核查调用点/Go替代 |
| `backend/scripts/export_openapi.py` | 待核查调用点/Go替代 |
| `backend/scripts/parity/run_parity.py` | 待核查调用点/Go替代 |
| `backend/scripts/parity/seed.py` | 待核查调用点/Go替代 |
| `backend/scripts/replay-evals.py` | 待核查调用点/Go替代 |
| `backend/scripts/replay_management_evidence.py` | 待核查调用点/Go替代 |
| `backend/scripts/seed_perf.py` | 待核查调用点/Go替代 |
| `backend/scripts/verify_backup_restore.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-09-28-jira-replacement/gate-cache.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-09-28-jira-replacement/render-tasks.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-09-28-jira-replacement/select-gates.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/all_python_inventory.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/inventory.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/module_inventory.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/mounted_inventory.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/runtime_inventory.py` | 待核查调用点/Go替代 |
| `docs/plans/2026-11-18-full-go/source_dag.py` | 待核查调用点/Go替代 |
| `scripts/trial_post_deploy_check.py` | 待核查调用点/Go替代 |
