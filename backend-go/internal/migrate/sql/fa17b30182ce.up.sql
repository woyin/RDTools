-- Historical revision fa17b30182ce; source: fa17b30182ce_frozen_run_authorization.py
ALTER TABLE agent_runs ADD COLUMN context_bundle_id UUID;

ALTER TABLE agent_runs ADD COLUMN authorization_snapshot JSON;

CREATE INDEX ix_agent_runs_context_bundle_id ON agent_runs (context_bundle_id);

ALTER TABLE agent_runs ADD CONSTRAINT fk_agent_runs_context_bundle_id FOREIGN KEY(context_bundle_id) REFERENCES context_bundles (id) ON DELETE SET NULL;

ALTER TABLE coding_agent_runs ADD COLUMN context_bundle_id UUID;

ALTER TABLE coding_agent_runs ADD COLUMN input_version VARCHAR(64);

ALTER TABLE coding_agent_runs ADD COLUMN authorization_snapshot JSON;

CREATE INDEX ix_coding_agent_runs_context_bundle_id ON coding_agent_runs (context_bundle_id);

ALTER TABLE coding_agent_runs ADD CONSTRAINT fk_coding_agent_runs_context_bundle_id FOREIGN KEY(context_bundle_id) REFERENCES context_bundles (id) ON DELETE SET NULL;
