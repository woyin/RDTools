-- Historical revision ca7758022051; source: ca7758022051_review_records.py
CREATE TABLE review_records (
    project_id UUID NOT NULL, 
    snapshot_ref VARCHAR(255) NOT NULL, 
    prompt_version VARCHAR(50) NOT NULL, 
    model_name VARCHAR(100), 
    review_status VARCHAR(20) NOT NULL, 
    covered_files JSON, 
    omitted_files JSON, 
    findings JSON, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_review_records_project_id ON review_records (project_id);

CREATE INDEX ix_review_records_snapshot_ref ON review_records (snapshot_ref);
