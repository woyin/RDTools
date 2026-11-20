-- Historical DDL: 20261001_0023_workflow_statuses.py
CREATE TABLE workflow_statuses (
    project_id UUID NOT NULL, 
    key VARCHAR(50) NOT NULL, 
    name VARCHAR(80) NOT NULL, 
    category VARCHAR(20) NOT NULL, 
    position INTEGER NOT NULL, 
    is_system BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_workflow_status_category CHECK (category IN ('todo', 'in_progress', 'done')), 
    CONSTRAINT ck_workflow_status_position CHECK (position >= 0), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    CONSTRAINT uq_workflow_status_project_key UNIQUE (project_id, key)
);

CREATE INDEX ix_workflow_statuses_project_id ON workflow_statuses (project_id);

