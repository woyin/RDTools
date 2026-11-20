-- Historical DDL: 20261001_0027_project_timeline.py
ALTER TABLE work_items ADD COLUMN milestone_id UUID;

ALTER TABLE work_items ADD CONSTRAINT fk_work_items_milestone_id_milestones FOREIGN KEY(milestone_id) REFERENCES milestones (id) ON DELETE SET NULL;

CREATE INDEX ix_work_items_milestone_id ON work_items (milestone_id);

CREATE TABLE gantt_task_mappings (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    legacy_task_id UUID NOT NULL, 
    target_entity_type VARCHAR(30), 
    target_entity_id UUID, 
    mapping_status VARCHAR(30) NOT NULL, 
    notes TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(legacy_task_id) REFERENCES gantt_tasks (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_gantt_task_mapping_legacy UNIQUE (legacy_task_id)
);

CREATE INDEX ix_gantt_task_mappings_project_status ON gantt_task_mappings (project_id, mapping_status);

CREATE TABLE gantt_dependency_mappings (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    legacy_dependency_id UUID NOT NULL, 
    work_item_link_id UUID, 
    mapping_status VARCHAR(30) NOT NULL, 
    notes TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(legacy_dependency_id) REFERENCES gantt_dependencies (id) ON DELETE RESTRICT, 
    FOREIGN KEY(work_item_link_id) REFERENCES work_item_links (id) ON DELETE SET NULL, 
    CONSTRAINT uq_gantt_dependency_mapping_legacy UNIQUE (legacy_dependency_id)
);

CREATE INDEX ix_gantt_dependency_mappings_project_status ON gantt_dependency_mappings (project_id, mapping_status);

