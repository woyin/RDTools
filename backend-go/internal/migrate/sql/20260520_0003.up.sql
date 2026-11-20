-- Historical revision 20260520_0003; source: 20260520_0003_sp1_work_item_upgrade.py
ALTER TABLE work_items ADD COLUMN start_date DATE;

ALTER TABLE work_items ADD COLUMN original_estimate FLOAT;

ALTER TABLE work_items ADD COLUMN remaining_estimate FLOAT;

ALTER TABLE work_items ADD COLUMN completion_percentage FLOAT DEFAULT '0.0';

CREATE TABLE custom_fields (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    field_key VARCHAR(100) NOT NULL, 
    field_type VARCHAR(50) NOT NULL, 
    options TEXT, 
    required BOOLEAN, 
    default_value VARCHAR(500), 
    description VARCHAR(500), 
    sort_order INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT uq_custom_field_project_key UNIQUE (project_id, field_key)
);

CREATE INDEX ix_custom_fields_project_id ON custom_fields (project_id);

CREATE TABLE custom_field_values (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    work_item_id UUID NOT NULL, 
    field_id UUID NOT NULL, 
    value_text VARCHAR(2000), 
    value_number FLOAT, 
    value_date DATE, 
    value_json TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(field_id) REFERENCES custom_fields (id) ON DELETE CASCADE, 
    CONSTRAINT uq_field_value_item_field UNIQUE (work_item_id, field_id)
);

CREATE INDEX ix_custom_field_values_work_item_id ON custom_field_values (work_item_id);

CREATE INDEX ix_custom_field_values_field_id ON custom_field_values (field_id);

