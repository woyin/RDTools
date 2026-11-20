-- Historical revision 01a4a4ac7091; source: 01a4a4ac7091_reconcile_schema_snapshot.py
ALTER TABLE workflow_transitions DROP CONSTRAINT fk_workflow_transitions_team_id;

CREATE INDEX ix_work_items_updated_at ON work_items (updated_at);

CREATE INDEX ix_work_items_reporter ON work_items (reporter_id);

CREATE INDEX ix_work_items_project_type ON work_items (project_id, type);

CREATE INDEX ix_work_items_project_status ON work_items (project_id, status);

CREATE INDEX ix_work_items_owner ON work_items (owner_id);

CREATE INDEX ix_work_items_due_date ON work_items (due_date);

ALTER TABLE work_items ALTER COLUMN completion_percentage DROP NOT NULL;

ALTER TABLE work_item_versions ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE work_item_versions ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE work_item_security_levels ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE work_item_security_levels ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE work_item_components ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE work_item_components ALTER COLUMN created_at DROP NOT NULL;

DROP INDEX ix_wiki_spaces_project_id;

DROP INDEX ix_wiki_page_versions_page_id;

CREATE INDEX ix_wiki_comments_page_id ON wiki_comments (page_id);

CREATE INDEX ix_wiki_comments_author_id ON wiki_comments (author_id);

ALTER TABLE webhook_delivery_logs ALTER COLUMN attempts DROP NOT NULL;

ALTER TABLE webhook_delivery_logs ALTER COLUMN success DROP NOT NULL;

ALTER TABLE watches ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE watches ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE votes ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE votes ALTER COLUMN created_at DROP NOT NULL;

CREATE INDEX ix_time_logs_work_item_date ON time_logs (work_item_id, logged_date);

CREATE INDEX ix_time_logs_user_date ON time_logs (user_id, logged_date);

ALTER TABLE time_logs ALTER COLUMN activity_type DROP NOT NULL;

DROP INDEX ix_test_run_results_test_case_id;

DROP INDEX ix_test_run_results_bug_work_item_id;

DROP INDEX ix_test_cases_project_id;

CREATE INDEX ix_test_cases_requirement ON test_cases (requirement_id);

DROP INDEX ix_sprints_status;

DROP INDEX ix_sprints_project_id;

CREATE INDEX ix_sprints_project_status ON sprints (project_id, status);

DROP INDEX ix_sprint_items_sprint_id;

DROP INDEX ix_sprint_items_requirement_id;

DROP INDEX ix_sprint_items_assignee_id;

ALTER TABLE security_levels ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE security_levels ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE saved_filters ALTER COLUMN is_shared DROP NOT NULL;

DROP INDEX ix_risk_alerts_severity;

DROP INDEX ix_requirements_status;

DROP INDEX ix_requirements_project_id;

DROP INDEX ix_requirements_parent_id;

DROP INDEX ix_requirements_assignee_id;

CREATE INDEX ix_requirements_project_status ON requirements (project_id, status);

ALTER TABLE project_versions ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE project_versions ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE project_templates ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE project_templates ALTER COLUMN created_at DROP NOT NULL;

ALTER TABLE outbound_webhooks ALTER COLUMN enabled DROP NOT NULL;

DROP INDEX ix_notifications_related_entity_type;

DROP INDEX ix_notifications_related_entity_id;

DROP INDEX ix_notifications_project_created;

DROP INDEX ix_notification_preferences_project_id;

ALTER TABLE notification_preferences ALTER COLUMN enabled DROP NOT NULL;

DROP INDEX ix_metrics_daily_team_id;

ALTER TABLE integrations ALTER COLUMN enabled DROP NOT NULL;

DROP INDEX ix_integration_events_external_id;

ALTER TABLE integration_events ALTER COLUMN processed DROP NOT NULL;

DROP INDEX ix_dev_events_user_id;

ALTER TABLE custom_fields ALTER COLUMN sort_order DROP NOT NULL;

ALTER TABLE custom_fields ALTER COLUMN required DROP NOT NULL;

ALTER TABLE components ALTER COLUMN updated_at DROP NOT NULL;

ALTER TABLE components ALTER COLUMN created_at DROP NOT NULL;

DROP INDEX ix_comments_entity;

CREATE INDEX ix_comments_entity_created ON comments (entity_type, entity_id, created_at);

DROP INDEX ix_audit_logs_created_at;

DROP INDEX ix_attachments_entity;

DROP INDEX ix_api_keys_user_id;

DROP INDEX ix_activity_logs_user_id;

DROP INDEX ix_activity_logs_entity_id;

DROP INDEX ix_why_steps_analysis_id;

DROP TABLE why_steps;

DROP INDEX ix_process_stages_process_id;

DROP TABLE process_stages;

DROP INDEX ix_kanban_swimlanes_board_id;

DROP TABLE kanban_swimlanes;

DROP INDEX ix_kanban_columns_board_id;

DROP TABLE kanban_columns;

DROP INDEX ix_kanban_card_moves_work_item_id;

DROP INDEX ix_kanban_card_moves_board_id;

DROP TABLE kanban_card_moves;

DROP INDEX ix_gantt_dependencies_successor_id;

DROP INDEX ix_gantt_dependencies_predecessor_id;

DROP TABLE gantt_dependencies;

DROP INDEX ix_dimension_scores_record_id;

DROP INDEX ix_dimension_scores_dimension_id;

DROP TABLE dimension_scores;

DROP INDEX ix_corrective_actions_assignee_id;

DROP INDEX ix_corrective_actions_analysis_id;

DROP TABLE corrective_actions;

DROP INDEX ix_automation_runs_rule_executed;

DROP TABLE automation_runs;

DROP INDEX ix_analysis_participants_user_id;

DROP INDEX ix_analysis_participants_analysis_id;

DROP TABLE analysis_participants;

DROP INDEX ix_role_permissions_project_id;

DROP TABLE role_permissions;

DROP INDEX ix_kanban_boards_project_id;

DROP TABLE kanban_boards;

DROP INDEX ix_gantt_tasks_status;

DROP INDEX ix_gantt_tasks_project_id;

DROP INDEX ix_gantt_tasks_parent_id;

DROP INDEX ix_gantt_tasks_assignee_id;

DROP TABLE gantt_tasks;

DROP INDEX ix_five_whys_analyses_status;

DROP INDEX ix_five_whys_analyses_project_id;

DROP TABLE five_whys_analyses;

DROP INDEX ix_development_processes_project_id;

DROP TABLE development_processes;

DROP INDEX ix_automation_rules_project_trigger;

DROP INDEX ix_automation_rules_project_id;

DROP TABLE automation_rules;

DROP INDEX ix_assessment_records_template_id;

DROP INDEX ix_assessment_records_status;

DROP INDEX ix_assessment_records_project_id;

DROP INDEX ix_assessment_records_pm_user_id;

DROP TABLE assessment_records;

DROP INDEX ix_assessment_dimensions_template_id;

DROP TABLE assessment_dimensions;

DROP TABLE assessment_templates;
