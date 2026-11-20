-- Historical revision 4456bc8f455b; source: 4456bc8f455b_typed_ai_drafts.py
CREATE TABLE ai_drafts (
    project_id UUID NOT NULL, 
    kind VARCHAR(50) NOT NULL, 
    created_by UUID NOT NULL, 
    payload_schema_version INTEGER NOT NULL, 
    payload JSON NOT NULL, 
    revision INTEGER NOT NULL, 
    source_ref VARCHAR(255), 
    source_revision INTEGER, 
    source_hash VARCHAR(64), 
    generation_mode VARCHAR(100), 
    generation_model VARCHAR(100), 
    prompt_version VARCHAR(50) NOT NULL, 
    status VARCHAR(20) NOT NULL, 
    decision_note TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(created_by) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_ai_drafts_kind ON ai_drafts (kind);

CREATE INDEX ix_ai_drafts_project_id ON ai_drafts (project_id);

CREATE INDEX ix_ai_drafts_source_ref ON ai_drafts (source_ref);

CREATE INDEX ix_ai_drafts_status ON ai_drafts (status);
