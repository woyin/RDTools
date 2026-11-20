-- Historical revision f21b84de906c; source: f21b84de906c_explicit_job_lineage.py
ALTER TABLE agent_runs ADD CONSTRAINT uq_agent_run_id_project UNIQUE (id, project_id);

ALTER TABLE coding_agent_runs ADD CONSTRAINT uq_coding_run_id_project UNIQUE (id, project_id);

ALTER TABLE execution_jobs ADD COLUMN agent_run_id UUID;

ALTER TABLE execution_jobs ADD COLUMN coding_run_id UUID;

ALTER TABLE execution_jobs ADD COLUMN lineage_status VARCHAR(30) DEFAULT 'legacy_unresolved' NOT NULL;

CREATE INDEX ix_execution_jobs_agent_run_id ON execution_jobs (agent_run_id);

CREATE INDEX ix_execution_jobs_coding_run_id ON execution_jobs (coding_run_id);

ALTER TABLE execution_jobs ADD CONSTRAINT uq_execution_job_id_project UNIQUE (id, project_id);

ALTER TABLE execution_jobs ADD CONSTRAINT ck_job_one_run_type CHECK (agent_run_id IS NULL OR coding_run_id IS NULL);

ALTER TABLE execution_jobs ADD CONSTRAINT ck_job_lineage_status CHECK ((lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL));

ALTER TABLE execution_jobs ADD CONSTRAINT ck_job_run_action CHECK ((agent_run_id IS NULL OR action = 'agent_run') AND (coding_run_id IS NULL OR action = 'coding_run'));

ALTER TABLE execution_jobs ADD CONSTRAINT fk_job_agent_run_project FOREIGN KEY(agent_run_id, project_id) REFERENCES agent_runs (id, project_id);

ALTER TABLE execution_jobs ADD CONSTRAINT fk_job_coding_run_project FOREIGN KEY(coding_run_id, project_id) REFERENCES coding_agent_runs (id, project_id);

ALTER TABLE execution_attempts ADD CONSTRAINT uq_execution_attempt_id_job UNIQUE (id, job_id);

ALTER TABLE ai_usage_records ADD COLUMN job_id UUID;

ALTER TABLE ai_usage_records ADD COLUMN attempt_id UUID;

ALTER TABLE ai_usage_records ADD COLUMN work_item_id UUID;

CREATE INDEX ix_ai_usage_records_job_id ON ai_usage_records (job_id);

CREATE INDEX ix_ai_usage_records_attempt_id ON ai_usage_records (attempt_id);

CREATE INDEX ix_ai_usage_records_work_item_id ON ai_usage_records (work_item_id);

ALTER TABLE ai_usage_records ADD CONSTRAINT fk_usage_job_project FOREIGN KEY(job_id, project_id) REFERENCES execution_jobs (id, project_id);

ALTER TABLE ai_usage_records ADD CONSTRAINT fk_usage_attempt_job FOREIGN KEY(attempt_id, job_id) REFERENCES execution_attempts (id, job_id);

ALTER TABLE ai_usage_records ADD CONSTRAINT fk_usage_work_item FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE SET NULL;

ALTER TABLE ai_usage_records ADD CONSTRAINT ck_usage_attempt_requires_job CHECK (attempt_id IS NULL OR job_id IS NOT NULL);
