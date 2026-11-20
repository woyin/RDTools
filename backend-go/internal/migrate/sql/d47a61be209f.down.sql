-- Historical revision d47a61be209f; source: d47a61be209f_tool_operation_receipts.py
ALTER TABLE agent_run_steps DROP CONSTRAINT fk_agent_step_attempt_job;

ALTER TABLE agent_run_steps DROP CONSTRAINT fk_agent_step_job;

ALTER TABLE agent_run_steps DROP CONSTRAINT uq_agent_step_operation;

ALTER TABLE agent_run_steps DROP COLUMN effect_receipt;

ALTER TABLE agent_run_steps DROP COLUMN attempt_id;

ALTER TABLE agent_run_steps DROP COLUMN job_id;

ALTER TABLE agent_run_steps DROP COLUMN input_hash;

ALTER TABLE agent_run_steps DROP COLUMN operation_id;
