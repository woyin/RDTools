-- Historical revision 20260812_0022; source: 20260812_0022_test_case_drafts.py
CREATE TABLE test_case_drafts (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    requirement_id UUID, 
    work_item_id UUID, 
    suggested_by UUID NOT NULL, 
    test_type VARCHAR(50) NOT NULL, 
    payload JSON NOT NULL, 
    accepted BOOLEAN, 
    feedback TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(requirement_id) REFERENCES requirements (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(suggested_by) REFERENCES users (id)
);

CREATE INDEX ix_test_case_drafts_project_id ON test_case_drafts (project_id);

CREATE INDEX ix_test_case_drafts_requirement_id ON test_case_drafts (requirement_id);

CREATE INDEX ix_test_case_drafts_work_item_id ON test_case_drafts (work_item_id);
