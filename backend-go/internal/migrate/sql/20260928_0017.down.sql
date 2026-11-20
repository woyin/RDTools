-- Historical DDL: 20260928_0017_issue_table_drop.py
ALTER TABLE work_items DROP CONSTRAINT uq_work_items_source_key;

ALTER TABLE work_items DROP COLUMN source_key;

CREATE TABLE issues (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    project_id UUID NOT NULL, 
    issue_key VARCHAR(80) NOT NULL, 
    issue_type VARCHAR(50), 
    summary VARCHAR(500) NOT NULL, 
    description TEXT, 
    status VARCHAR(50), 
    priority VARCHAR(50), 
    severity VARCHAR(50), 
    labels TEXT, 
    environment TEXT, 
    reproduction_steps TEXT, 
    acceptance_criteria TEXT, 
    story_points INTEGER, 
    due_date DATE, 
    ai_triage TEXT, 
    requirement_id UUID, 
    sprint_id UUID, 
    test_case_id UUID, 
    release_id UUID, 
    assignee_id UUID, 
    reporter_id UUID NOT NULL, 
    related_work_item_id UUID, 
    source_key VARCHAR(255), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_issues_issue_key UNIQUE (issue_key), 
    CONSTRAINT uq_issues_source_key UNIQUE (source_key), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    FOREIGN KEY(test_case_id) REFERENCES test_cases (id), 
    FOREIGN KEY(release_id) REFERENCES releases (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id), 
    FOREIGN KEY(reporter_id) REFERENCES users (id), 
    CONSTRAINT fk_issues_related_work_item_id_work_items FOREIGN KEY(related_work_item_id) REFERENCES work_items (id) ON DELETE SET NULL
);

CREATE INDEX ix_issues_project_id ON issues (project_id);

CREATE INDEX ix_issues_issue_key ON issues (issue_key);

CREATE INDEX ix_issues_status ON issues (status);

CREATE INDEX ix_issues_requirement_id ON issues (requirement_id);

CREATE INDEX ix_issues_sprint_id ON issues (sprint_id);

CREATE INDEX ix_issues_test_case_id ON issues (test_case_id);

CREATE INDEX ix_issues_release_id ON issues (release_id);

CREATE INDEX ix_issues_assignee_id ON issues (assignee_id);

CREATE INDEX ix_issues_reporter_id ON issues (reporter_id);

CREATE INDEX ix_issues_related_work_item_id ON issues (related_work_item_id);

