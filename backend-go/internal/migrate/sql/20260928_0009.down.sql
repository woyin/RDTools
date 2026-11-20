-- Historical revision 20260928_0009; source: 20260928_0009_work_item_keys.py
DROP INDEX ix_work_item_key_aliases_work_item_id;

DROP INDEX ix_work_item_key_aliases_key;

DROP TABLE work_item_key_aliases;

ALTER TABLE work_items DROP CONSTRAINT uq_work_item_project_number;

ALTER TABLE work_items DROP COLUMN number;

ALTER TABLE projects DROP COLUMN next_work_item_number;
