-- Historical revision 20260928_0001; source: 20260928_0001_ai_decision_metric_context.py
ALTER TABLE ai_decision_events ADD COLUMN project_id UUID;

ALTER TABLE ai_decision_events ADD COLUMN generation_batch_id UUID;

ALTER TABLE ai_decision_events ADD COLUMN task_type VARCHAR(50);

ALTER TABLE ai_decision_events ADD COLUMN prompt_version VARCHAR(50);

ALTER TABLE ai_decision_events ADD COLUMN generated_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE ai_decision_events ADD CONSTRAINT fk_ai_decision_events_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE SET NULL;

CREATE INDEX ix_ai_decision_events_project_id ON ai_decision_events (project_id);

CREATE INDEX ix_ai_decision_events_generation_batch_id ON ai_decision_events (generation_batch_id);

CREATE INDEX ix_ai_decision_events_task_type ON ai_decision_events (task_type);

CREATE INDEX ix_ai_decision_events_prompt_version ON ai_decision_events (prompt_version);
