-- Historical DDL: 20261001_0032_project_reports.py
CREATE TABLE project_reports (
    project_id UUID NOT NULL, 
    draft_id UUID NOT NULL, 
    report_type VARCHAR(30) NOT NULL, 
    date_from DATE NOT NULL, 
    date_to DATE NOT NULL, 
    as_of DATE NOT NULL, 
    metrics JSON NOT NULL, 
    narrative JSON NOT NULL, 
    created_by UUID NOT NULL, 
    published_by UUID NOT NULL, 
    published_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(draft_id) REFERENCES ai_drafts (id) ON DELETE RESTRICT, 
    FOREIGN KEY(created_by) REFERENCES users (id), 
    FOREIGN KEY(published_by) REFERENCES users (id), 
    CONSTRAINT uq_project_reports_draft UNIQUE (draft_id)
);

CREATE INDEX ix_project_reports_project_id ON project_reports (project_id);

CREATE INDEX ix_project_reports_project_published ON project_reports (project_id, published_at);

