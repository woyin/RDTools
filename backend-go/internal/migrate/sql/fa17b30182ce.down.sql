-- Historical revision fa17b30182ce; source: fa17b30182ce_frozen_run_authorization.py
ALTER TABLE coding_agent_runs DROP CONSTRAINT fk_coding_agent_runs_context_bundle_id;

DROP INDEX ix_coding_agent_runs_context_bundle_id;

ALTER TABLE coding_agent_runs DROP COLUMN authorization_snapshot;

ALTER TABLE coding_agent_runs DROP COLUMN input_version;

ALTER TABLE coding_agent_runs DROP COLUMN context_bundle_id;

ALTER TABLE agent_runs DROP CONSTRAINT fk_agent_runs_context_bundle_id;

DROP INDEX ix_agent_runs_context_bundle_id;

ALTER TABLE agent_runs DROP COLUMN authorization_snapshot;

ALTER TABLE agent_runs DROP COLUMN context_bundle_id;
