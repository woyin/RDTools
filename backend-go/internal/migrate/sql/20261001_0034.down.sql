-- Historical DDL: 20261001_0034_ai_automation_drafts.py
ALTER TABLE automation_runs DROP CONSTRAINT uq_automation_run_idempotency_key;

ALTER TABLE automation_runs DROP CONSTRAINT fk_automation_runs_reviewer_id_users;

ALTER TABLE automation_runs DROP CONSTRAINT fk_automation_runs_draft_id_ai_drafts;

ALTER TABLE automation_runs DROP CONSTRAINT fk_automation_runs_job_id_execution_jobs;

ALTER TABLE automation_runs DROP CONSTRAINT ck_automation_run_status;

ALTER TABLE automation_runs ADD CONSTRAINT ck_automation_run_status CHECK (status in ('pending', 'success', 'failed', 'skipped'));

ALTER TABLE automation_runs DROP COLUMN model_name;

ALTER TABLE automation_runs DROP COLUMN error_code;

ALTER TABLE automation_runs DROP COLUMN rule_version;

ALTER TABLE automation_runs DROP COLUMN source_revision;

ALTER TABLE automation_runs DROP COLUMN source_ref;

ALTER TABLE automation_runs DROP COLUMN reviewer_id;

ALTER TABLE automation_runs DROP COLUMN draft_id;

ALTER TABLE automation_runs DROP COLUMN job_id;

ALTER TABLE automation_runs DROP COLUMN idempotency_key;

ALTER TABLE automation_rules DROP CONSTRAINT fk_automation_rules_created_by_id_users;

ALTER TABLE automation_rules DROP COLUMN version;

ALTER TABLE automation_rules DROP COLUMN created_by_id;

ALTER TABLE automation_rules DROP CONSTRAINT ck_automation_rule_action;

ALTER TABLE automation_rules DROP CONSTRAINT ck_automation_rule_trigger;

ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_trigger CHECK (trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual'));

ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_action CHECK (action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status'));

