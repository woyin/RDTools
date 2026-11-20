-- Historical revision 20260928_0011; source: 20260928_0011_story_points_resolution_labels.py
ALTER TABLE work_items ADD COLUMN story_points FLOAT;

ALTER TABLE work_items ADD COLUMN resolution VARCHAR(30);

CREATE TABLE labels (
    id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    name_lower VARCHAR(100) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_labels_project_name_lower UNIQUE (project_id, name_lower), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX ix_labels_project_id ON labels (project_id);

CREATE TABLE work_item_labels (
    work_item_id UUID NOT NULL, 
    label_id UUID NOT NULL, 
    PRIMARY KEY (work_item_id, label_id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE, 
    FOREIGN KEY(label_id) REFERENCES labels (id) ON DELETE CASCADE
);
