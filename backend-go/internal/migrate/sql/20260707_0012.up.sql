-- Historical revision 20260707_0012; source: 20260707_0012_project_milestones.py
CREATE TABLE milestones (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) DEFAULT 'open' NOT NULL, 
    due_date TIMESTAMP WITHOUT TIME ZONE, 
    completed_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_milestones_project_id ON milestones (project_id);

CREATE INDEX ix_milestones_status ON milestones (status);
