-- Historical revision e19a42cf730b; source: e19a42cf730b_version_executable_specs.py
ALTER TABLE executable_specs ADD COLUMN rule_version INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE executable_specs ADD COLUMN content_hash VARCHAR(64);

ALTER TABLE executable_specs ADD COLUMN verification_method VARCHAR(20) DEFAULT 'manual' NOT NULL;

UPDATE executable_specs SET status = 'legacy_unverified' WHERE status = 'passed';

UPDATE executable_specs SET verification_method = 'automated' WHERE assertion_type IN ('unit_test', 'api_contract', 'regex_output');

UPDATE executable_specs SET auto_verifiable = false;
