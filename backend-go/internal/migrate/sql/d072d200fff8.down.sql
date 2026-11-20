-- Historical revision d072d200fff8; source: d072d200fff8_test_draft_versioning_and_adoption_.py
ALTER TABLE test_case_drafts DROP COLUMN prompt_version;

ALTER TABLE test_case_drafts DROP COLUMN generation_model;

ALTER TABLE test_case_drafts DROP COLUMN generation_mode;

ALTER TABLE test_case_drafts DROP COLUMN source_hash;

ALTER TABLE test_case_drafts DROP COLUMN source_revision;

ALTER TABLE test_case_drafts DROP COLUMN original_payload;

ALTER TABLE test_case_drafts DROP COLUMN revision;

DROP INDEX ix_draft_adoptions_draft_id;

DROP TABLE draft_adoptions;
