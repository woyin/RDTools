-- Historical revision 01a4a4ac7091; source: 01a4a4ac7091_reconcile_schema_snapshot.py
CREATE TABLE assessment_templates (
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    is_active BOOLEAN NOT NULL, 
    period_type VARCHAR(50) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id)
);

CREATE TABLE assessment_dimensions (
    template_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    category VARCHAR(50) NOT NULL, 
    weight FLOAT NOT NULL, 
    description TEXT, 
    auto_score_rule VARCHAR(100), 
    sort_order INTEGER NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(template_id) REFERENCES assessment_templates (id)
);

CREATE INDEX ix_assessment_dimensions_template_id ON assessment_dimensions (template_id);

CREATE TABLE assessment_records (
    template_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    pm_user_id UUID NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    period_start VARCHAR(20), 
    period_end VARCHAR(20), 
    total_score FLOAT, 
    max_score FLOAT NOT NULL, 
    level VARCHAR(50), 
    comment TEXT, 
    auto_scored_at VARCHAR(30), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(pm_user_id) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(template_id) REFERENCES assessment_templates (id)
);

CREATE INDEX ix_assessment_records_pm_user_id ON assessment_records (pm_user_id);

CREATE INDEX ix_assessment_records_project_id ON assessment_records (project_id);

CREATE INDEX ix_assessment_records_status ON assessment_records (status);

CREATE INDEX ix_assessment_records_template_id ON assessment_records (template_id);

