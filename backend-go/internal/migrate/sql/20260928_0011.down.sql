-- Historical revision 20260928_0011; source: 20260928_0011_story_points_resolution_labels.py
DROP TABLE work_item_labels;

DROP INDEX ix_labels_project_id;

DROP TABLE labels;

ALTER TABLE work_items DROP COLUMN resolution;

ALTER TABLE work_items DROP COLUMN story_points;
