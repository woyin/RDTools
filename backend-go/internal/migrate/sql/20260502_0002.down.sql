-- Historical revision 20260502_0002; source: 20260502_0002_productization_spine.py
DROP TABLE test_run_results;

DROP TABLE test_runs;

DROP TABLE release_items;

ALTER TABLE sprint_items DROP CONSTRAINT fk_sprint_items_work_item_id;

DROP INDEX ix_sprint_items_work_item_id;

ALTER TABLE sprint_items DROP COLUMN work_item_id;

ALTER TABLE test_cases DROP CONSTRAINT fk_test_cases_work_item_id;

DROP INDEX ix_test_cases_work_item_id;

ALTER TABLE test_cases DROP COLUMN work_item_id;

ALTER TABLE requirements DROP CONSTRAINT fk_requirements_work_item_id;

DROP INDEX ix_requirements_work_item_id;

ALTER TABLE requirements DROP COLUMN work_item_id;

DROP TABLE work_item_links;

DROP TABLE intake_sources;

DROP TABLE work_items;

DROP TABLE project_teams;

DROP TABLE team_members;

DROP TABLE teams;

ALTER TABLE projects DROP CONSTRAINT fk_projects_portfolio_id;

DROP INDEX ix_projects_portfolio_id;

ALTER TABLE projects DROP COLUMN portfolio_id;

DROP TABLE portfolios;
