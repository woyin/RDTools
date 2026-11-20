-- Historical DDL: 20261001_0031_test_case_acceptance_coverage.py
ALTER TABLE test_cases ADD COLUMN covered_acceptance_item_ids JSON DEFAULT '[]' NOT NULL;

