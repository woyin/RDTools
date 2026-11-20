-- Historical revision 0834669afbeb; source: 0834669afbeb_delivery_artifacts.py
CREATE TABLE delivery_artifacts (
    project_id UUID NOT NULL, 
    run_id UUID, 
    attempt INTEGER NOT NULL, 
    created_by UUID NOT NULL, 
    kind VARCHAR(50) NOT NULL, 
    base_revision VARCHAR(64), 
    head_revision VARCHAR(64), 
    target_tree VARCHAR(64), 
    sha256 VARCHAR(64) NOT NULL, 
    size_bytes INTEGER NOT NULL, 
    storage_path VARCHAR(1000) NOT NULL, 
    manifest JSON, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(created_by) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(run_id) REFERENCES coding_agent_runs (id) ON DELETE SET NULL
);

CREATE INDEX ix_delivery_artifacts_project_created ON delivery_artifacts (project_id, created_at);

CREATE INDEX ix_delivery_artifacts_project_id ON delivery_artifacts (project_id);

CREATE INDEX ix_delivery_artifacts_run_id ON delivery_artifacts (run_id);

CREATE INDEX ix_delivery_artifacts_sha256 ON delivery_artifacts (sha256);
