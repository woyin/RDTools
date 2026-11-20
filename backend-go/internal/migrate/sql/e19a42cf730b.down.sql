-- Historical revision e19a42cf730b; source: e19a42cf730b_version_executable_specs.py
UPDATE executable_specs SET status = 'unverified' WHERE status = 'legacy_unverified';

ALTER TABLE executable_specs DROP COLUMN verification_method;

ALTER TABLE executable_specs DROP COLUMN content_hash;

ALTER TABLE executable_specs DROP COLUMN rule_version;
