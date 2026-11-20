-- Historical revision 95eb5776163b; source: 95eb5776163b_agent_step_checkpoints.py
ALTER TABLE agent_run_steps DROP COLUMN step_status;

ALTER TABLE agent_run_steps DROP COLUMN classification;
