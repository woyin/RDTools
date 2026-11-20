-- Historical DDL: 20260930_0022_project_event_sequence.py
ALTER TABLE activity_logs ADD CONSTRAINT uq_activity_logs_project_sequence UNIQUE (project_id, project_sequence);

CREATE INDEX ix_activity_logs_project_sequence ON activity_logs (project_id, project_sequence);

