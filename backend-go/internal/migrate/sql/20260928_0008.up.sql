-- Historical revision 20260928_0008; source: 20260928_0008_attributable_ai_usage.py
ALTER TABLE ai_usage_records ALTER COLUMN project_id DROP NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN prompt_tokens DROP NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN prompt_tokens DROP DEFAULT;

ALTER TABLE ai_usage_records ALTER COLUMN completion_tokens DROP NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN completion_tokens DROP DEFAULT;

ALTER TABLE ai_usage_records ALTER COLUMN cached_tokens DROP NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN cached_tokens DROP DEFAULT;

ALTER TABLE ai_usage_records ALTER COLUMN total_tokens DROP NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN total_tokens DROP DEFAULT;

ALTER TABLE ai_usage_records ADD COLUMN allocation_status VARCHAR(30) DEFAULT 'allocated' NOT NULL;

ALTER TABLE ai_usage_records ADD COLUMN outcome_status VARCHAR(30) DEFAULT 'success' NOT NULL;

ALTER TABLE ai_usage_records ADD COLUMN provider_request_id VARCHAR(255);

ALTER TABLE ai_usage_records ADD COLUMN provider_details TEXT;