CREATE TABLE automation_rules (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    trigger VARCHAR(80) NOT NULL, 
    action VARCHAR(80) NOT NULL, 
    condition TEXT, 
    action_config TEXT, 
    is_active BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_automation_rule_action CHECK (action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status')), 
    CONSTRAINT ck_automation_rule_trigger CHECK (trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual')), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_automation_rule_project_name UNIQUE (project_id, name)
);

CREATE INDEX ix_automation_rules_project_id ON automation_rules (project_id);

CREATE INDEX ix_automation_rules_project_trigger ON automation_rules (project_id, trigger);

CREATE TABLE development_processes (
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    methodology VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    description TEXT, 
    policy TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_development_processes_project_id ON development_processes (project_id);

CREATE TABLE five_whys_analyses (
    project_id UUID NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    problem_statement TEXT NOT NULL, 
    occurrence_context TEXT, 
    linked_entity_type VARCHAR(50), 
    linked_entity_id UUID, 
    ai_summary TEXT, 
    root_cause_category VARCHAR(50), 
    root_cause_summary TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_five_whys_analyses_project_id ON five_whys_analyses (project_id);

CREATE INDEX ix_five_whys_analyses_status ON five_whys_analyses (status);

CREATE TABLE gantt_tasks (
    project_id UUID NOT NULL, 
    parent_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    task_type VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    assignee_id UUID, 
    start_date VARCHAR(20), 
    end_date VARCHAR(20), 
    progress FLOAT NOT NULL, 
    sort_order INTEGER NOT NULL, 
    color VARCHAR(20), 
    linked_entity_type VARCHAR(50), 
    linked_entity_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id), 
    FOREIGN KEY(parent_id) REFERENCES gantt_tasks (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_gantt_tasks_assignee_id ON gantt_tasks (assignee_id);

CREATE INDEX ix_gantt_tasks_parent_id ON gantt_tasks (parent_id);

CREATE INDEX ix_gantt_tasks_project_id ON gantt_tasks (project_id);

CREATE INDEX ix_gantt_tasks_status ON gantt_tasks (status);

CREATE TABLE kanban_boards (
    project_id UUID, 
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    board_type VARCHAR(50) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    show_cycle_time BOOLEAN NOT NULL, 
    show_lead_time BOOLEAN NOT NULL, 
    show_throughput BOOLEAN NOT NULL, 
    show_cfd BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_kanban_boards_project_id ON kanban_boards (project_id);

CREATE TABLE role_permissions (
    project_id UUID, 
    role VARCHAR(50) NOT NULL, 
    resource VARCHAR(50) NOT NULL, 
    action VARCHAR(50) NOT NULL, 
    allowed BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_role_permission_scope UNIQUE (project_id, role, resource, action)
);

CREATE INDEX ix_role_permissions_project_id ON role_permissions (project_id);

CREATE TABLE analysis_participants (
    analysis_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(analysis_id) REFERENCES five_whys_analyses (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_analysis_participants_analysis_id ON analysis_participants (analysis_id);

CREATE INDEX ix_analysis_participants_user_id ON analysis_participants (user_id);

CREATE TABLE automation_runs (
    rule_id UUID NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    event_payload TEXT, 
    result TEXT, 
    executed_at TIMESTAMP WITHOUT TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_automation_run_status CHECK (status in ('pending', 'success', 'failed', 'skipped')), 
    FOREIGN KEY(rule_id) REFERENCES automation_rules (id)
);

CREATE INDEX ix_automation_runs_rule_executed ON automation_runs (rule_id, executed_at);

CREATE TABLE corrective_actions (
    analysis_id UUID NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    assignee_id UUID, 
    due_date VARCHAR(20), 
    status VARCHAR(50) NOT NULL, 
    priority VARCHAR(50) NOT NULL, 
    target_why_level INTEGER, 
    completed_at VARCHAR(30), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(analysis_id) REFERENCES five_whys_analyses (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id)
);

CREATE INDEX ix_corrective_actions_analysis_id ON corrective_actions (analysis_id);

CREATE INDEX ix_corrective_actions_assignee_id ON corrective_actions (assignee_id);

CREATE TABLE dimension_scores (
    record_id UUID NOT NULL, 
    dimension_id UUID NOT NULL, 
    score FLOAT NOT NULL, 
    max_score FLOAT NOT NULL, 
    auto_score FLOAT, 
    manual_score FLOAT, 
    evidence TEXT, 
    comment TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(dimension_id) REFERENCES assessment_dimensions (id), 
    FOREIGN KEY(record_id) REFERENCES assessment_records (id)
);

CREATE INDEX ix_dimension_scores_dimension_id ON dimension_scores (dimension_id);

CREATE INDEX ix_dimension_scores_record_id ON dimension_scores (record_id);

CREATE TABLE gantt_dependencies (
    predecessor_id UUID NOT NULL, 
    successor_id UUID NOT NULL, 
    dep_type VARCHAR(30) NOT NULL, 
    lag_days INTEGER NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(predecessor_id) REFERENCES gantt_tasks (id) ON DELETE CASCADE, 
    FOREIGN KEY(successor_id) REFERENCES gantt_tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_gantt_dependencies_predecessor_id ON gantt_dependencies (predecessor_id);

CREATE INDEX ix_gantt_dependencies_successor_id ON gantt_dependencies (successor_id);

CREATE TABLE kanban_card_moves (
    board_id UUID NOT NULL, 
    work_item_id UUID NOT NULL, 
    from_column VARCHAR(50), 
    to_column VARCHAR(50) NOT NULL, 
    moved_by_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(board_id) REFERENCES kanban_boards (id), 
    FOREIGN KEY(moved_by_id) REFERENCES users (id)
);

CREATE INDEX ix_kanban_card_moves_board_id ON kanban_card_moves (board_id);

CREATE INDEX ix_kanban_card_moves_work_item_id ON kanban_card_moves (work_item_id);

CREATE TABLE kanban_columns (
    board_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    status_key VARCHAR(50) NOT NULL, 
    wip_limit INTEGER, 
    color VARCHAR(20), 
    sort_order INTEGER NOT NULL, 
    is_done_column BOOLEAN NOT NULL, 
    is_blocked_column BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(board_id) REFERENCES kanban_boards (id)
);

CREATE INDEX ix_kanban_columns_board_id ON kanban_columns (board_id);

CREATE TABLE kanban_swimlanes (
    board_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    color VARCHAR(20), 
    sort_order INTEGER NOT NULL, 
    filter_priority VARCHAR(50), 
    filter_type VARCHAR(50), 
    filter_assignee_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(board_id) REFERENCES kanban_boards (id)
);

CREATE INDEX ix_kanban_swimlanes_board_id ON kanban_swimlanes (board_id);

CREATE TABLE process_stages (
    process_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    stage_type VARCHAR(50) NOT NULL, 
    description TEXT, 
    entry_criteria TEXT, 
    exit_criteria TEXT, 
    wip_limit INTEGER, 
    sort_order INTEGER NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(process_id) REFERENCES development_processes (id)
);

CREATE INDEX ix_process_stages_process_id ON process_stages (process_id);

CREATE TABLE why_steps (
    analysis_id UUID NOT NULL, 
    level INTEGER NOT NULL, 
    question TEXT NOT NULL, 
    answer TEXT NOT NULL, 
    evidence TEXT, 
    is_root_cause BOOLEAN NOT NULL, 
    ai_suggested BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(analysis_id) REFERENCES five_whys_analyses (id)
);

CREATE INDEX ix_why_steps_analysis_id ON why_steps (analysis_id);

CREATE INDEX ix_activity_logs_entity_id ON activity_logs (entity_id);

CREATE INDEX ix_activity_logs_user_id ON activity_logs (user_id);

CREATE INDEX ix_api_keys_user_id ON api_keys (user_id);

CREATE INDEX ix_attachments_entity ON attachments (entity_type, entity_id);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

DROP INDEX ix_comments_entity_created;

CREATE INDEX ix_comments_entity ON comments (entity_type, entity_id);

ALTER TABLE components ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE components ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE custom_fields ALTER COLUMN required SET NOT NULL;

ALTER TABLE custom_fields ALTER COLUMN sort_order SET NOT NULL;

CREATE INDEX ix_dev_events_user_id ON dev_events (user_id);

ALTER TABLE integration_events ALTER COLUMN processed SET NOT NULL;

CREATE INDEX ix_integration_events_external_id ON integration_events (external_id);

ALTER TABLE integrations ALTER COLUMN enabled SET NOT NULL;

CREATE INDEX ix_metrics_daily_team_id ON metrics_daily (team_id);

ALTER TABLE notification_preferences ALTER COLUMN enabled SET NOT NULL;

CREATE INDEX ix_notification_preferences_project_id ON notification_preferences (project_id);

CREATE INDEX ix_notifications_project_created ON notifications (project_id, created_at);

CREATE INDEX ix_notifications_related_entity_id ON notifications (related_entity_id);

CREATE INDEX ix_notifications_related_entity_type ON notifications (related_entity_type);

ALTER TABLE outbound_webhooks ALTER COLUMN enabled SET NOT NULL;

ALTER TABLE project_templates ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE project_templates ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE project_versions ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE project_versions ALTER COLUMN updated_at SET NOT NULL;

DROP INDEX ix_requirements_project_status;

CREATE INDEX ix_requirements_assignee_id ON requirements (assignee_id);

CREATE INDEX ix_requirements_parent_id ON requirements (parent_id);

CREATE INDEX ix_requirements_project_id ON requirements (project_id);

CREATE INDEX ix_requirements_status ON requirements (status);

CREATE INDEX ix_risk_alerts_severity ON risk_alerts (severity);

ALTER TABLE saved_filters ALTER COLUMN is_shared SET NOT NULL;

ALTER TABLE security_levels ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE security_levels ALTER COLUMN updated_at SET NOT NULL;

CREATE INDEX ix_sprint_items_assignee_id ON sprint_items (assignee_id);

CREATE INDEX ix_sprint_items_requirement_id ON sprint_items (requirement_id);

CREATE INDEX ix_sprint_items_sprint_id ON sprint_items (sprint_id);

DROP INDEX ix_sprints_project_status;

CREATE INDEX ix_sprints_project_id ON sprints (project_id);

CREATE INDEX ix_sprints_status ON sprints (status);

DROP INDEX ix_test_cases_requirement;

CREATE INDEX ix_test_cases_project_id ON test_cases (project_id);

CREATE INDEX ix_test_run_results_bug_work_item_id ON test_run_results (bug_work_item_id);

CREATE INDEX ix_test_run_results_test_case_id ON test_run_results (test_case_id);

ALTER TABLE time_logs ALTER COLUMN activity_type SET NOT NULL;

DROP INDEX ix_time_logs_user_date;

DROP INDEX ix_time_logs_work_item_date;

ALTER TABLE votes ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE votes ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE watches ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE watches ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE webhook_delivery_logs ALTER COLUMN success SET NOT NULL;

ALTER TABLE webhook_delivery_logs ALTER COLUMN attempts SET NOT NULL;

DROP INDEX ix_wiki_comments_author_id;

DROP INDEX ix_wiki_comments_page_id;

CREATE INDEX ix_wiki_page_versions_page_id ON wiki_page_versions (page_id);

CREATE INDEX ix_wiki_spaces_project_id ON wiki_spaces (project_id);

ALTER TABLE work_item_components ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE work_item_components ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE work_item_security_levels ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE work_item_security_levels ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE work_item_versions ALTER COLUMN created_at SET NOT NULL;

ALTER TABLE work_item_versions ALTER COLUMN updated_at SET NOT NULL;

ALTER TABLE work_items ALTER COLUMN completion_percentage SET NOT NULL;

DROP INDEX ix_work_items_due_date;

DROP INDEX ix_work_items_owner;

DROP INDEX ix_work_items_project_status;

DROP INDEX ix_work_items_project_type;

DROP INDEX ix_work_items_reporter;

DROP INDEX ix_work_items_updated_at;

ALTER TABLE workflow_transitions ADD CONSTRAINT fk_workflow_transitions_team_id FOREIGN KEY(team_id) REFERENCES teams (id);
