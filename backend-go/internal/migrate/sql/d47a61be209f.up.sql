-- Historical revision d47a61be209f; source: d47a61be209f_tool_operation_receipts.py
ALTER TABLE agent_run_steps ADD COLUMN operation_id UUID;

ALTER TABLE agent_run_steps ADD COLUMN input_hash VARCHAR(64);

ALTER TABLE agent_run_steps ADD COLUMN job_id UUID;

ALTER TABLE agent_run_steps ADD COLUMN attempt_id UUID;

ALTER TABLE agent_run_steps ADD COLUMN effect_receipt JSON;

ALTER TABLE agent_run_steps ADD CONSTRAINT uq_agent_step_operation UNIQUE (run_id, operation_id);

ALTER TABLE agent_run_steps ADD CONSTRAINT fk_agent_step_job FOREIGN KEY(job_id) REFERENCES execution_jobs (id);

ALTER TABLE agent_run_steps ADD CONSTRAINT fk_agent_step_attempt_job FOREIGN KEY(attempt_id, job_id) REFERENCES execution_attempts (id, job_id);
