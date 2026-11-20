-- Historical DDL: 20261001_0026_dependency_policy.py
ALTER TABLE projects ADD COLUMN block_on_dependencies BOOLEAN DEFAULT false NOT NULL;

