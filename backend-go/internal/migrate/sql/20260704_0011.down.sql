-- Historical revision 20260704_0011; source: 20260704_0011_code_agent.py
DROP INDEX ix_coding_agent_run_events_run_id;

DROP TABLE coding_agent_run_events;

DROP INDEX ix_coding_agent_runs_repository_id;

DROP INDEX ix_coding_agent_runs_user_id;

DROP INDEX ix_coding_agent_runs_status;

DROP TABLE coding_agent_runs;

ALTER TABLE repositories DROP COLUMN local_path;
