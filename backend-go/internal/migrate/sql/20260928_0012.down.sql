-- Historical revision 20260928_0012; source: 20260928_0012_work_item_rank.py
ALTER TABLE work_items DROP CONSTRAINT uq_work_item_project_rank;

DROP INDEX ix_work_items_project_rank;

ALTER TABLE work_items DROP COLUMN rank;
