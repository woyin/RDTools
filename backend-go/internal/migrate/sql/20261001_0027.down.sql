-- Historical DDL: 20261001_0027_project_timeline.py
DROP INDEX ix_gantt_dependency_mappings_project_status;

DROP TABLE gantt_dependency_mappings;

DROP INDEX ix_gantt_task_mappings_project_status;

DROP TABLE gantt_task_mappings;

DROP INDEX ix_work_items_milestone_id;

ALTER TABLE work_items DROP CONSTRAINT fk_work_items_milestone_id_milestones;

ALTER TABLE work_items DROP COLUMN milestone_id;

