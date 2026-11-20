-- Historical DDL: 20261001_0025_project_workload.py
ALTER TABLE projects ADD COLUMN working_days JSON DEFAULT '[0,1,2,3,4]' NOT NULL;

ALTER TABLE executor_capacities ADD COLUMN capacity_share FLOAT;

ALTER TABLE executor_capacities ADD COLUMN unavailable_dates JSON DEFAULT '[]' NOT NULL;

