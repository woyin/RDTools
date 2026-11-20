-- Historical revision d072d200fff8; source: d072d200fff8_test_draft_versioning_and_adoption_.py
CREATE TABLE draft_adoptions (
    draft_id UUID NOT NULL, 
    operation_id VARCHAR(100), 
    request_hash VARCHAR(64), 
    decision BOOLEAN NOT NULL, 
    decided_by UUID NOT NULL, 
    created_case_ids JSON, 
    feedback TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(decided_by) REFERENCES users (id), 
    FOREIGN KEY(draft_id) REFERENCES test_case_drafts (id), 
    CONSTRAINT uq_draft_operation UNIQUE (draft_id, operation_id)
);

CREATE INDEX ix_draft_adoptions_draft_id ON draft_adoptions (draft_id);

ALTER TABLE test_case_drafts ADD COLUMN revision INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE test_case_drafts ADD COLUMN original_payload JSON;

ALTER TABLE test_case_drafts ADD COLUMN source_revision INTEGER;

ALTER TABLE test_case_drafts ADD COLUMN source_hash VARCHAR(64);

ALTER TABLE test_case_drafts ADD COLUMN generation_mode VARCHAR(100);

ALTER TABLE test_case_drafts ADD COLUMN generation_model VARCHAR(100);

ALTER TABLE test_case_drafts ADD COLUMN prompt_version VARCHAR(50) DEFAULT 'unknown' NOT NULL;
