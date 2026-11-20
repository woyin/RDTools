-- Historical revision 956d968d2bf6; source: 956d968d2bf6_context_bundles.py
CREATE TABLE context_bundles (
    project_id UUID NOT NULL, 
    work_item_id UUID, 
    created_by UUID NOT NULL, 
    bundle JSON NOT NULL, 
    input_hash VARCHAR(64) NOT NULL, 
    budget_chars INTEGER NOT NULL, 
    omitted_chars INTEGER NOT NULL, 
    missing JSON, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (CURRENT_TIMESTAMP) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(created_by) REFERENCES users (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE SET NULL
);

CREATE INDEX ix_context_bundles_input_hash ON context_bundles (input_hash);

CREATE INDEX ix_context_bundles_project_id ON context_bundles (project_id);

CREATE INDEX ix_context_bundles_work_item_id ON context_bundles (work_item_id);
