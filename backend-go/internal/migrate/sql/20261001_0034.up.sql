-- Historical DDL: 20261001_0034_ai_automation_drafts.py
ALTER TABLE automation_rules DROP CONSTRAINT ck_automation_rule_trigger;

ALTER TABLE automation_rules DROP CONSTRAINT ck_automation_rule_action;

ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_trigger CHECK (trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual', 'work_item_created', 'work_item_updated', 'weekly_schedule'));

ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_action CHECK (action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status', 'generate_ai_draft'));

ALTER TABLE automation_rules ADD COLUMN created_by_id UUID;

ALTER TABLE automation_rules ADD COLUMN version INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE automation_rules ADD CONSTRAINT fk_automation_rules_created_by_id_users FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE automation_runs DROP CONSTRAINT ck_automation_run_status;

ALTER TABLE automation_runs ADD CONSTRAINT ck_automation_run_status CHECK (status in ('pending', 'running', 'success', 'failed', 'skipped', 'cancelled'));

ALTER TABLE automation_runs ADD COLUMN idempotency_key VARCHAR(100);

ALTER TABLE automation_runs ADD COLUMN job_id UUID;

ALTER TABLE automation_runs ADD COLUMN draft_id UUID;

ALTER TABLE automation_runs ADD COLUMN reviewer_id UUID;

ALTER TABLE automation_runs ADD COLUMN source_ref VARCHAR(255);

ALTER TABLE automation_runs ADD COLUMN source_revision INTEGER;

ALTER TABLE automation_runs ADD COLUMN rule_version INTEGER;

ALTER TABLE automation_runs ADD COLUMN error_code VARCHAR(50);

ALTER TABLE automation_runs ADD COLUMN model_name VARCHAR(100);

ALTER TABLE automation_runs ADD CONSTRAINT fk_automation_runs_job_id_execution_jobs FOREIGN KEY(job_id) REFERENCES execution_jobs (id) ON DELETE SET NULL;

ALTER TABLE automation_runs ADD CONSTRAINT fk_automation_runs_draft_id_ai_drafts FOREIGN KEY(draft_id) REFERENCES ai_drafts (id) ON DELETE SET NULL;

ALTER TABLE automation_runs ADD CONSTRAINT fk_automation_runs_reviewer_id_users FOREIGN KEY(reviewer_id) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE automation_runs ADD CONSTRAINT uq_automation_run_idempotency_key UNIQUE (idempotency_key);

