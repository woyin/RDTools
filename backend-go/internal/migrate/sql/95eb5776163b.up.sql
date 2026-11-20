-- Historical revision 95eb5776163b; source: 95eb5776163b_agent_step_checkpoints.py
ALTER TABLE agent_run_steps ADD COLUMN classification VARCHAR(30);

ALTER TABLE agent_run_steps ADD COLUMN step_status VARCHAR(30);
