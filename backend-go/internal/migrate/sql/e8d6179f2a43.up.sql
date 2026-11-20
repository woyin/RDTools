-- Historical revision e8d6179f2a43; source: e8d6179f2a43_tool_effect_attempt.py
ALTER TABLE agent_run_steps ADD COLUMN effect_attempt_id UUID;

ALTER TABLE agent_run_steps ADD CONSTRAINT fk_agent_step_effect_attempt_job FOREIGN KEY(effect_attempt_id, job_id) REFERENCES execution_attempts (id, job_id);
