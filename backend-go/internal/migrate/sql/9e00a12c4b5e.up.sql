-- Historical revision 9e00a12c4b5e; source: 9e00a12c4b5e_add_ai_usage_records.py
CREATE TABLE ai_usage_records (
    id UUID NOT NULL, 
    call_id VARCHAR(255) NOT NULL, 
    project_id UUID NOT NULL, 
    user_id UUID, 
    task_type VARCHAR(50) NOT NULL, 
    subject_id VARCHAR(255), 
    run_id UUID, 
    draft_id UUID, 
    provider VARCHAR(50) NOT NULL, 
    model VARCHAR(100) NOT NULL, 
    prompt_version VARCHAR(50), 
    prompt_tokens INTEGER DEFAULT '0' NOT NULL, 
    completion_tokens INTEGER DEFAULT '0' NOT NULL, 
    cached_tokens INTEGER DEFAULT '0' NOT NULL, 
    total_tokens INTEGER DEFAULT '0' NOT NULL, 
    latency_ms INTEGER, 
    pricing_version VARCHAR(50) DEFAULT '2026-q1' NOT NULL, 
    cost_usd NUMERIC(12, 6), 
    measurement_status VARCHAR(50) DEFAULT 'measured' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX ix_ai_usage_records_call_id ON ai_usage_records (call_id);

CREATE INDEX ix_ai_usage_records_subject_id ON ai_usage_records (subject_id);

CREATE INDEX ix_ai_usage_records_project_id ON ai_usage_records (project_id);

CREATE INDEX ix_ai_usage_records_user_id ON ai_usage_records (user_id);

CREATE INDEX ix_ai_usage_records_task_type ON ai_usage_records (task_type);

CREATE INDEX ix_ai_usage_records_run_id ON ai_usage_records (run_id);

CREATE INDEX ix_ai_usage_records_draft_id ON ai_usage_records (draft_id);
