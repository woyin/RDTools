-- Historical DDL: 20260928_0015_drop_requirements.py
CREATE TABLE requirements (
    id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    parent_id UUID, 
    work_item_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    type VARCHAR(50) NOT NULL, 
    priority VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    assignee_id UUID, 
    reporter_id UUID NOT NULL, 
    acceptance_criteria TEXT, 
    notes TEXT, 
    business_value TEXT, 
    value_outcome VARCHAR(255), 
    value_metric VARCHAR(255), 
    stakeholder VARCHAR(255), 
    sort_order INTEGER NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(), 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(parent_id) REFERENCES requirements (id), 
    CONSTRAINT fk_requirements_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(assignee_id) REFERENCES users (id), 
    FOREIGN KEY(reporter_id) REFERENCES users (id)
);

CREATE INDEX ix_requirements_project_id ON requirements (project_id);

CREATE INDEX ix_requirements_parent_id ON requirements (parent_id);

CREATE INDEX ix_requirements_work_item_id ON requirements (work_item_id);

CREATE INDEX ix_requirements_status ON requirements (status);

CREATE INDEX ix_requirements_assignee_id ON requirements (assignee_id);

CREATE INDEX ix_requirements_reporter_id ON requirements (reporter_id);

CREATE INDEX ix_requirements_value_outcome ON requirements (value_outcome);

ALTER TABLE test_cases ADD COLUMN requirement_id UUID;
ALTER TABLE test_case_drafts ADD COLUMN requirement_id UUID;
ALTER TABLE sprint_items ADD COLUMN requirement_id UUID;
CREATE INDEX ix_test_cases_requirement_id ON test_cases (requirement_id);

CREATE INDEX ix_test_case_drafts_requirement_id ON test_case_drafts (requirement_id);

CREATE INDEX ix_sprint_items_requirement_id ON sprint_items (requirement_id);

ALTER TABLE issues ADD CONSTRAINT fk_issues_requirement_id FOREIGN KEY(requirement_id) REFERENCES requirements (id);

