-- Historical revision b8c4d0e2f6a3; source: b8c4d0e2f6a3_add_learned_constraints.py
CREATE TABLE project_learned_constraints (
    id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    category VARCHAR(50) NOT NULL, 
    constraint_text TEXT NOT NULL, 
    anti_pattern_example TEXT, 
    source_work_item_id UUID, 
    status VARCHAR(20) DEFAULT 'active' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(source_work_item_id) REFERENCES work_items (id) ON DELETE SET NULL
);

CREATE INDEX ix_learned_constraints_project_status ON project_learned_constraints (project_id, status);