CREATE TABLE saved_filters (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    owner_id UUID NOT NULL, 
    project_id UUID, 
    is_shared BOOLEAN, 
    conditions TEXT NOT NULL, 
    sort TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_saved_filters_owner_id ON saved_filters (owner_id);

CREATE INDEX ix_saved_filters_project_id ON saved_filters (project_id);

CREATE TABLE time_logs (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    work_item_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    hours FLOAT NOT NULL, 
    logged_date DATE NOT NULL, 
    description TEXT, 
    activity_type VARCHAR(50), 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_time_logs_work_item_id ON time_logs (work_item_id);

CREATE INDEX ix_time_logs_user_id ON time_logs (user_id);

CREATE INDEX ix_time_logs_logged_date ON time_logs (logged_date);

CREATE TABLE ai_schedule_suggestions (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    sprint_id UUID, 
    project_id UUID NOT NULL, 
    suggested_by UUID NOT NULL, 
    suggestion TEXT NOT NULL, 
    accepted BOOLEAN, 
    feedback TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(suggested_by) REFERENCES users (id)
);

CREATE INDEX ix_ai_schedule_suggestions_sprint_id ON ai_schedule_suggestions (sprint_id);

CREATE INDEX ix_ai_schedule_suggestions_project_id ON ai_schedule_suggestions (project_id);

CREATE TABLE risk_alerts (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    risk_type VARCHAR(50) NOT NULL, 
    severity VARCHAR(50) NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    description TEXT NOT NULL, 
    evidence TEXT NOT NULL, 
    suggested_action TEXT, 
    status VARCHAR(50) NOT NULL, 
    acknowledged_by UUID, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(acknowledged_by) REFERENCES users (id)
);

CREATE INDEX ix_risk_alerts_project_id ON risk_alerts (project_id);

CREATE INDEX ix_risk_alerts_risk_type ON risk_alerts (risk_type);

CREATE INDEX ix_risk_alerts_status ON risk_alerts (status);

CREATE TABLE sprint_snapshots (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    sprint_id UUID NOT NULL, 
    snapshot_date DATE NOT NULL, 
    total_items INTEGER DEFAULT '0' NOT NULL, 
    completed_items INTEGER DEFAULT '0' NOT NULL, 
    total_points INTEGER DEFAULT '0' NOT NULL, 
    completed_points INTEGER DEFAULT '0' NOT NULL, 
    remaining_hours INTEGER DEFAULT '0' NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    CONSTRAINT uq_sprint_snapshot_sprint_date UNIQUE (sprint_id, snapshot_date)
);

CREATE INDEX ix_sprint_snapshots_sprint_id ON sprint_snapshots (sprint_id);

CREATE TABLE dashboards (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    owner_id UUID NOT NULL, 
    project_id UUID, 
    name VARCHAR(255) NOT NULL, 
    is_shared BOOLEAN DEFAULT 'false' NOT NULL, 
    layout TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_dashboards_owner_id ON dashboards (owner_id);

CREATE INDEX ix_dashboards_project_id ON dashboards (project_id);

CREATE TABLE dashboard_widgets (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    dashboard_id UUID NOT NULL, 
    widget_type VARCHAR(50) NOT NULL, 
    title VARCHAR(255) NOT NULL, 
    config TEXT, 
    position_x INTEGER DEFAULT '0' NOT NULL, 
    position_y INTEGER DEFAULT '0' NOT NULL, 
    width INTEGER DEFAULT '4' NOT NULL, 
    height INTEGER DEFAULT '3' NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(dashboard_id) REFERENCES dashboards (id)
);

CREATE INDEX ix_dashboard_widgets_dashboard_id ON dashboard_widgets (dashboard_id);

CREATE TABLE integrations (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    integration_type VARCHAR(50) NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    config TEXT, 
    enabled BOOLEAN, 
    webhook_token VARCHAR(64) NOT NULL, 
    last_sync_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    CONSTRAINT ck_integration_type CHECK (integration_type in ('github', 'gitlab', 'jenkins', 'github_actions', 'feishu', 'dingtalk', 'slack', 'generic_webhook')), 
    UNIQUE (webhook_token)
);

CREATE INDEX ix_integrations_project_id ON integrations (project_id);

CREATE INDEX ix_integrations_project_type ON integrations (project_id, integration_type);

CREATE INDEX ix_integrations_project_enabled ON integrations (project_id, enabled);

CREATE TABLE integration_events (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    integration_id UUID NOT NULL, 
    event_type VARCHAR(50) NOT NULL, 
    external_id VARCHAR(255), 
    payload TEXT, 
    processed BOOLEAN, 
    result TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(integration_id) REFERENCES integrations (id), 
    CONSTRAINT ck_integration_event_type CHECK (event_type in ('push', 'pull_request', 'pull_request_merge', 'build_started', 'build_completed', 'im_command', 'im_message', 'custom'))
);

CREATE INDEX ix_integration_events_integration_id ON integration_events (integration_id);

CREATE INDEX ix_integration_events_integration_processed ON integration_events (integration_id, processed);

CREATE TABLE outbound_webhooks (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    url VARCHAR(1000) NOT NULL, 
    secret VARCHAR(255), 
    events TEXT, 
    headers TEXT, 
    enabled BOOLEAN, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_outbound_webhooks_project_id ON outbound_webhooks (project_id);

CREATE INDEX ix_outbound_webhooks_project_enabled ON outbound_webhooks (project_id, enabled);

CREATE TABLE webhook_delivery_logs (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    webhook_id UUID NOT NULL, 
    event_type VARCHAR(100) NOT NULL, 
    payload TEXT, 
    status_code INTEGER, 
    response_body TEXT, 
    success BOOLEAN, 
    attempts INTEGER, 
    delivered_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(webhook_id) REFERENCES outbound_webhooks (id)
);

CREATE INDEX ix_webhook_delivery_logs_webhook_id ON webhook_delivery_logs (webhook_id);

CREATE INDEX ix_webhook_delivery_logs_webhook_created ON webhook_delivery_logs (webhook_id, created_at);

CREATE TABLE attachments (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id UUID NOT NULL, 
    uploaded_by UUID NOT NULL, 
    filename VARCHAR(500) NOT NULL, 
    content_type VARCHAR(255) NOT NULL, 
    file_size BIGINT NOT NULL, 
    storage_path TEXT NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(uploaded_by) REFERENCES users (id)
);

CREATE INDEX ix_attachments_entity_type ON attachments (entity_type);

CREATE INDEX ix_attachments_entity_id ON attachments (entity_id);

CREATE INDEX ix_attachments_uploaded_by ON attachments (uploaded_by);

CREATE TABLE notification_preferences (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    user_id UUID NOT NULL, 
    event_type VARCHAR(100) NOT NULL, 
    channels TEXT, 
    project_id UUID, 
    enabled BOOLEAN, 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_notification_preferences_user_id ON notification_preferences (user_id);

CREATE TABLE audit_logs (
    id UUID NOT NULL, 
    user_id UUID, 
    action VARCHAR(100) NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    entity_id VARCHAR(36), 
    changes TEXT, 
    ip_address VARCHAR(45), 
    user_agent VARCHAR(500), 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_audit_logs_user_id ON audit_logs (user_id);

CREATE INDEX ix_audit_logs_action ON audit_logs (action);

CREATE INDEX ix_audit_logs_entity_type ON audit_logs (entity_type);

CREATE INDEX ix_audit_logs_entity_id ON audit_logs (entity_id);

ALTER TABLE notifications ADD COLUMN mention_context VARCHAR(200);

ALTER TABLE notifications ADD COLUMN related_entity_type VARCHAR(50);

ALTER TABLE notifications ADD COLUMN related_entity_id UUID;
