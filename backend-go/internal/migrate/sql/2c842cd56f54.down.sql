-- Historical revision 2c842cd56f54; source: 2c842cd56f54_run_lineage_and_execution_identity.py
ALTER TABLE coding_agent_runs DROP CONSTRAINT fk_coding_agent_runs_repository_id;

ALTER TABLE coding_agent_runs DROP CONSTRAINT fk_coding_agent_runs_parent_run_id;

DROP INDEX ix_coding_agent_runs_parent_run_id;

ALTER TABLE coding_agent_runs DROP COLUMN parent_run_id;

ALTER TABLE agent_runs DROP CONSTRAINT fk_agent_runs_retry_of;

ALTER TABLE agent_runs DROP CONSTRAINT fk_agent_runs_repository_id;

ALTER TABLE agent_runs DROP CONSTRAINT fk_agent_runs_executor_user_id;

ALTER TABLE agent_runs DROP CONSTRAINT fk_agent_runs_work_item_id;

DROP INDEX ix_agent_runs_work_item_id;

DROP INDEX ix_agent_runs_repository_id;

ALTER TABLE agent_runs DROP COLUMN retry_of;

ALTER TABLE agent_runs DROP COLUMN attempt;

ALTER TABLE agent_runs DROP COLUMN input_version;

ALTER TABLE agent_runs DROP COLUMN executor_user_id;

ALTER TABLE agent_runs DROP COLUMN repository_id;

ALTER TABLE agent_runs DROP COLUMN work_item_id;
