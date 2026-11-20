-- Historical revision 20260928_0012; source: 20260928_0012_work_item_rank.py
ALTER TABLE work_items ADD COLUMN rank VARCHAR(64) COLLATE "C";

CREATE INDEX ix_work_items_project_rank ON work_items (project_id, rank);

ALTER TABLE work_items ADD CONSTRAINT uq_work_item_project_rank UNIQUE (project_id, rank);
