-- Historical DDL: 20260930_0022_project_event_sequence.py
DROP INDEX ix_activity_logs_project_sequence;

ALTER TABLE activity_logs DROP CONSTRAINT uq_activity_logs_project_sequence;

ALTER TABLE activity_logs DROP COLUMN project_sequence;

ALTER TABLE projects DROP COLUMN event_sequence;

