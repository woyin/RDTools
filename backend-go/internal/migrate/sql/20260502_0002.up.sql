-- Historical revision 20260502_0002; source: 20260502_0002_productization_spine.py
CREATE TABLE portfolios (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    key VARCHAR(40) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_portfolios_key ON portfolios (key);

ALTER TABLE projects ADD COLUMN portfolio_id UUID;

CREATE INDEX ix_projects_portfolio_id ON projects (portfolio_id);

ALTER TABLE projects ADD CONSTRAINT fk_projects_portfolio_id FOREIGN KEY(portfolio_id) REFERENCES portfolios (id);

CREATE TABLE teams (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    portfolio_id UUID, 
    name VARCHAR(255) NOT NULL, 
    key VARCHAR(40) NOT NULL, 
    description VARCHAR(1000), 
    status VARCHAR(50) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(portfolio_id) REFERENCES portfolios (id)
);

CREATE UNIQUE INDEX ix_teams_key ON teams (key);

CREATE INDEX ix_teams_portfolio_id ON teams (portfolio_id);

CREATE TABLE team_members (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    team_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(team_id) REFERENCES teams (id), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT uq_team_member UNIQUE (team_id, user_id)
);

CREATE INDEX ix_team_members_team_id ON team_members (team_id);

CREATE INDEX ix_team_members_user_id ON team_members (user_id);

CREATE TABLE project_teams (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    team_id UUID NOT NULL, 
    role VARCHAR(50) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(team_id) REFERENCES teams (id), 
    CONSTRAINT uq_project_team UNIQUE (project_id, team_id)
);

CREATE INDEX ix_project_teams_project_id ON project_teams (project_id);

CREATE INDEX ix_project_teams_team_id ON project_teams (team_id);

CREATE TABLE work_items (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    portfolio_id UUID, 
    team_id UUID, 
    project_id UUID, 
    parent_id UUID, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    type VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    priority VARCHAR(50) NOT NULL, 
    owner_id UUID, 
    reporter_id UUID, 
    acceptance_criteria TEXT, 
    risk TEXT, 
    tags TEXT, 
    due_date DATE, 
    source_summary VARCHAR(500), 
    PRIMARY KEY (id), 
    FOREIGN KEY(portfolio_id) REFERENCES portfolios (id), 
    FOREIGN KEY(team_id) REFERENCES teams (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(parent_id) REFERENCES work_items (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id), 
    FOREIGN KEY(reporter_id) REFERENCES users (id)
);

CREATE INDEX ix_work_items_portfolio_id ON work_items (portfolio_id);

CREATE INDEX ix_work_items_team_id ON work_items (team_id);

CREATE INDEX ix_work_items_project_id ON work_items (project_id);

CREATE INDEX ix_work_items_parent_id ON work_items (parent_id);

CREATE INDEX ix_work_items_type ON work_items (type);

CREATE INDEX ix_work_items_status ON work_items (status);

CREATE INDEX ix_work_items_priority ON work_items (priority);

CREATE INDEX ix_work_items_owner_id ON work_items (owner_id);

CREATE TABLE intake_sources (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    work_item_id UUID, 
    source_type VARCHAR(50) NOT NULL, 
    raw_text TEXT NOT NULL, 
    source_url VARCHAR(1000), 
    source_reference VARCHAR(500), 
    created_by_id UUID, 
    ai_suggestion TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(created_by_id) REFERENCES users (id)
);

CREATE INDEX ix_intake_sources_work_item_id ON intake_sources (work_item_id);

CREATE INDEX ix_intake_sources_source_type ON intake_sources (source_type);

CREATE TABLE work_item_links (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    source_id UUID NOT NULL, 
    target_id UUID NOT NULL, 
    link_type VARCHAR(50) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(source_id) REFERENCES work_items (id), 
    FOREIGN KEY(target_id) REFERENCES work_items (id)
);

CREATE INDEX ix_work_item_links_source_id ON work_item_links (source_id);

CREATE INDEX ix_work_item_links_target_id ON work_item_links (target_id);

ALTER TABLE requirements ADD COLUMN work_item_id UUID;

CREATE INDEX ix_requirements_work_item_id ON requirements (work_item_id);

ALTER TABLE requirements ADD CONSTRAINT fk_requirements_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id);

ALTER TABLE test_cases ADD COLUMN work_item_id UUID;

CREATE INDEX ix_test_cases_work_item_id ON test_cases (work_item_id);

ALTER TABLE test_cases ADD CONSTRAINT fk_test_cases_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id);

ALTER TABLE sprint_items ADD COLUMN work_item_id UUID;

CREATE INDEX ix_sprint_items_work_item_id ON sprint_items (work_item_id);

ALTER TABLE sprint_items ADD CONSTRAINT fk_sprint_items_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items (id);

CREATE TABLE release_items (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    release_id UUID NOT NULL, 
    work_item_id UUID, 
    title VARCHAR(500) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    owner_id UUID, 
    notes TEXT, 
    risk TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(release_id) REFERENCES releases (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE INDEX ix_release_items_release_id ON release_items (release_id);

CREATE INDEX ix_release_items_work_item_id ON release_items (work_item_id);

CREATE TABLE test_runs (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    project_id UUID NOT NULL, 
    work_item_id UUID, 
    name VARCHAR(255) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    sprint_id UUID, 
    release_id UUID, 
    owner_id UUID, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    completed_at TIMESTAMP WITHOUT TIME ZONE, 
    summary TEXT, 
    PRIMARY KEY (id), 
    FOREIGN KEY(project_id) REFERENCES projects (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(sprint_id) REFERENCES sprints (id), 
    FOREIGN KEY(release_id) REFERENCES releases (id), 
    FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE INDEX ix_test_runs_project_id ON test_runs (project_id);

CREATE INDEX ix_test_runs_work_item_id ON test_runs (work_item_id);

CREATE TABLE test_run_results (
    id UUID NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now() NOT NULL, 
    run_id UUID NOT NULL, 
    test_case_id UUID, 
    work_item_id UUID, 
    status VARCHAR(50) NOT NULL, 
    actual_result TEXT, 
    failure_analysis TEXT, 
    bug_work_item_id UUID, 
    executed_by_id UUID, 
    executed_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES test_runs (id), 
    FOREIGN KEY(test_case_id) REFERENCES test_cases (id), 
    FOREIGN KEY(work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(bug_work_item_id) REFERENCES work_items (id), 
    FOREIGN KEY(executed_by_id) REFERENCES users (id)
);

CREATE INDEX ix_test_run_results_run_id ON test_run_results (run_id);

CREATE INDEX ix_test_run_results_work_item_id ON test_run_results (work_item_id);
