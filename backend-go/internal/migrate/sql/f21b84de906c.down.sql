-- Historical revision f21b84de906c; source: f21b84de906c_explicit_job_lineage.py
ALTER TABLE ai_usage_records DROP CONSTRAINT ck_usage_attempt_requires_job;

ALTER TABLE ai_usage_records DROP CONSTRAINT fk_usage_job_project;

ALTER TABLE ai_usage_records DROP CONSTRAINT fk_usage_attempt_job;

ALTER TABLE ai_usage_records DROP CONSTRAINT fk_usage_work_item;

DROP INDEX ix_ai_usage_records_job_id;

ALTER TABLE ai_usage_records DROP COLUMN job_id;

DROP INDEX ix_ai_usage_records_attempt_id;

ALTER TABLE ai_usage_records DROP COLUMN attempt_id;

DROP INDEX ix_ai_usage_records_work_item_id;

ALTER TABLE ai_usage_records DROP COLUMN work_item_id;

ALTER TABLE execution_attempts DROP CONSTRAINT uq_execution_attempt_id_job;

ALTER TABLE execution_jobs DROP CONSTRAINT fk_job_agent_run_project;

ALTER TABLE execution_jobs DROP CONSTRAINT fk_job_coding_run_project;

ALTER TABLE execution_jobs DROP CONSTRAINT ck_job_lineage_status;

ALTER TABLE execution_jobs DROP CONSTRAINT ck_job_one_run_type;

ALTER TABLE execution_jobs DROP CONSTRAINT ck_job_run_action;

ALTER TABLE execution_jobs DROP CONSTRAINT uq_execution_job_id_project;

DROP INDEX ix_execution_jobs_agent_run_id;

ALTER TABLE execution_jobs DROP COLUMN agent_run_id;

DROP INDEX ix_execution_jobs_coding_run_id;

ALTER TABLE execution_jobs DROP COLUMN coding_run_id;

ALTER TABLE execution_jobs DROP COLUMN lineage_status;

ALTER TABLE coding_agent_runs DROP CONSTRAINT uq_coding_run_id_project;

ALTER TABLE agent_runs DROP CONSTRAINT uq_agent_run_id_project;
