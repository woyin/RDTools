-- Historical DDL: 20260928_0014_requirement_merge.py
CREATE TABLE legacy_id_map (
    id UUID NOT NULL, 
    entity_type VARCHAR(50) NOT NULL, 
    legacy_id UUID NOT NULL, 
    work_item_id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_legacy_id_map_entity_legacy UNIQUE (entity_type, legacy_id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE CASCADE
);

CREATE INDEX ix_legacy_id_map_entity_type ON legacy_id_map (entity_type);

CREATE INDEX ix_legacy_id_map_work_item_id ON legacy_id_map (work_item_id);

ALTER TABLE work_items ADD COLUMN requirement_kind VARCHAR(50);

CREATE INDEX ix_work_items_requirement_kind ON work_items (requirement_kind);

ALTER TABLE work_items ADD COLUMN business_value TEXT;

ALTER TABLE work_items ADD COLUMN value_outcome VARCHAR(255);

CREATE INDEX ix_work_items_value_outcome ON work_items (value_outcome);

ALTER TABLE work_items ADD COLUMN value_metric VARCHAR(255);

ALTER TABLE work_items ADD COLUMN stakeholder VARCHAR(255);

