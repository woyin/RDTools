-- Historical DDL: 20260928_0016_issue_merge.py
ALTER TABLE work_items ADD COLUMN severity VARCHAR(50);

ALTER TABLE work_items ADD COLUMN environment TEXT;

ALTER TABLE work_items ADD COLUMN reproduction_steps TEXT;

