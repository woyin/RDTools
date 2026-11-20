-- Historical revision f795d67bd431; source: f795d67bd431_sprint_item_reviewer.py
ALTER TABLE sprint_items DROP CONSTRAINT fk_sprint_items_reviewer_id;

DROP INDEX ix_sprint_items_reviewer_id;

ALTER TABLE sprint_items DROP COLUMN reviewer_id;
