-- Historical revision e8d6179f2a43; source: e8d6179f2a43_tool_effect_attempt.py
ALTER TABLE agent_run_steps DROP CONSTRAINT fk_agent_step_effect_attempt_job;

ALTER TABLE agent_run_steps DROP COLUMN effect_attempt_id;
