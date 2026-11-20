-- Historical DDL: 20260928_0017_issue_table_drop.py
ALTER TABLE work_items ADD COLUMN source_key VARCHAR(255);

ALTER TABLE work_items ADD CONSTRAINT uq_work_items_source_key UNIQUE (source_key);

DROP TABLE issues;

