# 非 HTTP 入口、工具与迁移逐文件清单

所有条目保留在迁移范围；pending 表示尚未验收。Python 清点器仅用于开发，不进入最终镜像。

| 路径 | MCP工具/入口 | 历史revision | Go状态 |
|---|---|---|---|
| `backend/alembic/env.py` |  | — ← — | pending |
| `backend/alembic/versions/01a4a4ac7091_reconcile_schema_snapshot.py` | upgrade:28, downgrade:612 | 01a4a4ac7091 ← 20260729_0020 | pending |
| `backend/alembic/versions/07515559aad5_work_item_executable_brief.py` | upgrade:21, downgrade:34 | 07515559aad5 ← 4456bc8f455b | pending |
| `backend/alembic/versions/0834669afbeb_delivery_artifacts.py` | upgrade:21, downgrade:53 | 0834669afbeb ← 9506556d8ed5 | pending |
| `backend/alembic/versions/20260501_0001_baseline_schema.py` | upgrade:37, downgrade:242 | 20260501_0001 ← — | pending |
| `backend/alembic/versions/20260502_0002_productization_spine.py` | upgrade:23, downgrade:240 | 20260502_0002 ← 20260501_0001 | pending |
| `backend/alembic/versions/20260520_0003_sp1_work_item_upgrade.py` | upgrade:23, downgrade:351 | 20260520_0003 ← 20260502_0002 | pending |
| `backend/alembic/versions/20260619_0008_watch_vote_component.py` | upgrade:19, downgrade:140 | 20260619_0008 ← cd3b5f67890a | pending |
| `backend/alembic/versions/20260619_0009_performance_indexes.py` | upgrade:16, downgrade:45 | 20260619_0009 ← 20260619_0008 | pending |
| `backend/alembic/versions/20260628_0010_business_analysis_fields.py` | upgrade:18, downgrade:26 | 20260628_0010 ← 20260619_0009 | pending |
| `backend/alembic/versions/20260704_0011_code_agent.py` | upgrade:26, downgrade:73 | 20260704_0011 ← ('20260628_0010', 'ef4a7b890123') | pending |
| `backend/alembic/versions/20260707_0012_project_milestones.py` | upgrade:21, downgrade:40 | 20260707_0012 ← 20260704_0011 | pending |
| `backend/alembic/versions/20260707_0013_workflow_team_viz.py` | upgrade:26, downgrade:43 | 20260707_0013 ← 20260707_0012 | pending |
| `backend/alembic/versions/20260713_0014_feed_pagination_indexes.py` | upgrade:16, downgrade:39 | 20260713_0014 ← 20260707_0013 | pending |
| `backend/alembic/versions/20260713_0015_user_lifecycle.py` | upgrade:17, downgrade:23 | 20260713_0015 ← 20260713_0014 | pending |
| `backend/alembic/versions/20260713_0016_add_fk_indexes.py` | upgrade:28, downgrade:37 | 20260713_0016 ← 20260713_0015 | pending |
| `backend/alembic/versions/20260713_0017_add_more_fk_indexes.py` | upgrade:40, downgrade:52 | 20260713_0017 ← 20260713_0016 | pending |
| `backend/alembic/versions/20260728_0018_agent_run_resume_fields.py` | upgrade:22, downgrade:33 | 20260728_0018 ← 20260713_0017 | pending |
| `backend/alembic/versions/20260729_0019_approval_payload_json.py` | upgrade:20, downgrade:27 | 20260729_0019 ← 20260728_0018 | pending |
| `backend/alembic/versions/20260729_0020_work_item_revision.py` | upgrade:18, downgrade:25 | 20260729_0020 ← 20260729_0019 | pending |
| `backend/alembic/versions/20260811_0021_json_schedule_suggestion.py` | upgrade:76, downgrade:93 | 20260811_0021 ← 01a4a4ac7091 | pending |
| `backend/alembic/versions/20260812_0022_test_case_drafts.py` | upgrade:22, downgrade:47 | 20260812_0022 ← 20260811_0021 | pending |
| `backend/alembic/versions/20260902_0023_actor_foundation.py` | upgrade:25, downgrade:73 | 20260902_0023 ← 20260812_0022 | pending |
| `backend/alembic/versions/20260928_0001_ai_decision_metric_context.py` | upgrade:20, downgrade:42 | 20260928_0001 ← fa17b30182ce | pending |
| `backend/alembic/versions/20260928_0002_system_scheduled_jobs.py` | upgrade:26, downgrade:32 | 20260928_0002 ← 20260928_0001 | pending |
| `backend/alembic/versions/20260928_0003_delivery_webhook_inbox.py` | upgrade:19, downgrade:63 | 20260928_0003 ← 20260928_0002 | pending |
| `backend/alembic/versions/20260928_0004_delivery_artifact_receipts.py` | upgrade:20, downgrade:60 | 20260928_0004 ← 20260928_0003 | pending |
| `backend/alembic/versions/20260928_0005_approval_action_manifest.py` | upgrade:12, downgrade:23 | 20260928_0005 ← 20260928_0004 | pending |
| `backend/alembic/versions/20260928_0006_delivery_publication_intents.py` | upgrade:14, downgrade:119 | 20260928_0006 ← 20260928_0005 | pending |
| `backend/alembic/versions/20260928_0007_delivery_check_attempts.py` | upgrade:14, downgrade:99 | 20260928_0007 ← 20260928_0006 | pending |
| `backend/alembic/versions/20260928_0008_attributable_ai_usage.py` | upgrade:15, downgrade:55 | 20260928_0008 ← 20260928_0007 | pending |
| `backend/alembic/versions/20260928_0009_work_item_keys.py` | upgrade:24, downgrade:97 | 20260928_0009 ← 20260928_0008 | pending |
| `backend/alembic/versions/20260928_0010_work_item_hierarchy.py` | upgrade:46, downgrade:106 | 20260928_0010 ← 20260928_0009 | pending |
| `backend/alembic/versions/20260928_0011_story_points_resolution_labels.py` | upgrade:39, downgrade:152 | 20260928_0011 ← 20260928_0010 | pending |
| `backend/alembic/versions/20260928_0012_work_item_rank.py` | upgrade:26, downgrade:60 | 20260928_0012 ← 20260928_0011 | pending |
| `backend/alembic/versions/20260928_0013_kanban_status_categories.py` | upgrade:61, downgrade:130 | 20260928_0013 ← 20260928_0012 | pending |
| `backend/alembic/versions/20260928_0014_requirement_merge.py` | upgrade:65, downgrade:351 | 20260928_0014 ← 20260928_0013 | pending |
| `backend/alembic/versions/20260928_0015_drop_requirements.py` | upgrade:30, downgrade:88 | 20260928_0015 ← 20260928_0014 | pending |
| `backend/alembic/versions/20260928_0016_issue_merge.py` | upgrade:353, downgrade:363 | 20260928_0016 ← 20260928_0015 | pending |
| `backend/alembic/versions/20260928_0017_issue_table_drop.py` | upgrade:46, downgrade:71 | 20260928_0017 ← 20260928_0016 | pending |
| `backend/alembic/versions/20260928_0018_sprint_item_membership.py` | upgrade:216, downgrade:240 | 20260928_0018 ← 20260928_0017 | pending |
| `backend/alembic/versions/20260928_0019_saved_filter_rql.py` | upgrade:48, downgrade:120 | 20260928_0019 ← 20260928_0018 | pending |
| `backend/alembic/versions/20260928_0020_notification_read_state.py` | upgrade:17, downgrade:24 | 20260928_0020 ← 20260928_0019 | pending |
| `backend/alembic/versions/20260928_0021_email_outbox.py` | upgrade:24, downgrade:57 | 20260928_0021 ← 20260928_0020 | pending |
| `backend/alembic/versions/20260930_0022_project_event_sequence.py` | upgrade:17, downgrade:63 | 20260930_0022 ← 20260928_0021 | pending |
| `backend/alembic/versions/20261001_0023_workflow_statuses.py` | upgrade:32, downgrade:85 | 20261001_0023 ← 20260930_0022 | pending |
| `backend/alembic/versions/20261001_0024_nullable_activity_actor.py` | upgrade:19, downgrade:29 | 20261001_0024 ← 20261001_0023 | pending |
| `backend/alembic/versions/20261001_0025_project_workload.py` | upgrade:17, downgrade:42 | 20261001_0025 ← 20261001_0024 | pending |
| `backend/alembic/versions/20261001_0026_dependency_policy.py` | upgrade:17, downgrade:29 | 20261001_0026 ← 20261001_0025 | pending |
| `backend/alembic/versions/20261001_0027_project_timeline.py` | upgrade:364, downgrade:426 | 20261001_0027 ← 20261001_0026 | pending |
| `backend/alembic/versions/20261001_0028_sprint_snapshot_item_history.py` | upgrade:17, downgrade:40 | 20261001_0028 ← 20261001_0027 | pending |
| `backend/alembic/versions/20261001_0029_project_ai_controls.py` | upgrade:20, downgrade:62 | 20261001_0029 ← 20261001_0028 | pending |
| `backend/alembic/versions/20261001_0030_ai_work_item_summaries.py` | upgrade:15, downgrade:50 | 20261001_0030 ← 20261001_0029 | pending |
| `backend/alembic/versions/20261001_0031_test_case_acceptance_coverage.py` | upgrade:13, downgrade:25 | 20261001_0031 ← 20261001_0030 | pending |
| `backend/alembic/versions/20261001_0032_project_reports.py` | upgrade:15, downgrade:47 | 20261001_0032 ← 20261001_0031 | pending |
| `backend/alembic/versions/20261001_0033_git_work_item_links.py` | upgrade:15, downgrade:48 | 20261001_0033 ← 20261001_0032 | pending |
| `backend/alembic/versions/20261001_0034_ai_automation_drafts.py` | upgrade:15, downgrade:76 | 20261001_0034 ← 20261001_0033 | pending |
| `backend/alembic/versions/20261001_0035_report_draft_jobs.py` | upgrade:26, downgrade:32 | 20261001_0035 ← 20261001_0034 | pending |
| `backend/alembic/versions/20261117_0040_ai_workflow_evidence_and_schedule_receipt.py` | upgrade:29, downgrade:137 | 20261117_0040 ← 20261001_0035 | pending |
| `backend/alembic/versions/2c842cd56f54_run_lineage_and_execution_identity.py` | upgrade:21, downgrade:50 | 2c842cd56f54 ← d072d200fff8 | pending |
| `backend/alembic/versions/4456bc8f455b_typed_ai_drafts.py` | upgrade:21, downgrade:54 | 4456bc8f455b ← 2c842cd56f54 | pending |
| `backend/alembic/versions/7c88e99a1b2c_add_executor_capacities.py` | upgrade:19, downgrade:45 | 7c88e99a1b2c ← b59503809e3b | pending |
| `backend/alembic/versions/82912096c108_durable_work_item_spec_operation_.py` | upgrade:20, downgrade:45 | 82912096c108 ← f2a3b4c5d6e7 | pending |
| `backend/alembic/versions/856990c6b901_merge_heads.py` | upgrade:17, downgrade:21 | 856990c6b901 ← 20260520_0003 | pending |
| `backend/alembic/versions/8d99f01b3a4d_add_delivery_webhook_events.py` | upgrade:19, downgrade:40 | 8d99f01b3a4d ← 7c88e99a1b2c | pending |
| `backend/alembic/versions/9506556d8ed5_execution_jobs_and_attempts.py` | upgrade:21, downgrade:73 | 9506556d8ed5 ← 956d968d2bf6 | pending |
| `backend/alembic/versions/956d968d2bf6_context_bundles.py` | upgrade:21, downgrade:48 | 956d968d2bf6 ← 07515559aad5 | pending |
| `backend/alembic/versions/95eb5776163b_agent_step_checkpoints.py` | upgrade:19, downgrade:28 | 95eb5776163b ← 0834669afbeb | pending |
| `backend/alembic/versions/9e00a12c4b5e_add_ai_usage_records.py` | upgrade:19, downgrade:56 | 9e00a12c4b5e ← 8d99f01b3a4d | pending |
| `backend/alembic/versions/a07d15bd8a78_run_events.py` | upgrade:21, downgrade:41 | a07d15bd8a78 ← ca7758022051 | pending |
| `backend/alembic/versions/a7b3c9d1e5f2_add_executable_specs.py` | upgrade:19, downgrade:42 | a7b3c9d1e5f2 ← 9e00a12c4b5e | pending |
| `backend/alembic/versions/a9fc4f038938_add_api_keys_table.py` | upgrade:21, downgrade:42 | a9fc4f038938 ← 856990c6b901 | pending |
| `backend/alembic/versions/ad6d0209c56b_ai_draft_decision_receipts.py` | upgrade:20, downgrade:78 | ad6d0209c56b ← 82912096c108 | pending |
| `backend/alembic/versions/b59503809e3b_execution_job_cancel_column.py` | upgrade:20, downgrade:28 | b59503809e3b ← a07d15bd8a78 | pending |
| `backend/alembic/versions/b8c4d0e2f6a3_add_learned_constraints.py` | upgrade:19, downgrade:42 | b8c4d0e2f6a3 ← a7b3c9d1e5f2 | pending |
| `backend/alembic/versions/bc1a2e4f5678_add_agent_runs.py` | upgrade:23, downgrade:70 | bc1a2e4f5678 ← a9fc4f038938 | pending |
| `backend/alembic/versions/c3187ad460e2_persist_run_dispatch_mode.py` | upgrade:16, downgrade:21 | c3187ad460e2 ← f21b84de906c | pending |
| `backend/alembic/versions/ca7758022051_review_records.py` | upgrade:21, downgrade:45 | ca7758022051 ← f795d67bd431 | pending |
| `backend/alembic/versions/cd3b5f67890a_add_dev_metrics.py` | upgrade:22, downgrade:86 | cd3b5f67890a ← bc1a2e4f5678 | pending |
| `backend/alembic/versions/d072d200fff8_test_draft_versioning_and_adoption_.py` | upgrade:21, downgrade:58 | d072d200fff8 ← 20260902_0023 | pending |
| `backend/alembic/versions/d47a61be209f_tool_operation_receipts.py` | upgrade:17, downgrade:31 | d47a61be209f ← c3187ad460e2 | pending |
| `backend/alembic/versions/e19a42cf730b_version_executable_specs.py` | upgrade:16, downgrade:27 | e19a42cf730b ← b8c4d0e2f6a3 | pending |
| `backend/alembic/versions/e8d6179f2a43_tool_effect_attempt.py` | upgrade:17, downgrade:26 | e8d6179f2a43 ← d47a61be209f | pending |
| `backend/alembic/versions/ef4a7b890123_add_mfa_and_password_history.py` | upgrade:17, downgrade:23 | ef4a7b890123 ← cd3b5f67890a | pending |
| `backend/alembic/versions/f21b84de906c_explicit_job_lineage.py` | upgrade:20, downgrade:88 | f21b84de906c ← e19a42cf730b | pending |
| `backend/alembic/versions/f2a3b4c5d6e7_attempt_workspace.py` | upgrade:16, downgrade:23 | f2a3b4c5d6e7 ← e8d6179f2a43 | pending |
| `backend/alembic/versions/f795d67bd431_sprint_item_reviewer.py` | upgrade:21, downgrade:31 | f795d67bd431 ← 95eb5776163b | pending |
| `backend/alembic/versions/fa17b30182ce_frozen_run_authorization.py` | upgrade:20, downgrade:59 | fa17b30182ce ← ad6d0209c56b | pending |
| `backend/app/cli.py` | main:49 | — ← — | pending |
| `backend/app/execution/scheduler.py` | scheduler_loop:302, main:328 | — ← — | pending |
| `backend/app/execution/worker.py` | worker_loop:894, main:930 | — ← — | pending |
| `backend/app/notifications/email/__init__.py` |  | — ← — | pending |
| `backend/app/notifications/email/outbox.py` |  | — ← — | pending |
| `backend/app/notifications/email/sender.py` |  | — ← — | pending |
| `backend/app/notifications/email/templates.py` |  | — ← — | pending |
| `backend/app/notifications/email/worker.py` | email_outbox_loop:69 | — ← — | pending |
| `backend/app/scheduler/__init__.py` |  | — ← — | pending |
| `backend/app/scheduler/ai_health.py` |  | — ← — | pending |
| `backend/app/scheduler/snapshot.py` |  | — ← — | pending |
| `backend/app/scheduler/workspace_sweeper.py` |  | — ← — | pending |
| `backend/mcp_run.py` | main:17 | — ← — | pending |
| `backend/mcp_server/__init__.py` |  | — ← — | pending |
| `backend/mcp_server/auth.py` |  | — ← — | pending |
| `backend/mcp_server/config.py` |  | — ← — | pending |
| `backend/mcp_server/server.py` |  | — ← — | pending |
| `backend/mcp_server/session.py` |  | — ← — | pending |
| `backend/mcp_server/tool_policy.py` |  | — ← — | pending |
| `backend/mcp_server/tools/__init__.py` |  | — ← — | pending |
| `backend/mcp_server/tools/_helpers.py` |  | — ← — | pending |
| `backend/mcp_server/tools/ai.py` | ai_analyze_requirement:14, ai_suggest_schedule:26, ai_detect_risks:45, ai_estimate_effort:63, ai_generate_test_cases:75 | — ← — | pending |
| `backend/mcp_server/tools/attachments.py` | list_attachments:26, upload_attachment:65 | — ← — | pending |
| `backend/mcp_server/tools/audit_logs.py` | list_audit_logs:21 | — ← — | pending |
| `backend/mcp_server/tools/comments.py` | list_comments:26, create_comment:65, update_comment:98, delete_comment:115 | — ← — | pending |
| `backend/mcp_server/tools/custom_fields.py` | list_custom_fields:25, get_custom_field:47, create_custom_field:63, update_custom_field:109 | — ← — | pending |
| `backend/mcp_server/tools/dashboards.py` | list_dashboards:25, get_dashboard:47, create_dashboard:62, update_dashboard:96 | — ← — | pending |
| `backend/mcp_server/tools/delivery_tools.py` | get_executable_task_brief:87, replace_executable_task_specs:118, confirm_manual_executable_spec:173, emit_delivery_evidence:228 | — ← — | pending |
| `backend/mcp_server/tools/filters.py` | list_saved_filters:29, get_saved_filter:67, create_saved_filter:88, delete_saved_filter:125 | — ← — | pending |
| `backend/mcp_server/tools/integrations.py` | list_integrations:26, get_integration:48, create_integration:63, delete_integration:95 | — ← — | pending |
| `backend/mcp_server/tools/issues.py` | list_issues:17, get_issue:39, create_issue:49, update_issue:73, delete_issue:95 | — ← — | pending |
| `backend/mcp_server/tools/notifications.py` | list_notifications:26, update_notification_preferences:65 | — ← — | pending |
| `backend/mcp_server/tools/portfolios.py` | list_portfolios:26, get_portfolio:48, create_portfolio:63, update_portfolio:93, delete_portfolio:122 | — ← — | pending |
| `backend/mcp_server/tools/projects.py` | list_projects:26, get_project:51, create_project:66, update_project:100, delete_project:129 | — ← — | pending |
| `backend/mcp_server/tools/releases.py` | list_releases:29, get_release:54, create_release:69, update_release:103, delete_release:136, start_release:147, generate_release_notes:171 | — ← — | pending |
| `backend/mcp_server/tools/reports.py` | export_sprint_report:20, export_defect_report:67 | — ← — | pending |
| `backend/mcp_server/tools/requirements.py` | list_requirements:16, get_requirement:38, create_requirement:48, update_requirement:70, delete_requirement:90 | — ← — | pending |
| `backend/mcp_server/tools/risks.py` | list_risks:20 | — ← — | pending |
| `backend/mcp_server/tools/sprints.py` | list_sprints:29, get_sprint:54, create_sprint:69, update_sprint:105, delete_sprint:144, start_sprint:155, close_sprint:179 | — ← — | pending |
| `backend/mcp_server/tools/teams.py` | list_teams:34, get_team:56, create_team:71, update_team:101, delete_team:130, add_team_member:141, remove_team_member:175 | — ← — | pending |
| `backend/mcp_server/tools/test_cases.py` | list_test_cases:26, get_test_case:54, create_test_case:69, update_test_case:113, delete_test_case:150 | — ← — | pending |
| `backend/mcp_server/tools/test_runs.py` | list_test_runs:26, get_test_run:51, create_test_run:66, update_test_run:96, delete_test_run:129 | — ← — | pending |
| `backend/mcp_server/tools/time_logs.py` | list_time_logs:23, create_time_log:59 | — ← — | pending |
| `backend/mcp_server/tools/webhooks.py` | list_webhooks:27, trigger_webhook:49 | — ← — | pending |
| `backend/mcp_server/tools/wiki.py` | list_wiki_pages:24, get_wiki_page:60 | — ← — | pending |
| `backend/mcp_server/tools/work_items.py` | list_work_items:49, get_work_item:108, create_work_item:131, update_work_item:189, delete_work_item:259, transition_work_item:284, assign_work_item:321, bulk_update_work_items:410, bulk_transition_work_items:497 | — ← — | pending |
| `backend/mcp_server/transports.py` |  | — ← — | pending |
| `backend/scripts/backup_restore_application_seed.py` | main:22 | — ← — | pending |
| `backend/scripts/benchmark_bulk_update.py` | main:126 | — ← — | pending |
| `backend/scripts/benchmark_core.py` | main:318 | — ← — | pending |
| `backend/scripts/benchmark_work_item_status.py` | main:103 | — ← — | pending |
| `backend/scripts/create_admin_user.py` | main:83 | — ← — | pending |
| `backend/scripts/e2e_bootstrap.py` | main:25 | — ← — | pending |
| `backend/scripts/export_openapi.py` | main:12 | — ← — | pending |
| `backend/scripts/parity/run_parity.py` | main:195 | — ← — | pending |
| `backend/scripts/parity/seed.py` | main:184 | — ← — | pending |
| `backend/scripts/replay-evals.py` | main:53 | — ← — | pending |
| `backend/scripts/replay_management_evidence.py` | main:75 | — ← — | pending |
| `backend/scripts/seed_perf.py` |  | — ← — | pending |
| `backend/scripts/verify_backup_restore.py` | main:60 | — ← — | pending |
