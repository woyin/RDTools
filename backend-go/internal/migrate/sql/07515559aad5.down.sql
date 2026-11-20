-- Historical revision 07515559aad5; source: 07515559aad5_work_item_executable_brief.py
ALTER TABLE work_items DROP CONSTRAINT fk_work_items_target_repository_id;

DROP INDEX ix_work_items_target_repository_id;

ALTER TABLE work_items DROP COLUMN acceptance_items;

ALTER TABLE work_items DROP COLUMN target_repository_id;

ALTER TABLE work_items DROP COLUMN execution_constraints;
