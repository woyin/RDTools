-- Historical revision 9e00a12c4b5e; source: 9e00a12c4b5e_add_ai_usage_records.py
DROP INDEX ix_ai_usage_records_subject_id;

DROP INDEX ix_ai_usage_records_draft_id;

DROP INDEX ix_ai_usage_records_run_id;

DROP INDEX ix_ai_usage_records_task_type;

DROP INDEX ix_ai_usage_records_user_id;

DROP INDEX ix_ai_usage_records_project_id;

DROP INDEX ix_ai_usage_records_call_id;

DROP TABLE ai_usage_records;
