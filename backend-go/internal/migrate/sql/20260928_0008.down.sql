-- Historical revision 20260928_0008; source: 20260928_0008_attributable_ai_usage.py
ALTER TABLE ai_usage_records DROP COLUMN provider_details;

ALTER TABLE ai_usage_records DROP COLUMN provider_request_id;

ALTER TABLE ai_usage_records DROP COLUMN outcome_status;

ALTER TABLE ai_usage_records DROP COLUMN allocation_status;

ALTER TABLE ai_usage_records ALTER COLUMN prompt_tokens SET NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN prompt_tokens SET DEFAULT '0';

ALTER TABLE ai_usage_records ALTER COLUMN completion_tokens SET NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN completion_tokens SET DEFAULT '0';

ALTER TABLE ai_usage_records ALTER COLUMN cached_tokens SET NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN cached_tokens SET DEFAULT '0';

ALTER TABLE ai_usage_records ALTER COLUMN total_tokens SET NOT NULL;

ALTER TABLE ai_usage_records ALTER COLUMN total_tokens SET DEFAULT '0';

ALTER TABLE ai_usage_records ALTER COLUMN project_id SET NOT NULL;
