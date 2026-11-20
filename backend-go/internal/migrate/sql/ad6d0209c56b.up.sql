-- Historical revision ad6d0209c56b; source: ad6d0209c56b_ai_draft_decision_receipts.py
ALTER TABLE work_items ADD COLUMN clarification_questions JSON DEFAULT '[]' NOT NULL;

ALTER TABLE work_items ALTER COLUMN clarification_questions DROP DEFAULT;

CREATE TABLE ai_draft_adoptions (
    id UUID NOT NULL, 
    draft_id UUID NOT NULL, 
    operation_id VARCHAR(100), 
    request_hash VARCHAR(64), 
    decision BOOLEAN NOT NULL, 
    decided_by UUID NOT NULL, 
    created_case_ids JSON, 
    feedback TEXT, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(draft_id) REFERENCES ai_drafts (id) ON DELETE CASCADE, 
    FOREIGN KEY(decided_by) REFERENCES users (id), 
    CONSTRAINT uq_ai_draft_operation UNIQUE (draft_id, operation_id)
);

CREATE INDEX ix_ai_draft_adoptions_draft_id ON ai_draft_adoptions (draft_id);

INSERT INTO ai_draft_adoptions (
            id, draft_id, operation_id, request_hash, decision, decided_by,
            created_case_ids, feedback, created_at, updated_at
        )
        SELECT receipt.id, receipt.draft_id, receipt.operation_id,
               receipt.request_hash, receipt.decision, receipt.decided_by,
               receipt.created_case_ids, receipt.feedback,
               receipt.created_at, receipt.updated_at
        FROM draft_adoptions AS receipt
        JOIN ai_drafts AS draft ON draft.id = receipt.draft_id;
