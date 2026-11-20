-- Historical revision 20260928_0009; source: 20260928_0009_work_item_keys.py
ALTER TABLE work_items ADD COLUMN number INTEGER;

ALTER TABLE projects ADD COLUMN next_work_item_number INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE work_items ADD CONSTRAINT uq_work_item_project_number UNIQUE (project_id, number);

CREATE TABLE work_item_key_aliases (
    id UUID NOT NULL, 
    key VARCHAR(100) NOT NULL, 
    work_item_id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX ix_work_item_key_aliases_key ON work_item_key_aliases (key);

CREATE INDEX ix_work_item_key_aliases_work_item_id ON work_item_key_aliases (work_item_id);
