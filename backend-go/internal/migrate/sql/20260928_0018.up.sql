-- Historical DDL: 20260928_0018_sprint_item_membership.py
ALTER TABLE sprint_items ALTER COLUMN work_item_id SET NOT NULL;

ALTER TABLE sprint_items DROP COLUMN story_points;

ALTER TABLE sprint_items DROP COLUMN status;

ALTER TABLE sprint_items DROP COLUMN description;

ALTER TABLE sprint_items DROP COLUMN title;

ALTER TABLE sprint_items DROP COLUMN item_type;

ALTER TABLE sprint_items ADD CONSTRAINT uq_sprint_item_sprint_work_item UNIQUE (sprint_id, work_item_id);

