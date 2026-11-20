-- Historical DDL: 20261001_0030_ai_work_item_summaries.py
CREATE TABLE ai_work_item_summaries (
    work_item_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    source_hash VARCHAR(64) NOT NULL, 
    source_revision INTEGER NOT NULL, 
    max_length VARCHAR(20) NOT NULL, 
    summary TEXT NOT NULL, 
    key_points JSON NOT NULL, 
    generation_model VARCHAR(255), 
    prompt_version VARCHAR(100) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    CONSTRAINT uq_ai_work_item_summary_source_length UNIQUE (work_item_id, source_hash, max_length)
);

CREATE INDEX ix_ai_work_item_summaries_work_item_id ON ai_work_item_summaries (work_item_id);

CREATE INDEX ix_ai_work_item_summaries_project_id ON ai_work_item_summaries (project_id);

CREATE INDEX ix_ai_work_item_summaries_work_item_source ON ai_work_item_summaries (work_item_id, source_hash);

