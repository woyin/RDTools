-- Historical revision 20260928_0001; source: 20260928_0001_ai_decision_metric_context.py
DROP INDEX ix_ai_decision_events_prompt_version;

DROP INDEX ix_ai_decision_events_task_type;

DROP INDEX ix_ai_decision_events_generation_batch_id;

DROP INDEX ix_ai_decision_events_project_id;

ALTER TABLE ai_decision_events DROP CONSTRAINT fk_ai_decision_events_project_id_projects;

ALTER TABLE ai_decision_events DROP COLUMN generated_at;

ALTER TABLE ai_decision_events DROP COLUMN prompt_version;

ALTER TABLE ai_decision_events DROP COLUMN task_type;

ALTER TABLE ai_decision_events DROP COLUMN generation_batch_id;

ALTER TABLE ai_decision_events DROP COLUMN project_id;
