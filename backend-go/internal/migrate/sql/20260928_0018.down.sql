-- Historical DDL: 20260928_0018_sprint_item_membership.py
ALTER TABLE sprint_items DROP CONSTRAINT uq_sprint_item_sprint_work_item;

ALTER TABLE sprint_items ADD COLUMN item_type VARCHAR(50) DEFAULT 'task' NOT NULL;

ALTER TABLE sprint_items ADD COLUMN title VARCHAR(500) DEFAULT '' NOT NULL;

ALTER TABLE sprint_items ADD COLUMN description TEXT;

ALTER TABLE sprint_items ADD COLUMN status VARCHAR(50) DEFAULT 'todo' NOT NULL;

ALTER TABLE sprint_items ADD COLUMN story_points INTEGER;

ALTER TABLE sprint_items ALTER COLUMN work_item_id DROP NOT NULL;

