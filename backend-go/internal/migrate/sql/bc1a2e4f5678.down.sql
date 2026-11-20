-- Historical revision bc1a2e4f5678; source: bc1a2e4f5678_add_agent_runs.py
DROP INDEX ix_agent_run_steps_run_id;

DROP TABLE agent_run_steps;

DROP INDEX ix_agent_runs_status;

DROP INDEX ix_agent_runs_user_id;

DROP INDEX ix_agent_runs_project_id;

DROP TABLE agent_runs;
