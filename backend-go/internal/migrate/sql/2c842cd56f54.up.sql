-- Historical revision 2c842cd56f54; source: 2c842cd56f54_run_lineage_and_execution_identity.py
ALTER TABLE agent_runs ADD COLUMN work_item_id UUID;

ALTER TABLE agent_runs ADD COLUMN repository_id UUID;

ALTER TABLE agent_runs ADD COLUMN executor_user_id UUID;

ALTER TABLE agent_runs ADD COLUMN input_version VARCHAR(64);

ALTER TABLE agent_runs ADD COLUMN attempt INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE agent_runs ADD COLUMN retry_of UUID;

CREATE INDEX ix_agent_runs_repository_id ON agent_runs (repository_id);

CREATE INDEX ix_agent_runs_work_item_id ON agent_runs (work_item_id);

ALTER TABLE agent_runs ADD CONSTRAINT fk_agent_runs_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id) ON DELETE SET NULL;

ALTER TABLE agent_runs ADD CONSTRAINT fk_agent_runs_executor_user_id FOREIGN KEY(executor_user_id) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE agent_runs ADD CONSTRAINT fk_agent_runs_repository_id FOREIGN KEY(repository_id) REFERENCES repositories (id) ON DELETE SET NULL;

ALTER TABLE agent_runs ADD CONSTRAINT fk_agent_runs_retry_of FOREIGN KEY(retry_of) REFERENCES agent_runs (id) ON DELETE SET NULL;

ALTER TABLE coding_agent_runs ADD COLUMN parent_run_id UUID;

CREATE INDEX ix_coding_agent_runs_parent_run_id ON coding_agent_runs (parent_run_id);

ALTER TABLE coding_agent_runs ADD CONSTRAINT fk_coding_agent_runs_parent_run_id FOREIGN KEY(parent_run_id) REFERENCES agent_runs (id) ON DELETE SET NULL;

ALTER TABLE coding_agent_runs ADD CONSTRAINT fk_coding_agent_runs_repository_id FOREIGN KEY(repository_id) REFERENCES repositories (id) ON DELETE SET NULL;
