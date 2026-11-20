-- Historical revision cd3b5f67890a; source: cd3b5f67890a_add_dev_metrics.py
CREATE TABLE work_item_metrics (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    work_item_id UUID NOT NULL, 
    project_id UUID, 
    metric_type VARCHAR(50) NOT NULL, 
    value_seconds FLOAT NOT NULL, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    completed_at TIMESTAMP WITHOUT TIME ZONE, 
    phase_breakdown TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_work_item_metrics_work_item_id ON work_item_metrics (work_item_id);

CREATE INDEX ix_work_item_metrics_project_id ON work_item_metrics (project_id);

CREATE INDEX ix_work_item_metrics_metric_type ON work_item_metrics (metric_type);

CREATE TABLE metrics_daily (
    id UUID NOT NULL, 
    date TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    project_id UUID, 
    team_id UUID, 
    metric_name VARCHAR(80) NOT NULL, 
    p50 FLOAT, 
    p75 FLOAT, 
    p90 FLOAT, 
    p95 FLOAT, 
    avg FLOAT, 
    count INTEGER DEFAULT '0' NOT NULL, 
    extra TEXT, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(team_id) REFERENCES teams (id)
);

CREATE INDEX ix_metrics_daily_date ON metrics_daily (date);

CREATE INDEX ix_metrics_daily_project_id ON metrics_daily (project_id);

CREATE INDEX ix_metrics_daily_metric_name ON metrics_daily (metric_name);

CREATE TABLE dev_events (
    id UUID NOT NULL, 
    project_id UUID, 
    user_id UUID, 
    event_type VARCHAR(80) NOT NULL, 
    entity_type VARCHAR(50), 
    entity_id VARCHAR(36), 
    summary VARCHAR(500) NOT NULL, 
    payload TEXT, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_dev_events_project_id ON dev_events (project_id);

CREATE INDEX ix_dev_events_event_type ON dev_events (event_type);

CREATE INDEX ix_dev_events_created_at ON dev_events (created_at);
