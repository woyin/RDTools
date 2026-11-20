-- Historical DDL: 20261001_0025_project_workload.py
ALTER TABLE executor_capacities DROP COLUMN unavailable_dates;

ALTER TABLE executor_capacities DROP COLUMN capacity_share;

ALTER TABLE projects DROP COLUMN working_days;

